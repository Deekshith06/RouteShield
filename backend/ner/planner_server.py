"""Run the local planner with Python alone, or mount the same assets in FastAPI."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import secrets
import sqlite3
from urllib.parse import urlsplit

from .journey import compare_journeys
from .weather import research
from .road_network import directions, loaded, base_map
from . import wide_map
from .local_closures import ClosureLog

ASSETS = Path(__file__).with_name("planner")
ENDPOINT = "/api/v1/journeys/compare"
PILOT = Path(__file__).with_name("dispatch_pilot.json")
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
LOCAL_CLOSURES = "/api/v1/local-closures"
LOCAL_STATUS = LOCAL_CLOSURES + "/status"
LOCAL_TOKEN = secrets.token_urlsafe(32)
CLOSURES = ClosureLog()
PUBLIC_MODE = os.environ.get("ROUTESHIELD_PUBLIC", "").lower() in ("1", "true", "yes")


def local_closure_enabled():
    return not wide_map.Service.offline_demo and not PUBLIC_MODE


def closure_revision(blocked, alerts):
    signature = json.dumps([blocked, alerts], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(signature.encode()).hexdigest()


def local_directions(payload):
    if not local_closure_enabled():
        return wide_map.directions(payload)
    blocked, alerts = CLOSURES.snapshot()
    result = wide_map.directions(payload, verified_blocked_ways=blocked)
    result["localClosureRevision"] = closure_revision(blocked, alerts)
    for route in result["routes"]:
        route_ways = set(route.get("wayIds", ()))
        route["conditions"].update(localClosureReview=result["engine"] == "regional",
                                   localClosureExclusions=len(blocked),
                                   localClosureAlerts=[a for a in alerts if a["wayId"] in route_ways])
    if blocked:
        result["routingNote"] += (
            f" The local closure desk excluded {len(blocked)} confirmed mapped road section(s). "
            "This is not an official road-status feed."
        )
    return result


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, content, mime="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if urlsplit(self.path).path in (LOCAL_CLOSURES, "/local-closures"):
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def check_local_request(self, *, write=False):
        if not local_closure_enabled():
            self.send_error(404)
            return False
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        valid_hosts = {f"{name}:{self.server.server_port}" for name in ("127.0.0.1", "localhost")}
        token = self.headers.get("X-RouteShield-Local-Token", "")
        allowed = (host in valid_hosts and (origin is None or origin == f"http://{host}")
                   and self.headers.get("Sec-Fetch-Site") not in ("cross-site", "same-site")
                   and (not write or (self.headers.get_content_type() == "application/json"
                                      and token.isascii() and secrets.compare_digest(token, LOCAL_TOKEN))))
        if not allowed:
            self.reply(403, b'{"detail":"Open the closure desk from the local RouteShield site and refresh."}')
        return allowed

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/v1/capabilities":
            self.reply(200, json.dumps({"mode": "demo" if wide_map.Service.offline_demo else "planner",
                                        "fieldReports": False,
                                        "localClosureReview": local_closure_enabled(),
                                        "onlineLookups": not wide_map.Service.offline_demo}).encode())
            return
        if path == LOCAL_CLOSURES:
            if not self.check_local_request():
                return
            try:
                self.reply(200, json.dumps({"reports": CLOSURES.reports(), "writeToken": LOCAL_TOKEN}).encode())
            except (OSError, sqlite3.Error):
                self.reply(503, b'{"detail":"Local closure records are unavailable. Please retry."}')
            return
        if path == LOCAL_STATUS:
            if not self.check_local_request():
                return
            try:
                self.reply(200, json.dumps({"revision": closure_revision(*CLOSURES.snapshot())}).encode())
            except (OSError, sqlite3.Error):
                self.reply(503, b'{"detail":"Local closure records are unavailable. Please retry."}')
            return
        if path == "/api/v1/dispatch/map":
            self.reply(200,json.dumps(base_map()).encode())
            return
        if path == "/api/v1/places":
            self.reply(200,json.dumps(sorted(loaded()[2])).encode())
            return
        if path == "/api/v1/dispatch/pilot":
            self.reply(200, PILOT.read_bytes())
            return
        if path == "/api/v1/research":
            self.reply(200,json.dumps(research()).encode())
            return
        if path.rstrip("/") in ("", "/map", "/dispatch", "/project", "/local-closures") and (DIST / "index.html").is_file():
            page = (DIST / "index.html").read_bytes()
            if wide_map.Service.offline_demo:
                page = page.replace(b"</head>", b'<meta name="routeshield-demo" content="offline"></head>', 1)
            self.reply(200, page, "text/html; charset=utf-8")
            return
        if path.startswith("/assets/") or path in ("/icon.svg", "/icon-192.png", "/icon-512.png", "/manifest.webmanifest"):
            target = (DIST / path.lstrip("/")).resolve()
            if target.is_relative_to(DIST) and target.is_file():
                if target.suffix == ".js":
                    mime = "text/javascript"
                elif target.suffix == ".webmanifest":
                    mime = "application/manifest+json"
                else:
                    mime = mimetypes.guess_type(target)[0]
                self.reply(200, target.read_bytes(), mime or "application/octet-stream")
            else:
                self.send_error(404)
            return
        files = {"/": ("index.html", "text/html"), "/planner": ("index.html", "text/html"),
                 "/planner/": ("index.html", "text/html"), "/planner/app.js": ("app.js", "text/javascript"),
                 "/planner/style.css": ("style.css", "text/css")}
        if path not in files:
            self.send_error(404)
            return
        name, mime = files[path]
        self.reply(200, (ASSETS / name).read_bytes(), mime + "; charset=utf-8")

    def do_POST(self):
        path=urlsplit(self.path).path
        services={ENDPOINT:compare_journeys,"/api/v1/directions":directions,
                  "/api/v1/map/places":wide_map.places,"/api/v1/map/routes":local_directions,
                  LOCAL_CLOSURES:lambda payload: {"report": CLOSURES.apply(payload)}}
        if path not in services:
            self.send_error(404)
            return
        if path == LOCAL_CLOSURES and not self.check_local_request(write=True):
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 1 <= size <= 16384:
                self.reply(413, b'{"detail":"Expected a JSON body under 16 KiB."}')
                return
            payload=json.loads(self.rfile.read(size))
            result = services[path](payload)
        except wide_map.ProviderError as error:
            self.reply(503,json.dumps({"detail":str(error)}).encode())
            return
        except (ValueError, RecursionError) as error:
            self.reply(422, json.dumps({"detail": str(error)}).encode())
            return
        except (OSError, sqlite3.Error):
            self.reply(503, b'{"detail":"Local route or closure records are unavailable. Please retry."}')
            return
        self.reply(200, json.dumps(result).encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.environ.get("ROUTESHIELD_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8765)))
    parser.add_argument("--offline-demo", action="store_true", help="Use bundled data only; skip live map providers.")
    parser.add_argument("--public", action="store_true", help="Disable local-machine closure desk for public hosting.")
    args = parser.parse_args()
    wide_map.Service.offline_demo = args.offline_demo
    if args.public:
        PUBLIC_MODE = True
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f"RouteShield at http://{args.host}:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
