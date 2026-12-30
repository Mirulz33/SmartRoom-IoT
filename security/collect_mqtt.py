#!/usr/bin/env python3

import sqlite3
import re
import gzip
import json
import hashlib
import time
from pathlib import Path
from collections import Counter

DB = "/opt/smartroom/security/database/security.db"
LOGDIR = Path("/var/log/mosquitto")

rules = [
    (r"denied publish",
     "PUBLISH_DENIED", "WARNING", "DENIED"),

    (r"denied subscribe",
     "SUBSCRIBE_DENIED", "WARNING", "DENIED"),

    (r"certificate|ssl error|tls error|openssl error",
     "TLS_CERTIFICATE_ERROR", "WARNING", "FAILURE"),

    (r"not authori[sz]ed|bad user name|authentication failed",
     "AUTHENTICATION_REJECTED", "WARNING", "DENIED"),

    (r"new client connected",
     "CLIENT_CONNECTED", "INFO", "SUCCESS"),

    (r"disconnected|closed its connection",
     "CLIENT_DISCONNECTED", "INFO", "UNKNOWN"),

    (r"error:",
     "BROKER_ERROR", "ERROR", "FAILURE")
]

stats = Counter()
con = sqlite3.connect(DB, timeout=10)

for path in sorted(LOGDIR.glob("mosquitto.log*")):

    if not path.is_file():
        continue

    if not re.fullmatch(
        r"mosquitto\.log(?:\.\d+(?:\.gz)?)?",
        path.name
    ):
        continue

    stats["files"] += 1

    opener = gzip.open if path.suffix == ".gz" else open
    occurrences = Counter()

    with opener(path, "rt", encoding="utf-8",
                errors="replace") as f:

        for line in f:
            stats["processed"] += 1

            match = re.match(r"^(\d{10}):\s*(.*)$", line)

            if not match:
                stats["invalid"] += 1
                continue

            timestamp = int(match.group(1)) * 1000
            message = match.group(2)

            classification = None

            for pattern, event, severity, outcome in rules:
                if re.search(pattern, message, re.IGNORECASE):
                    classification = (event, severity, outcome)
                    break

            if classification is None:
                stats["skipped"] += 1
                continue

            event, severity, outcome = classification

            actor = "unknown"

            identity = re.search(
                r"\bu'([A-Za-z0-9_.-]{1,128})'",
                message
            )

            if identity and event == "CLIENT_CONNECTED":
                actor = identity.group(1)

            digest = hashlib.sha256(
                line.rstrip("\r\n").encode()
            ).hexdigest()

            occurrences[digest] += 1

            fingerprint = hashlib.sha256(
                f"mosquitto|{digest}|{occurrences[digest]}".encode()
            ).hexdigest()

            details = json.dumps({
                "category": event,
                "transport": "MQTT"
            })

            result = con.execute("""
                INSERT INTO security_events (
                    timestamp, received_at, source,
                    event_type, severity, actor,
                    resource, outcome, details,
                    fingerprint
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO NOTHING
            """, (
                timestamp,
                int(time.time() * 1000),
                "mosquitto",
                event,
                severity,
                actor,
                "MQTT broker",
                outcome,
                details,
                fingerprint
            ))

            if result.rowcount == 1:
                stats["inserted"] += 1
            else:
                stats["duplicates"] += 1

con.commit()

print("=== MQTT SECURITY EVENT COLLECTION ===")

for key in (
    "files", "processed", "inserted",
    "duplicates", "skipped", "invalid"
):
    print(f"{key}: {stats[key]}")

print("\n=== STORED MQTT EVENTS ===")

for row in con.execute("""
    SELECT event_type, severity, COUNT(*)
    FROM security_events
    WHERE source = 'mosquitto'
    GROUP BY event_type, severity
    ORDER BY event_type
"""):
    print(" | ".join(map(str, row)))

print("\n=== CENTRALIZED DATABASE SUMMARY ===")

for row in con.execute("""
    SELECT source, COUNT(*)
    FROM security_events
    GROUP BY source
    ORDER BY source
"""):
    print(" | ".join(map(str, row)))

print("Total security events:",
      con.execute(
          "SELECT COUNT(*) FROM security_events"
      ).fetchone()[0])

print("Database integrity:",
      con.execute("PRAGMA quick_check").fetchone()[0])

con.close()
