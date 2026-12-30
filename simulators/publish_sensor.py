#!/usr/bin/env python3

import argparse
import json
import random
import subprocess
import time

from pathlib import Path

parser = argparse.ArgumentParser()

parser.add_argument(
    "--sensor",
    choices=["01", "02"],
    required=True
)

parser.add_argument(
    "--interval",
    type=int,
    default=10
)

args = parser.parse_args()

cn = "virtual-sensor-" + args.sensor
device_id = cn.upper()

cert_dir = Path(
    "/opt/smartroom/simulators"
) / ("sensor-" + args.sensor)


def publish(kind, payload):

    topic = f"smartroom/devices/{cn}/{kind}"

    command = [
        "/usr/bin/mosquitto_pub",
        "-h", "127.0.0.1",
        "-p", "8883",
        "--cafile", str(cert_dir / "ca.crt"),
        "--cert", str(cert_dir / "client.crt"),
        "--key", str(cert_dir / "client.key"),
        "-V", "mqttv5",
        "-q", "1",
        "-i", cn + "-publisher",
        "-t", topic,
        "-m", json.dumps(payload)
    ]

    subprocess.run(
        command,
        check=True,
        timeout=15
    )


def discover():

    publish("discovery", {
        "deviceId": device_id,
        "deviceType": "VIRTUAL",
        "sensorType": "DHT22",
        "schemaVersion": 1,
        "capabilities": [
            "temperature",
            "humidity"
        ]
    })

    print(
        f"{device_id}: Discovery published",
        flush=True
    )


print(
    f"Starting secure simulator: {device_id}",
    flush=True
)

last_discovery = 0
temperature = 28.0 if args.sensor == "01" else 27.0
humidity = 62.0 if args.sensor == "01" else 58.0

while True:

    try:

        now = time.monotonic()

        if now - last_discovery >= 60 or last_discovery == 0:

            discover()
            last_discovery = now

            time.sleep(2)

        temperature = max(
            24.0,
            min(32.0, temperature + random.uniform(-0.4, 0.4))
        )

        humidity = max(
            45.0,
            min(80.0, humidity + random.uniform(-1.0, 1.0))
        )

        payload = {
            "deviceId": device_id,
            "temperature": round(temperature, 1),
            "humidity": round(humidity, 1),
            "timestamp": time.time_ns() // 1_000_000
        }

        publish("telemetry", payload)

        print(
            f"{device_id}: {json.dumps(payload)}",
            flush=True
        )

    except (
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired
    ) as exc:

        print(
            f"{device_id}: MQTT publish failed: {exc}",
            flush=True
        )

        last_discovery = 0
        time.sleep(5)

    time.sleep(args.interval)
