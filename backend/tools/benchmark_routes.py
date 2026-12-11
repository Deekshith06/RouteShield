import argparse
import base64
import os
from getpass import getpass
import json
import statistics
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PAIRS = [("Guwahati", "Shillong"), ("Guwahati", "Imphal"), ("Dimapur", "Imphal"),
         ("Silchar", "Aizawl")]


def sample(url: str, origin: str, destination: str, rain: float | None, auth: str | None) -> tuple[float, float]:
    body = json.dumps({"origin": origin, "destination": destination,
                       "risk_aversion": "balanced", "simulation_rain_mm": rain}).encode()
    headers = {"Content-Type": "application/json"}
    if auth is not None:
        headers["Authorization"] = auth
    request = Request(url.rstrip("/") + "/api/v1/route", data=body, headers=headers)
    start = perf_counter()
    with urlopen(request, timeout=60) as response:
        payload = json.load(response)
    return (perf_counter() - start) * 1000, float(payload["latency_ms"])


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark real imported corridors")
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--rain", type=float)
    parser.add_argument("--username", default=os.getenv("NER_GATEWAY_USER"), help="Caddy username")
    parser.add_argument("--cold-url", help="Optional freshly started endpoint for one cold-cache sample")
    args = parser.parse_args()
    if args.iterations < 2:
        parser.error("At least two iterations are required")
    if args.rain is not None and not 0 <= args.rain <= 250:
        parser.error("--rain must be between 0 and 250")

    auth = None
    if args.username:
        password = os.getenv("NER_BENCHMARK_PASSWORD") or getpass("Gateway password: ")
        encoded = base64.b64encode(f"{args.username}:{password}".encode("utf-8")).decode("ascii")
        auth = f"Basic {encoded}"
    failures = (HTTPError, URLError, OSError, ValueError, KeyError, TypeError)
    if args.cold_url:
        origin, destination = PAIRS[0]
        try:
            latency, _ = sample(args.cold_url, origin, destination, args.rain, auth)
            print(f"Cold-check endpoint {origin} → {destination}: {latency:.1f} ms (verify prewarm was disabled)")
        except failures as error:
            print(f"Cold-check endpoint failed: {error}")
    for origin, destination in PAIRS:
        print(f"{origin} → {destination}")
        try:
            elapsed, _ = sample(args.url, origin, destination, args.rain, auth)
            print(f"  Initial request, excluded from warm timings: {elapsed:.1f} ms")
        except failures as error:
            print(f"  Initial sample failed: {error}")
        results, search = [], []
        for index in range(args.iterations):
            try:
                elapsed, internal = sample(args.url, origin, destination, args.rain, auth)
                results.append(elapsed)
                search.append(internal)
            except failures as error:
                print(f"  Warm sample {index + 1} failed: {error}")
                if (isinstance(error, HTTPError) and error.code in {401, 403, 404, 422}
                        or not isinstance(error, HTTPError) and isinstance(error, (TimeoutError, URLError))):
                    break
        if len(results) >= 2:
            p95 = statistics.quantiles(results, n=100, method="inclusive")[94]
            print(f"  Warm p50 {statistics.median(results):.1f} ms · p95 {p95:.1f} ms "
                  f"· median calculation {statistics.median(search):.1f} ms · n={len(results)}")
        else:
            print("  Fewer than two successful warm samples")


if __name__ == "__main__":
    main()
