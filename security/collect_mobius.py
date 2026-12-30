#!/usr/bin/env python3

import sqlite3
import subprocess
import json
import hashlib
import time
import re
from collections import Counter

DB = "/opt/smartroom/security/database/security.db"

now = int(time.time() * 1000)
cutoff = now - 30 * 86400000

counts = Counter()
hourly = Counter()

conn = sqlite3.connect(DB, timeout=30)

def store(ts, event, severity, outcome, details, identity):
    fingerprint = hashlib.sha256(
        ("mobius|" + identity).encode()
    ).hexdigest()

    cursor = conn.execute("""
        INSERT INTO security_events
        (timestamp, received_at, source, event_type,
         severity, actor, resource, outcome,
         details, fingerprint)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(fingerprint) DO NOTHING
    """, (
        ts, now, "mobius", event,
        severity, "unknown", "mobius",
        outcome, json.dumps(details), fingerprint
    ))

    counts["inserted" if cursor.rowcount else "duplicates"] += 1

with subprocess.Popen(
    [
        "journalctl",
        "-u", "smartroom-mobius.service",
        "--since", "30 days ago",
        "--no-pager", "-o", "json"
    ],
    stdout=subprocess.PIPE,
    text=True
) as process:

    for line in process.stdout:
        counts["processed"] += 1

        try:
            record = json.loads(line)
            ts = int(record["__REALTIME_TIMESTAMP"]) // 1000
            msg = record["MESSAGE"]

            if not isinstance(msg, str) or ts <= 0:
                raise ValueError()

        except (ValueError, KeyError, TypeError):
            counts["invalid"] += 1
            continue

        if ts < cutoff:
            counts["expired"] += 1
            continue

        if "ECONNREFUSED" in msg:
            hourly[ts // 3600000] += 1
            counts["aggregated_errors"] += 1
            continue

        if "MQTT notification client disabled by local deployment policy" in msg:
            event = "MQTT_NOTIFICATION_DISABLED"
            severity = "INFO"
            outcome = "SUCCESS"

        elif re.search(
            r"access denied|not authori[sz]ed|forbidden|acp.?deny",
            msg, re.I
        ):
            event = "ACCESS_DENIED_MATCH"
            severity = "WARNING"
            outcome = "DENIED"

        elif re.search(
            r"authentication failed|invalid credential",
            msg, re.I
        ):
            event = "AUTHENTICATION_FAILURE_MATCH"
            severity = "WARNING"
            outcome = "FAILURE"

        elif re.search(r"\berror\b|exception|fatal", msg, re.I):
            event = "APPLICATION_ERROR_MATCH"
            severity = "ERROR"
            outcome = "UNKNOWN"

        elif re.search(r"\bwarn(?:ing)?\b", msg, re.I):
            event = "APPLICATION_WARNING_MATCH"
            severity = "WARNING"
            outcome = "UNKNOWN"

        elif re.search(r"started smartroom|server running|listening", msg, re.I):
            event = "SERVICE_START_ACTIVITY"
            severity = "INFO"
            outcome = "UNKNOWN"

        elif re.search(r"stopped smartroom|stopping smartroom", msg, re.I):
            event = "SERVICE_STOP_ACTIVITY"
            severity = "INFO"
            outcome = "UNKNOWN"

        else:
            counts["skipped"] += 1
            continue

        identity = record.get("__CURSOR", line)

        store(
            ts, event, severity, outcome,
            {"classification": "journal_pattern"},
            identity
        )

    if process.wait() != 0:
        conn.rollback()
        raise SystemExit("FAIL: Journal collection failed")

for hour, occurrences in sorted(hourly.items()):
    ts = max(hour * 3600000, cutoff)

    fingerprint = hashlib.sha256(
        f"mobius|connection-refused|{hour}".encode()
    ).hexdigest()

    conn.execute("""
        INSERT INTO security_events
        (timestamp, received_at, source, event_type,
         severity, actor, resource, outcome,
         details, fingerprint)
        VALUES (?, ?, 'mobius', 'CONNECTION_REFUSED_SUMMARY',
                'ERROR', 'unknown', 'mobius', 'FAILURE',
                ?, ?)
        ON CONFLICT(fingerprint) DO UPDATE SET
            details = excluded.details
        WHERE CAST(json_extract(excluded.details,
              '$.occurrences') AS INTEGER) >
              CAST(json_extract(security_events.details,
              '$.occurrences') AS INTEGER)
    """, (
        ts, now,
        json.dumps({
            "hour_utc_epoch": hour * 3600,
            "occurrences": occurrences
        }),
        fingerprint
    ))

conn.commit()

print("=== MOBIUS COLLECTION RESULTS ===")

for key in (
    "processed", "inserted", "duplicates",
    "aggregated_errors", "skipped",
    "expired", "invalid"
):
    print(f"{key}: {counts[key]}")

print("Hourly error summaries:", len(hourly))

print("\n=== STORED MOBIUS EVENTS ===")

for row in conn.execute("""
    SELECT event_type, severity, COUNT(*)
    FROM security_events
    WHERE source = 'mobius'
    GROUP BY event_type, severity
    ORDER BY event_type
"""):
    print(*row, sep=" | ")

print("\nDatabase integrity:",
      conn.execute("PRAGMA quick_check").fetchone()[0])

conn.close()
