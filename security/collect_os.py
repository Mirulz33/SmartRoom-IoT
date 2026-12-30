#!/usr/bin/env python3

import sqlite3
import re
import gzip
import json
import hashlib
import time
from pathlib import Path
from collections import Counter
from datetime import datetime, timezone

DB = "/opt/smartroom/security/database/security.db"

sources = {
    "ssh": (
        "auth.log",
        [
            (r"sshd.*Failed (password|publickey|keyboard-interactive)",
             "SSH_LOGIN_REJECTED", "WARNING", "DENIED"),

            (r"sshd.*Invalid user",
             "SSH_INVALID_USER", "WARNING", "DENIED"),

            (r"sshd.*authentication failure",
             "SSH_AUTH_FAILURE", "WARNING", "FAILURE"),

            (r"sshd.*Accepted (password|publickey|keyboard-interactive)",
             "SSH_LOGIN_ACCEPTED", "INFO", "SUCCESS"),

            (r"sshd.*session opened",
             "SSH_SESSION_OPENED", "INFO", "SUCCESS"),

            (r"sshd.*session closed",
             "SSH_SESSION_CLOSED", "INFO", "UNKNOWN")
        ]
    ),

    "ufw": (
        "ufw.log",
        [
            (r"\[UFW BLOCK\]",
             "FIREWALL_BLOCKED", "WARNING", "DENIED"),

            (r"\[UFW ALLOW\]",
             "FIREWALL_ALLOWED", "INFO", "SUCCESS"),

            (r"\[UFW LIMIT",
             "FIREWALL_RATE_LIMITED", "WARNING", "UNKNOWN")
        ]
    ),

    "fail2ban": (
        "fail2ban.log",
        [
            (r"\bUnban\s",
             "ADDRESS_UNBANNED", "INFO", "SUCCESS"),

            (r"\bBan\s",
             "ADDRESS_BANNED", "WARNING", "SUCCESS"),

            (r"\bFound\b",
             "SUSPICIOUS_ACTIVITY", "WARNING", "UNKNOWN"),

            (r"\bERROR\b",
             "FAIL2BAN_ERROR", "ERROR", "FAILURE"),

            (r"\bWARNING\b",
             "FAIL2BAN_WARNING", "WARNING", "UNKNOWN")
        ]
    )
}

def parse_timestamp(line, source):
    if source == "fail2ban":
        match = re.match(
            r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:[,.]\d+)?)",
            line
        )

        if not match:
            raise ValueError("Invalid timestamp")

        stamp = match.group(1).replace(",", ".")

        dt = datetime.fromisoformat(stamp).replace(
            tzinfo=timezone.utc
        )

    else:
        stamp = line.split(" ", 1)[0]
        dt = datetime.fromisoformat(
            stamp.replace("Z", "+00:00")
        )

        if dt.tzinfo is None:
            raise ValueError("Missing timezone")

    return int(dt.timestamp() * 1000)


con = sqlite3.connect(DB, timeout=10)

for source, (filename, rules) in sources.items():

    stats = Counter()

    for path in sorted(Path("/var/log").glob(filename + "*")):

        if not path.is_file():
            continue

        if not re.fullmatch(
            re.escape(filename) + r"(?:\.\d+(?:\.gz)?)?",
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
                classification = None

                for pattern, event, severity, outcome in rules:
                    if re.search(pattern, line, re.IGNORECASE):
                        classification = (
                            event, severity, outcome
                        )
                        break

                if classification is None:
                    stats["skipped"] += 1
                    continue

                try:
                    timestamp = parse_timestamp(line, source)

                except (ValueError, OverflowError):
                    stats["invalid"] += 1
                    continue

                event, severity, outcome = classification

                digest = hashlib.sha256(
                    line.rstrip("\r\n").encode()
                ).hexdigest()

                occurrences[digest] += 1

                fingerprint = hashlib.sha256(
                    f"{source}|{digest}|{occurrences[digest]}".encode()
                ).hexdigest()

                details = json.dumps({
                    "category": event,
                    "component": source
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
                    source,
                    event,
                    severity,
                    "unknown",
                    source,
                    outcome,
                    details,
                    fingerprint
                ))

                stats["inserted" if result.rowcount == 1
                      else "duplicates"] += 1

    con.commit()

    print(f"\n=== {source.upper()} SECURITY COLLECTION ===")

    for key in (
        "files", "processed", "inserted",
        "duplicates", "skipped", "invalid"
    ):
        print(f"{key}: {stats[key]}")

    print("\nStored event categories:")

    for row in con.execute("""
        SELECT event_type, severity, COUNT(*)
        FROM security_events
        WHERE source = ?
        GROUP BY event_type, severity
        ORDER BY event_type
    """, (source,)):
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
