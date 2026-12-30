-- Schema only; no production records.

-- table: security_events
CREATE TABLE security_events (
    event_id INTEGER PRIMARY KEY,
    timestamp INTEGER NOT NULL,
    received_at INTEGER NOT NULL,
    source TEXT NOT NULL,
    event_type TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (
        severity IN ('INFO','WARNING','ERROR','CRITICAL')
    ),
    actor TEXT,
    resource TEXT,
    outcome TEXT NOT NULL CHECK (
        outcome IN ('SUCCESS','DENIED','FAILURE','UNKNOWN')
    ),
    details TEXT,
    fingerprint TEXT NOT NULL UNIQUE
);

-- index: idx_security_received
CREATE INDEX idx_security_received
ON security_events(received_at);

-- index: idx_security_severity
CREATE INDEX idx_security_severity
ON security_events(severity);

-- index: idx_security_source
CREATE INDEX idx_security_source
ON security_events(source);

-- index: idx_security_timestamp
CREATE INDEX idx_security_timestamp
ON security_events(timestamp);

-- trigger: reject_expired_security_event
CREATE TRIGGER reject_expired_security_event
    BEFORE INSERT ON security_events
    WHEN NEW.timestamp <
        (CAST(strftime('%s','now') AS INTEGER)
         * 1000 - 2592000000)
    BEGIN
        SELECT RAISE(IGNORE);
    END;

