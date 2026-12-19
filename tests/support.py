"""Synthetic mihealth-api archives used by the test suite.

No real health data, credentials or personal profile information belongs here.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE records(
  family TEXT NOT NULL,
  key TEXT NOT NULL,
  sid TEXT NOT NULL DEFAULT '',
  ts INTEGER NOT NULL,
  value TEXT NOT NULL DEFAULT '{}',
  num REAL,
  zone_offset INTEGER,
  zone_name TEXT,
  update_time INTEGER,
  watermark INTEGER,
  PRIMARY KEY (family, key, sid, ts)
);
CREATE TABLE dedup(
  family TEXT NOT NULL,
  key TEXT NOT NULL,
  ts INTEGER NOT NULL,
  sid TEXT NOT NULL DEFAULT '',
  value TEXT NOT NULL DEFAULT '{}',
  num REAL,
  zone_offset INTEGER,
  zone_name TEXT,
  update_time INTEGER,
  watermark INTEGER,
  PRIMARY KEY (family, key, ts)
);
CREATE VIEW v_dedup AS
  SELECT family, key, ts, sid, value, num, zone_offset, zone_name, update_time, watermark
  FROM dedup;
"""


def epoch(text: str, tz) -> int:
    """Parse an ISO local timestamp in the given tz as Unix seconds."""
    return int(datetime.fromisoformat(text).replace(tzinfo=tz).timestamp())


def create(path: Path, rows=(), *, records=()) -> Path:
    """Create the exact archive tables and insert payload rows.

    Each row is (family, key, ts, value, sid). ``value`` may be a dict or a raw
    string (useful for malformed JSON). ``records`` uses the same shape.
    """
    path.unlink(missing_ok=True)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    for family, key, ts, value, sid in rows:
        raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        db.execute(
            "INSERT OR REPLACE INTO dedup"
            "(family,key,ts,sid,value,zone_offset,zone_name) VALUES(?,?,?,?,?,?,?)",
            (family, key, int(ts), sid, raw, 28800, "Asia/Shanghai"),
        )
    for family, key, ts, value, sid in records:
        raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        db.execute(
            "INSERT OR REPLACE INTO records"
            "(family,key,sid,ts,value,zone_offset,zone_name) VALUES(?,?,?,?,?,?,?)",
            (family, key, sid, int(ts), raw, 28800, "Asia/Shanghai"),
        )
    db.commit()
    db.close()
    return path


def day_rows(start: str, tz, *, steps: float = 1000, calories: float = 100) -> list:
    """One day of minimal heart-rate coverage plus steps/calories."""
    base = epoch(start + "T00:00:00", tz)
    rows = []
    for hour in range(24):
        rows.append(("fitness", "heart_rate", base + hour * 3600,
                     {"bpm": 60 + hour}, "watch"))
    rows.extend([
        ("fitness", "steps", base + 8 * 3600, {"steps": steps}, "watch"),
        ("fitness", "calories", base + 8 * 3600, {"calories": calories}, "watch"),
    ])
    return rows
