#!/usr/bin/env python3

import argparse
import json
import sqlite3
import time

from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB = Path(
    "/opt/smartroom/security/database/security.db"
)

RETENTION_DAYS = 30
RETENTION_MS = RETENTION_DAYS * 86400 * 1000


def main():
    parser = argparse.ArgumentParser(
        description="SmartRoom security event retention"
    )

    parser.add_argument(
        "--database",
        type=Path,
        default=DEFAULT_DB
    )

    parser.add_argument(
        "--apply",
        action="store_true"
    )

    args = parser.parse_args()

    if not args.database.is_file():
        raise FileNotFoundError(args.database)

    now_ms = time.time_ns() // 1_000_000
    cutoff = now_ms - RETENTION_MS

    mode = "rw" if args.apply else "ro"

    conn = sqlite3.connect(
        args.database.resolve().as_uri()
        + "?mode=" + mode,
        uri=True,
        timeout=30
    )

    try:
        conn.execute("PRAGMA busy_timeout=30000")

        if args.apply:
            conn.execute("PRAGMA secure_delete=ON")
            conn.execute("BEGIN IMMEDIATE")
        else:
            conn.execute("BEGIN")

        before = conn.execute(
            "SELECT COUNT(*) FROM security_events"
        ).fetchone()[0]

        expired = conn.execute("""
            SELECT COUNT(*)
            FROM security_events
            WHERE timestamp < ?
        """, (cutoff,)).fetchone()[0]

        deleted = 0

        if args.apply:
            cursor = conn.execute("""
                DELETE FROM security_events
                WHERE timestamp < ?
            """, (cutoff,))

            deleted = cursor.rowcount

            remaining = conn.execute("""
                SELECT COUNT(*)
                FROM security_events
                WHERE timestamp < ?
            """, (cutoff,)).fetchone()[0]

            if deleted != expired or remaining != 0:
                raise RuntimeError(
                    "Retention verification failed"
                )

        after = conn.execute(
            "SELECT COUNT(*) FROM security_events"
        ).fetchone()[0]

        if args.apply and after != before - deleted:
            raise RuntimeError(
                "Unexpected record count"
            )

        conn.commit()

        report = {
            "status": "PASS",
            "mode": "apply" if args.apply else "dry-run",
            "database": str(args.database),
            "retention_days": RETENTION_DAYS,
            "cutoff_utc": datetime.fromtimestamp(
                cutoff / 1000,
                timezone.utc
            ).isoformat(),
            "events_before": before,
            "expired_events_found": expired,
            "events_deleted": deleted,
            "events_after": after
        }

        print(json.dumps(report, indent=2))

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


if __name__ == "__main__":
    main()
