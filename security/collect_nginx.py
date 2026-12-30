#!/usr/bin/env python3

import sqlite3
import json
import re
import hashlib
import time
from datetime import datetime
from collections import Counter
from pathlib import Path

DB = "/opt/smartroom/security/database/security.db"

SOURCES = {
    "nginx-dashboard":
        "/var/log/nginx/smartroom-dashboard-access.log",
    "nginx-mobius":
        "/var/log/nginx/smartroom-mobius-access.log"
}


LEGACY_PATTERN = re.compile(
    r'^(?P<remote_addr>\S+)\s+\S+\s+\S+\s+'
    r'\[(?P<timestamp>[^\]]+)\]\s+'
    r'"(?P<request>[^"]*)"\s+'
    r'(?P<status>[1-5][0-9]{2})\s+(?:\d+|-)'
)

def parse_record(line):
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        match = LEGACY_PATTERN.match(line)

        if not match:
            raise ValueError("Unrecognized log format")

        fields = match.groupdict()
        timestamp = datetime.strptime(
            fields["timestamp"],
            "%d/%b/%Y:%H:%M:%S %z"
        )

        request = fields["request"].split()
        uri = request[1].split("?", 1)[0] if len(request) >= 2 else ""

        return {
            "timestamp": timestamp.isoformat(),
            "status": int(fields["status"]),
            "remote_addr": fields["remote_addr"],
            "uri": uri,
            "tls_protocol": "",
            "client_verify": ""
        }

stats = Counter()
con = sqlite3.connect(DB, timeout=10)

for source, filename in SOURCES.items():
    path = Path(filename)

    if not path.is_file():
        stats["missing_files"] += 1
        continue

    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            stats["processed"] += 1

            try:
                record = parse_record(line)

                if not isinstance(record, dict):
                    raise ValueError("Invalid record")

                status = int(record["status"])

                timestamp = int(
                    datetime.fromisoformat(
                        record["timestamp"]
                    ).timestamp() * 1000
                )

                if status == 401:
                    event_type = "AUTHENTICATION_REJECTED"
                    severity = "WARNING"
                    outcome = "DENIED"

                elif status == 403:
                    event_type = "ACCESS_DENIED"
                    severity = "WARNING"
                    outcome = "DENIED"

                elif status in (400, 495, 496):
                    event_type = "REQUEST_REJECTED"
                    severity = "WARNING"
                    outcome = "DENIED"

                elif status >= 500:
                    event_type = "SERVER_ERROR"
                    severity = "ERROR"
                    outcome = "FAILURE"

                elif 200 <= status < 300 or status == 101:
                    event_type = "REQUEST_ACCEPTED"
                    severity = "INFO"
                    outcome = "SUCCESS"

                else:
                    stats["skipped"] += 1
                    continue

                actor = str(
                    record.get("username")
                    or record.get("remote_addr")
                    or "unknown"
                )[:128]

                uri = str(record.get("uri", ""))

                if source == "nginx-dashboard":
                    resource = "/dashboard" if (
                        uri == "/dashboard"
                        or uri.startswith("/dashboard/")
                    ) else "other"
                else:
                    resource = "/Mobius" if (
                        uri == "/Mobius"
                        or uri.startswith("/Mobius/")
                    ) else "other"

                details = json.dumps({
                    "http_status": status,
                    "tls_protocol": str(
                        record.get("tls_protocol", "")
                    )[:16],
                    "client_verify": str(
                        record.get("client_verify", "")
                    ).split(":")[0][:16]
                })

                fingerprint = hashlib.sha256(
                    (source + "|" + line.strip()).encode()
                ).hexdigest()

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
                    source,
                    event_type,
                    severity,
                    actor,
                    resource,
                    outcome,
                    details,
                    fingerprint
                ))

                if result.rowcount == 1:
                    stats["inserted"] += 1
                else:
                    stats["duplicates"] += 1

            except (ValueError, KeyError, TypeError, OverflowError):
                stats["invalid"] += 1

con.commit()

print("=== NGINX SECURITY EVENT COLLECTION ===")

for key in (
    "processed", "inserted", "duplicates",
    "skipped", "invalid", "missing_files"
):
    print(f"{key}: {stats[key]}")

print("\n=== SECURITY EVENTS BY SOURCE ===")

for row in con.execute("""
    SELECT source, event_type, severity, COUNT(*)
    FROM security_events
    GROUP BY source, event_type, severity
    ORDER BY source, event_type
"""):
    print(" | ".join(map(str, row)))

print("\nDatabase integrity:",
      con.execute("PRAGMA quick_check").fetchone()[0])

print("Total security events:",
      con.execute(
          "SELECT COUNT(*) FROM security_events"
      ).fetchone()[0])

con.close()
