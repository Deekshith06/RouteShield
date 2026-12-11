"""Auditable, single-machine review log for closures on mapped regional ways."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import sqlite3
import unicodedata

from . import regional_routes

MAX_ACTIVE = 50
MAX_PENDING = 100
SCHEMA = """
CREATE TABLE IF NOT EXISTS report (
  id INTEGER PRIMARY KEY,
  way_id INTEGER NOT NULL,
  road_label TEXT NOT NULL,
  note TEXT NOT NULL,
  report_source TEXT NOT NULL,
  reported_at TEXT NOT NULL,
  review_source TEXT,
  reviewed_at TEXT,
  expires_at TEXT,
  resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS report_active ON report(resolved_at, expires_at, way_id);
CREATE INDEX IF NOT EXISTS report_latest_way ON report(way_id, id DESC);
"""


def state_directory():
    configured = os.environ.get("ROUTESHIELD_STATE_DIR")
    if configured:
        return Path(configured).expanduser()
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "RouteShield"
    return Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "routeshield"


def stamp(dt):
    return dt.isoformat(timespec="seconds")


def text_field(value, label, limit):
    if not isinstance(value, str):
        raise ValueError(f"Enter {label}.")
    value = value.strip()
    if not 3 <= len(value) <= limit or any(unicodedata.category(char).startswith("C") for char in value):
        raise ValueError(f"Enter 3 to {limit} characters for {label}, on one line.")
    return value


def positive_id(value):
    if type(value) is not int or not 0 < value < 2**53:
        raise ValueError("Choose a valid mapped road section or report ID.")
    return value


def road_label(way):
    source = regional_routes.DATABASE
    if not source.is_file():
        raise ValueError("The downloaded Northeast road map is unavailable.")
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        row = db.execute("SELECT label,roadclass FROM way WHERE id=?", (way,)).fetchone()
    if row is None:
        raise ValueError("That road section is not in the downloaded Northeast road map.")
    return row[0] or "Unnamed " + row[1].replace("_", " ")


def describe(row, now):
    state = "pending"
    if row["resolved_at"]:
        state = "resolved"
    elif row["expires_at"]:
        state = "confirmed" if row["expires_at"] > now else "expired"
    return dict(id=row["id"], wayId=row["way_id"], roadLabel=row["road_label"],
                note=row["note"], source=row["review_source"] or row["report_source"],
                reportSource=row["report_source"], state=state, reportedAt=row["reported_at"],
                reviewedAt=row["reviewed_at"], expiresAt=row["expires_at"], resolvedAt=row["resolved_at"])


class ClosureLog:
    def __init__(self, path=None, *, clock=None):
        self.path = Path(path) if path is not None else state_directory() / "closures.sqlite"
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=3, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.executescript(SCHEMA)
            yield db

    def reports(self):
        now = stamp(self.clock())
        with self.connection() as db:
            rows = db.execute("""
              SELECT * FROM report
              WHERE (resolved_at IS NULL AND (expires_at IS NULL OR expires_at > ?))
                OR id IN (SELECT id FROM report ORDER BY id DESC LIMIT 100)
              ORDER BY id DESC
            """, (now,))
            return [describe(row, now) for row in rows]

    def snapshot(self):
        instant = self.clock()
        now = stamp(instant)
        recent = stamp(instant - timedelta(days=7))
        with self.connection() as db:
            rows = db.execute("""
              SELECT * FROM report AS r
              WHERE resolved_at IS NULL AND (expires_at IS NULL OR expires_at > ?)
                AND id = (SELECT max(id) FROM report WHERE way_id = r.way_id)
              ORDER BY way_id
            """, (recent,))
            active, alerts = [], []
            for row in rows:
                view = describe(row, now)
                if view["state"] == "confirmed":
                    active.append(view["wayId"])
                else:
                    alerts.append({key: view[key] for key in
                                   ("wayId", "roadLabel", "state", "reportedAt", "expiresAt")})
            return tuple(active), alerts

    def active(self):
        return self.snapshot()[0]

    def apply(self, payload):
        if not isinstance(payload, dict) or payload.get("action") not in ("report", "confirm", "resolve"):
            raise ValueError("Choose report, confirm or resolve.")
        action = payload["action"]
        instant = self.clock()
        now = stamp(instant)
        if action == "report":
            way = positive_id(payload.get("wayId"))
            label = road_label(way)
            note = text_field(payload.get("note"), "what was observed", 500)
            source = text_field(payload.get("source"), "the source of the report", 180)
        else:
            report_id = positive_id(payload.get("id"))
        if action == "confirm":
            source = text_field(payload.get("source"), "the source of the confirmation", 180)
            hours = payload.get("hours")
            if type(hours) is not int or not 1 <= hours <= 72:
                raise ValueError("Choose an expiry from 1 to 72 hours.")
            expiry = stamp(instant + timedelta(hours=hours))
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if action == "report":
                existing = db.execute("""
                  SELECT 1 FROM report WHERE way_id = ? AND resolved_at IS NULL
                   AND (expires_at IS NULL OR expires_at > ?)
                """, (way, now)).fetchone()
                if existing:
                    raise ValueError("This road section already has a pending or confirmed report.")
                if db.execute("SELECT count(*) FROM report WHERE resolved_at IS NULL AND expires_at IS NULL").fetchone()[0] >= MAX_PENDING:
                    raise ValueError("Review or resolve some pending reports before adding another.")
                report_id = db.execute("""
                  INSERT INTO report(way_id,road_label,note,report_source,reported_at)
                  VALUES (?,?,?,?,?)
                """, (way, label, note, source, now)).lastrowid
            else:
                row = db.execute("SELECT * FROM report WHERE id=?", (report_id,)).fetchone()
                if row is None:
                    raise ValueError("That local report does not exist.")
                old_state = describe(row, now)["state"]
                if action == "confirm":
                    if old_state not in ("pending", "expired"):
                        raise ValueError("Only pending or expired reports can be confirmed.")
                    active = db.execute("""
                      SELECT DISTINCT way_id FROM report WHERE resolved_at IS NULL AND expires_at > ?
                    """, (now,)).fetchall()
                    if row["way_id"] in {item[0] for item in active}:
                        raise ValueError("A newer review already excludes this road section.")
                    if len(active) >= MAX_ACTIVE:
                        raise ValueError("Resolve an active closure before confirming another.")
                    if old_state == "expired":
                        # Retain the evidence and timestamps of the old review.
                        if db.execute("""
                          SELECT 1 FROM report WHERE way_id=? AND resolved_at IS NULL AND expires_at IS NULL
                        """, (row["way_id"],)).fetchone():
                            raise ValueError("This road section has a newer pending report. Review it instead.")
                        report_id = db.execute("""
                          INSERT INTO report(way_id,road_label,note,report_source,reported_at,
                                             review_source,reviewed_at,expires_at)
                          VALUES (?,?,?,?,?,?,?,?)
                        """, (row["way_id"], row["road_label"], row["note"], row["report_source"],
                              row["reported_at"], source, now, expiry)).lastrowid
                    else:
                        db.execute("UPDATE report SET review_source=?, reviewed_at=?, expires_at=? WHERE id=?",
                                   (source, now, expiry, report_id))
                elif old_state == "resolved":
                    raise ValueError("This report is already resolved.")
                else:
                    db.execute("UPDATE report SET resolved_at=? WHERE id=?", (now, report_id))
            result = describe(db.execute("SELECT * FROM report WHERE id=?", (report_id,)).fetchone(), now)
            db.commit()
            return result
