-- Schema only; no production records.

-- table: sensor_sequence
CREATE TABLE sensor_sequence (
                singleton INTEGER PRIMARY KEY
                    CHECK (singleton = 1),
                next_id INTEGER NOT NULL
                    CHECK (next_id >= 1)
            );

-- table: sensors
CREATE TABLE sensors (
    sensor_id TEXT PRIMARY KEY NOT NULL,
    device_id TEXT NOT NULL UNIQUE,
    certificate_cn TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    registered_at INTEGER NOT NULL,
    last_seen INTEGER NOT NULL
);

-- table: telemetry
CREATE TABLE telemetry (
    reading_id INTEGER PRIMARY KEY,
    sensor_id TEXT NOT NULL,
    temperature REAL NOT NULL
        CHECK (temperature BETWEEN -40 AND 80),
    humidity REAL NOT NULL
        CHECK (humidity BETWEEN 0 AND 100),
    timestamp INTEGER NOT NULL,
    received_at INTEGER NOT NULL,
    FOREIGN KEY (sensor_id)
        REFERENCES sensors(sensor_id)
        ON DELETE RESTRICT,
    UNIQUE (sensor_id, timestamp)
);

-- view: sensor_registration
CREATE VIEW sensor_registration AS
            SELECT
                certificate_cn,
                device_id,
                last_seen
            FROM sensors;

-- index: idx_telemetry_received
CREATE INDEX idx_telemetry_received
    ON telemetry(received_at);

-- index: idx_telemetry_sensor_time
CREATE INDEX idx_telemetry_sensor_time
    ON telemetry(sensor_id, timestamp);

-- trigger: register_sensor
CREATE TRIGGER register_sensor
            INSTEAD OF INSERT ON sensor_registration
            BEGIN

                SELECT CASE
                    WHEN NEW.certificate_cn IS NULL
                      OR NEW.device_id IS NULL
                      OR NEW.last_seen IS NULL
                    THEN RAISE(ABORT, 'Invalid identity')
                END;

                SELECT CASE
                    WHEN EXISTS (
                        SELECT 1 FROM sensors
                        WHERE certificate_cn =
                            NEW.certificate_cn
                        AND device_id != NEW.device_id
                    )
                    THEN RAISE(ABORT, 'Identity mismatch')
                END;

                SELECT CASE
                    WHEN EXISTS (
                        SELECT 1 FROM sensors
                        WHERE device_id = NEW.device_id
                        AND certificate_cn !=
                            NEW.certificate_cn
                    )
                    THEN RAISE(ABORT, 'Duplicate identity')
                END;

                SELECT CASE
                    WHEN NOT EXISTS (
                        SELECT 1 FROM sensor_sequence
                        WHERE singleton = 1
                    )
                    THEN RAISE(ABORT, 'Sequence missing')
                END;

                INSERT INTO sensors (
                    sensor_id,
                    device_id,
                    certificate_cn,
                    display_name,
                    registered_at,
                    last_seen
                )
                SELECT
                    printf('SENSOR-%03d', next_id),
                    NEW.device_id,
                    NEW.certificate_cn,
                    'Sensor ' || next_id,
                    NEW.last_seen,
                    NEW.last_seen
                FROM sensor_sequence
                WHERE singleton = 1
                AND NOT EXISTS (
                    SELECT 1 FROM sensors
                    WHERE certificate_cn =
                        NEW.certificate_cn
                );

                UPDATE sensor_sequence
                SET next_id = next_id + changes()
                WHERE singleton = 1;

                UPDATE sensors
                SET last_seen = MAX(
                    last_seen,
                    NEW.last_seen
                )
                WHERE certificate_cn =
                    NEW.certificate_cn
                AND device_id = NEW.device_id;

            END;

