# SmartRoom IoT | Secure Environment Monitoring

An academic IoT and cybersecurity prototype that collects room temperature and humidity, shows live readings on a web dashboard and stores them securely.

**Current demo:** two virtual DHT22 sensors. No ESP32, physical wiring or Arduino IDE is needed for the virtual demonstration. Physical ESP32 integration is pending.

## Contents

- [How it works](#how-it-works)
- [Tools and versions](#tools-and-versions)
- [Getting started](#getting-started)
- [Using the dashboard](#using-the-dashboard)
- [Project structure](#project-structure)
- [Verification and limitations](#verification-and-limitations)
- [Public release and attribution](#public-release-and-attribution)

## How it works

```mermaid
flowchart TD
    S1["Virtual sensor 01"]
    S2["Virtual sensor 02"]
    M["Mosquitto MQTT broker<br/>Mutual TLS + topic ACL"]
    NR["Node-RED<br/>Discovery, validation and watchdog"]
    DB[("SQLite<br/>Sensor registry + telemetry")]
    PX["Nginx HTTPS<br/>Viewer login"]
    VIEW["Read-only dashboard"]
    MX["Nginx HTTPS + client certificate"]
    CSE["Mobius oneM2M"]
    MDB[("Mobius SQLite")]
    LOG["Security collectors"]
    SDB[("Security event database")]
    S1 --> M
    S2 --> M
    M --> NR
    NR <--> DB
    NR --> PX --> VIEW
    NR --> MX --> CSE --> MDB
    M -. logs .-> LOG
    NR -. logs .-> LOG
    PX -. logs .-> LOG
    MX -. logs .-> LOG
    CSE -. logs .-> LOG
    LOG --> SDB
```

1. Each Python simulator sends discovery messages and readings to Mosquitto.
2. The broker verifies the client certificate and restricts MQTT topics by identity.
3. Node-RED validates data, registers authorized devices in SQLite and allocates permanent sensor IDs.
4. The dashboard displays values, charts, online/offline status and alerts.
5. Node-RED also forwards validated data through HTTPS to Mobius, a oneM2M IoT middleware. The dashboard and local database do not depend on successful Mobius forwarding.
6. Python collectors gather selected events from MQTT, Nginx, Node-RED, Mobius and OS logs.

| Feature | What it does |
|---|---|
| Automatic discovery | Registers the two authorized virtual sensors without manual database entry. |
| Persistent identity | Keeps the same sensor ID if its database is preserved. IDs are allocated in discovery order. |
| Live monitoring | Temperature (°C), humidity (%) and 30-minute chart history. |
| Offline detection | Checks every 5 seconds; a sensor is offline after 90 seconds without accepted telemetry. |
| Alert | Flags online sensors at 30°C or above. Monitoring only, no actuator control. |
| Security | MQTT v5 with mutual TLS, topic ACL, HTTPS, input validation and access control. |
| Retention | Local telemetry and security events are retained for 30 days. |

## Tools and versions

Original deployment recorded on **28 December 2026**. The versions below describe that environment; installing them on another OS does not guarantee identical results.

| Tool | Recorded version | Purpose / official source |
|---|---|---|
| Ubuntu Server | 25.10; kernel 6.17.0-41-generic | Use supported [Ubuntu Server 26.04 LTS](https://ubuntu.com/download/server) for a fresh installation. |
| Python | 3.13.7 | Simulator/collectors; Ubuntu package or [Python](https://www.python.org/downloads/). |
| Mosquitto + clients | 2.0.22-2 | [MQTT broker and publisher](https://mosquitto.org/download/). |
| OpenSSL | 3.5.3 | [Certificates and TLS](https://openssl-library.org/). |
| Nginx | 1.28.0 | [HTTPS reverse proxy](https://nginx.org/en/docs/). |
| Docker Engine | 29.1.3 | [Runs Node-RED](https://docs.docker.com/engine/install/ubuntu/). |
| Node.js | v24.24.0 | [Mobius runtime](https://nodejs.org/en/download). |
| Node-RED | Image digest below | [Flow processing](https://nodered.org/docs/getting-started/docker). |
| FlowFuse Dashboard 2 | Exact package version not exported | [Dashboard nodes](https://dashboard.flowfuse.com/getting-started.html). |
| node-red-node-sqlite | Exact package version not exported | [SQLite nodes](https://flows.nodered.org/node/node-red-node-sqlite). |
| Mobius | 4.0.1 (recorded locally) | [KETI Mobius reference](https://github.com/IoTKETI/Mobius); exact upstream commit still required. |
| SQLite | 3.46.1 | [Database](https://sqlite.org/). |
| Git | Not recorded | [Version control](https://git-scm.com/downloads). |

Recorded Node-RED container image:

```text
nodered/node-red@sha256:00fffe22270e5d7428240f1ba249dcb5ef7559e2744ffe0878d6d5eb94d032c8
```

The supplied Python scripts need no pip packages: they use Python's standard library and installed system utilities. You also need a browser and an isolated Linux VM (VMware or equivalent); an SSH client is useful for managing a headless VM.

See [software-versions.md](software-versions.md) for the original version record. Ubuntu 25.10 is [end of life](https://lists.ubuntu.com/archives/ubuntu-announce/2026-July/000325.html) and was deliberately retained in the original academic lab for risk assessment. Do not use it for a new public-facing server.

## Getting started

> This is a public portfolio export, not a one-command installer. The simulator, flow, configuration examples and schemas are included. The complete Mobius distribution (including the modified upstream files and its database schema), exact Node-RED add-on versions, Mobius bootstrap details and deployment credentials are not included. Fresh deployment has not been tested end to end.
Use a fresh, isolated Ubuntu Server VM. Commands in the deployment guide run in its Linux terminal, not Windows PowerShell.

### Step 1: Get the project

Install Git on Ubuntu if needed:

```bash
sudo apt update
sudo apt install -y git
```

After publishing the repository, copy its HTTPS URL from GitHub's **Code** button:

```bash
git clone <YOUR_REPOSITORY_HTTPS_URL> smartroom-iot
cd smartroom-iot
```

Replace placeholders before running commands. If you already have the project folder, simply open its existing copy on the VM.

### Step 2: Configure the components

Follow **[DEPLOYMENT.md](DEPLOYMENT.md)** in order. It includes the actual commands, file paths, certificate setup and troubleshooting.

| Order | Setup | Expected result |
|---|---|---|
| 1 | Prepare the VM and install software | Tools available |
| 2 | Generate the local CA, server and client certificates | Separate credentials and valid CRL |
| 3 | Configure Mosquitto | Authenticated MQTT on port 8883 |
| 4 | Initialize SQLite | Empty database with sensor sequence |
| 5 | Install Node-RED and flow dependencies | Dashboard and validation pipeline running |
| 6 | Configure Nginx HTTPS | Viewer login on port 8443 |
| 7 | Start the virtual sensors | Live readings and sensor identities |
| 8 | Restore compatible Mobius and resource tree | Full oneM2M forwarding |
| 9 | Configure collectors and background services | Event collection and retention |

Steps 1–7 describe the partial, local simulator demonstration. Mobius forwarding will report errors until Step 8 is complete. All steps are required to reproduce the original full system.

### Step 3: Start and stop the sensors

After certificate files and service users are prepared, open two terminals on the VM:

```bash
sudo -u smartroom-sim01 python3 /opt/smartroom/simulators/publish_sensor.py --sensor 01 --interval 10
```

```bash
sudo -u smartroom-sim02 python3 /opt/smartroom/simulators/publish_sensor.py --sensor 02 --interval 10
```

Each simulator sends discovery roughly once a minute and telemetry roughly every 10 seconds. Press **Ctrl+C** to stop a manually started sensor. After installing systemd services, use those service commands instead of launching a second copy.

## Using the dashboard

From a browser on the VM, open:

```text
https://localhost:8443/dashboard/overview
```

For a headless VM, forward the port from your Windows terminal via SSH:

```bash
ssh -N -L 8443:127.0.0.1:8443 <SSH_USER>@<VM_IP>
```

Keep that terminal open. Trust only your own verified lab CA in the viewing browser. Open the same HTTPS URL and sign in with the viewer credentials created during setup.

- Start both sensors and observe the cards and history charts.
- Stop one sensor. After about 90 seconds plus the next watchdog check, it should become offline.
- Start it again. It should return online with the same allocated ID.
- A valid temperature of 30°C or higher triggers an alert. Simulated readings vary randomly.

### Ports and access

| Port | Service | Access |
|---|---|---|
| 22 (if enabled) | SSH | Trusted administrators only |
| 8883 | MQTT TLS | Authorized client certificates, topic ACL and lab-only network access |
| 1880 | Node-RED | Loopback only in the suggested setup |
| 8443 | HTTPS dashboard | Loopback/SSH forwarding; viewer login |
| 443 | Mobius HTTPS proxy | Loopback, mTLS and approved client serial |
| 7579 | Mobius HTTP backend | Internal, backend guard |

## Project structure

| File / folder | Description |
|---|---|
| [DEPLOYMENT.md](DEPLOYMENT.md) | Detailed setup, commands and troubleshooting |
| [software-versions.md](software-versions.md) | Original versions |
| [node-red/flows.json](node-red/flows.json) | Node-RED flow, 46 nodes including configuration nodes |
| [simulators/](simulators/) | Python publisher for both virtual sensors |
| [database/](database/) | Empty telemetry and security schema exports |
| [mosquitto/](mosquitto/) | TLS listener and per-identity ACL examples |
| [nginx/](nginx/) | HTTPS reverse-proxy examples |
| [security/](security/) | Collectors, firewall rule, risk register and retention |
| [systemd/](systemd/) | Linux services and timers |
| [firmware/README.md](firmware/README.md) | Pending physical ESP32 integration |
| SHA256SUMS.txt | Integrity manifest for this export |

The public release intentionally excludes the original modified Mobius source, Mobius database schema, evidence inventory, private credentials and raw records. No dashboard screenshot or physical circuit photo is supplied. Add reviewed, genuine project images when available.

## Verification and limitations

Original project audit snapshot, **28 December 2026**:

| Check | Reported result |
|---|---:|
| Consolidated audit | 15/15 checks passed |
| Successful test executions | 195 |
| SQLite telemetry readings | 4,650 |
| Mobius content instances | 1,586 |
| Centralized security events | 14,897 |
| Expired security events | 0 |
| Database integrity checks | 3/3 passed |

The 195 executions include repeated checks, not 195 unique attack scenarios. Raw evidence is not supplied here. These are historical reported results, not newly reproduced live results.
For this export, Python syntax, Node-RED JSON/wire references, the published telemetry and security SQLite schemas and the discovery sequence were checked offline. No live deployment or physical device test was performed.

Known gaps include ESP32/CSR provisioning, external MQTT hostname validation, runtime revoked-certificate testing, full VM reboot, WebSocket verification, durable Mobius outage replay, UID and ACP privilege review, denial-event coverage and CRL renewal. See [security/risk-register.md](security/risk-register.md). This is **not a certified or production-ready security system**.

## Public release and attribution

This repository is a portfolio snapshot of the academic prototype. It contains the original project configuration examples, Node-RED flow, virtual sensor simulation, local database schemas, security collectors and setup documentation. The Mobius upstream modifications and its schema are withheld until exact provenance and redistribution requirements are confirmed. Evidence inventory and raw audit artifacts are not distributed.

- No real deployment credentials, certificates/keys, live databases or raw security logs are included.
- All certificate identities and local ports in this guide are lab examples. Generate new credentials for your own environment.
- The simulator dashboard can be explored independently. Full oneM2M forwarding requires the exact compatible Mobius source and configuration; see [DEPLOYMENT.md](DEPLOYMENT.md).
- Mobius is developed by KETI. Refer to the [upstream project](https://github.com/IoTKETI/Mobius) for its own terms. No repository-wide license has been assigned to this academic project; publication does not imply permission to redistribute or relicense third-party material.
- Do not add confidential data, unreviewed screenshots, deployment secrets or private evidence to Git. The included .gitignore helps prevent accidental additions.

## Acknowledgements

This project uses Eclipse Mosquitto, Node-RED, FlowFuse, SQLite, Nginx, OpenSSL and KETI Mobius. The respective upstream licenses apply.
