#!/usr/bin/env python3

import subprocess
import sqlite3
import json
import re
import hashlib
import time
from datetime import datetime
from collections import Counter

DB = "/opt/smartroom/security/database/security.db"

result = subprocess.run(
    ["docker", "logs", "--timestamps", "smartroom-nodered"],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
    check=True
)

stats = Counter()
con = sqlite3.connect(DB, timeout=10)

for line in result.stdout.splitlines():
    stats["processed"] += 1

    try:
        stamp, message = line.split(" ", 1)
        timestamp = int(datetime.fromisoformat(
            stamp.replace("Z", "+00:00")
        ).timestamp() * 1000)
    except (ValueError, OverflowError):
        stats["invalid"] += 1
        continue

    actor = "unknown"
    severity = "INFO"
    outcome = "UNKNOWN"
    audit_event = ""

    if "[audit]" in message:

        try:
            record = json.loads(
                message.split("[audit]", 1)[1].strip()
            )

            if not isinstance(record, dict):
                raise ValueError("Invalid audit record")

            audit_event = record.get("event", "")

            if not isinstance(audit_event, str) or not re.fullmatch(
                r"[A-Za-z0-9_.-]{1,80}", audit_event
            ):
                raise ValueError("Invalid audit event")

        except (ValueError, TypeError):
            stats["invalid"] += 1
            continue

        if audit_event.startswith("auth.login.fail"):
            event = "ADMIN_LOGIN_REJECTED"
            severity = "WARNING"
            outcome = "DENIED"

        elif audit_event == "auth.login":
            event = "ADMIN_LOGIN"
            outcome = "SUCCESS"

        elif audit_event in (
            "flows.set", "flows.add",
            "flows.delete", "flow.update"
        ):
            event = "FLOW_MODIFICATION"

        elif audit_event == "settings.update":
            event = "SETTINGS_UPDATE"

        elif audit_event == "credentials.get":
            event = "CREDENTIAL_ACCESS_ACTIVITY"

        else:
            event = "ADMIN_AUDIT_ACTIVITY"

        user = record.get("user")

        if isinstance(user, dict):
            user = user.get("username")

        if user == "smartroom-admin":
            actor = user

    elif "[error]" in message:
        event = "APPLICATION_ERROR"
        severity = "ERROR"
        outcome = "FAILURE"

    elif "[warn]" in message:
        event = "APPLICATION_WARNING"
        severity = "WARNING"

    elif "disconnected from broker" in message.lower():
        event = "MQTT_DISCONNECTED"

    elif "connected to broker" in message.lower():
        event = "MQTT_CONNECTED"
        outcome = "SUCCESS"

    elif "started flows" in message.lower():
        event = "FLOWS_STARTED"
        outcome = "SUCCESS"

    elif "stopped flows" in message.lower():
        event = "FLOWS_STOPPED"
        outcome = "SUCCESS"

    else:
        stats["skipped"] += 1
        continue

    details = json.dumps({
        "category": event,
        "audit_event": audit_event
    })

    fingerprint = hashlib.sha256(
        ("nodered|" + line).encode()
    ).hexdigest()

    cursor = con.execute("""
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
        "nodered",
        event,
        severity,
        actor,
        "Node-RED",
        outcome,
        details,
        fingerprint
    ))

    stats["inserted" if cursor.rowcount == 1
          else "duplicates"] += 1

con.commit()

print("=== NODE-RED SECURITY EVENT COLLECTION ===")

for key in (
    "processed", "inserted", "duplicates",
    "skipped", "invalid"
):
    print(f"{key}: {stats[key]}")

print("\n=== STORED NODE-RED EVENTS ===")

for row in con.execute("""
    SELECT event_type, severity, COUNT(*)
    FROM security_events
    WHERE source = 'nodered'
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
