# Deployment guide

This guide reconstructs a local laboratory demonstration using the supplied files. It is a proposed installation procedure, not a verified installer. Use a fresh Ubuntu 26.04 LTS VM on an isolated network, take a VM snapshot, and do not run these commands on a shared or production host. Commands assume Bash and sudo access. Current packages may differ from the historical versions in [software-versions.md](software-versions.md).

## 1. Prepare the VM

Open the repository root in Ubuntu (copy it to the VM or clone it after publishing):

```bash
export REPO="$PWD"
test -f "$REPO/node-red/flows.json" || echo "Open the repository root first"
sudo apt update
sudo apt install -y git python3 openssl mosquitto mosquitto-clients nginx \
  sqlite3 docker.io apache2-utils nftables curl ca-certificates
sudo systemctl enable --now docker
timedatectl status
```

Check the VM clock is synchronized. The application accepts telemetry timestamps within two minutes of the server clock. Docker commands use sudo; avoid giving unnecessary users access to the Docker socket.

Check the installed versions:

```bash
python3 --version
openssl version
mosquitto -h | head -n 2
nginx -v
sudo docker version
sqlite3 --version
```

For the simulator-only demo, no Node.js installation on the host is necessary; Docker supplies it for Node-RED. Mobius requires a separate compatible Node.js v24 installation (original v24.24.0).

## 2. Create certificates locally

Mutual TLS (mTLS) means both the client and server prove their identity with certificates. Use a new lab CA. Do not use real production keys or commit any of these files. The example uses localhost/127.0.0.1 for server verification. For a different hostname or IP, issue a certificate with the correct subject alternative name (SAN) and update the relevant client configuration.

On the VM, create an empty CA workspace **outside the repository**. Run this only for a new CA; do not reset an existing certificate database.

```bash
umask 077
mkdir -p "$HOME/smartroom-pki"
cd "$HOME/smartroom-pki"
mkdir newcerts
touch index.txt
printf '1000\n' > serial
printf '1000\n' > crlnumber
```

Create the following OpenSSL configuration in this directory:

```bash
cat > openssl.cnf <<'EOF'
[ca]
default_ca = lab_ca
[lab_ca]
dir = .
database = $dir/index.txt
new_certs_dir = $dir/newcerts
serial = $dir/serial
crlnumber = $dir/crlnumber
private_key = $dir/ca.key.pem
certificate = $dir/ca.cert.pem
default_md = sha256
default_days = 365
default_crl_days = 30
policy = lab_policy
unique_subject = no
[lab_policy]
commonName = supplied
[server_cert]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:localhost,DNS:smartroom-server,IP:127.0.0.1
[client_cert]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = clientAuth
EOF
```

Generate an encrypted CA key and certificate. Choose a strong passphrase; it will be requested when signing certificates or issuing the CRL.

```bash
openssl req -x509 -newkey rsa:3072 -sha256 -days 1825 \
  -keyout ca.key.pem -out ca.cert.pem -subj "/CN=SmartRoom Lab CA" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,keyCertSign,cRLSign"
openssl req -new -newkey rsa:3072 -nodes \
  -keyout server.key.pem -out server.csr.pem -subj "/CN=localhost"
openssl ca -batch -config openssl.cnf -extensions server_cert \
  -in server.csr.pem -out server.cert.pem -notext
for cn in virtual-sensor-01 virtual-sensor-02 nodered-service; do
  openssl req -new -newkey rsa:3072 -nodes \
    -keyout "$cn.key.pem" -out "$cn.csr.pem" -subj "/CN=$cn"
  openssl ca -batch -config openssl.cnf -extensions client_cert \
    -in "$cn.csr.pem" -out "$cn.cert.pem" -notext
done
openssl ca -config openssl.cnf -gencrl -out ca.crl.pem
openssl verify -purpose sslserver -CAfile ca.cert.pem server.cert.pem
openssl verify -purpose sslclient -CAfile ca.cert.pem virtual-sensor-01.cert.pem virtual-sensor-02.cert.pem nodered-service.cert.pem
openssl crl -in ca.crl.pem -noout -lastupdate -nextupdate
export PKI="$PWD"
```

All three client common names (CNs) are required by the supplied ACL/flow. The Node-RED service uses the same client certificate for MQTT and the Mobius HTTPS proxy. The CA private key stays in a protected location and is never copied to services. The service private keys are not passphrase-encrypted to allow unattended operation, so file ownership and permissions matter. Renew the CRL before its nextUpdate and reload services after certificate/CRL changes; automated renewal was not verified in the original project.

## 3. Configure Mosquitto

The supplied example listens on all IPv4 interfaces. For the local simulator demo, change the installed copy to bind only 127.0.0.1. Use the same ACL rules; do not allow anonymous access or disable TLS validation.

```bash
sudo install -d -o root -g mosquitto -m 0750 /etc/mosquitto/smartroom-tls
for f in ca.cert.pem server.cert.pem server.key.pem ca.crl.pem; do
  sudo install -o root -g mosquitto -m 0640 "$PKI/$f" /etc/mosquitto/smartroom-tls/
done
sudo install -o root -g mosquitto -m 0640 "$REPO/mosquitto/smartroom.acl.example" /etc/mosquitto/smartroom.acl
sed 's/^listener 8883 0.0.0.0$/listener 8883 127.0.0.1/' \
  "$REPO/mosquitto/smartroom.conf.example" | sudo tee /etc/mosquitto/conf.d/smartroom.conf >/dev/null
```
Check that the main /etc/mosquitto/mosquitto.conf includes conf.d and that no other listener conflicts with 8883 or opens an unauthenticated port 1883. The collector expects /var/log/mosquitto/mosquitto.log with epoch timestamps; confirm the package's main configuration writes there.

```bash
sudo systemctl restart mosquitto
sudo systemctl status mosquitto --no-pager
sudo ss -lntp | grep ':8883'
```

Expected: listener on 127.0.0.1:8883. If it fails, inspect:

```bash
sudo journalctl -u mosquitto -n 50 --no-pager
```

The ACL permits sensor 01 and sensor 02 to publish their own discovery, telemetry and status topics, and nodered-service to read the authorized device topics. The supplied flow consumes discovery and telemetry; the simulator does not publish a separate status message.

## 4. Create the telemetry database

The schema has a sensor-registration trigger and a sequence table, but does not include the initial sequence row. Without this row, discovery fails with "Sequence missing".

Use the recorded Node-RED image for the first attempt:

```bash
export IMAGE='nodered/node-red@sha256:00fffe22270e5d7428240f1ba249dcb5ef7559e2744ffe0878d6d5eb94d032c8'
sudo docker pull "$IMAGE"
export NR_UID="$(sudo docker run --rm --entrypoint id "$IMAGE" -u)"
export NR_GID="$(sudo docker run --rm --entrypoint id "$IMAGE" -g)"
export NR_HOME=/opt/smartroom/node-red
sudo install -d -o "$NR_UID" -g "$NR_GID" -m 0750 "$NR_HOME/data" "$NR_HOME/data/database" "$NR_HOME/tls"
```

If Docker cannot retrieve the old digest for your platform, recover the original image or select a compatible version explicitly and record the substitution. Do not silently claim it is the original version.

For a fresh database only (do **not** reapply these CREATE statements to an existing database):

```bash
sudo sqlite3 "$NR_HOME/data/database/smartroom.db" < "$REPO/database/telemetry-schema.sql"
sudo sqlite3 "$NR_HOME/data/database/smartroom.db" \
  "INSERT INTO sensor_sequence(singleton,next_id) VALUES (1,1);"
sudo chown "$NR_UID:$NR_GID" "$NR_HOME/data/database/smartroom.db"
sudo chmod 0640 "$NR_HOME/data/database/smartroom.db"
sudo sqlite3 "$NR_HOME/data/database/smartroom.db" "PRAGMA integrity_check; SELECT * FROM sensor_sequence;"
```

Expected: ok, followed by 1|1. Keep database files and their directory writable by the Node-RED runtime. Under the container mount the database is /data/database/smartroom.db.

## 5. Set up Node-RED

Copy the flow and certificate files to the correct container mount paths.

```bash
sudo install -o "$NR_UID" -g "$NR_GID" -m 0640 "$REPO/node-red/flows.json" "$NR_HOME/data/flows.json"
sudo install -o "$NR_UID" -g "$NR_GID" -m 0400 "$PKI/ca.cert.pem" "$NR_HOME/tls/ca.cert.pem"
sudo install -o "$NR_UID" -g "$NR_GID" -m 0400 "$PKI/nodered-service.cert.pem" "$NR_HOME/tls/client.cert.pem"
sudo install -o "$NR_UID" -g "$NR_GID" -m 0400 "$PKI/nodered-service.key.pem" "$NR_HOME/tls/client.key.pem"
```

Install both required add-ons inside the image environment. If exact versions are recovered from the original VM, install them using package@version instead. The following is an **unpinned compatibility trial**, not guaranteed to reproduce the original add-ons.

```bash
sudo docker run --rm -v "$NR_HOME/data:/data" -w /data \
  --entrypoint npm "$IMAGE" install @flowfuse/node-red-dashboard node-red-node-sqlite
```

If SQLite native module loading fails, consult [node-red-node-sqlite documentation](https://flows.nodered.org/node/node-red-node-sqlite) and use a compatible image or rebuild according to its instructions. Do not install the old node-red-dashboard package; it is different from FlowFuse Dashboard 2.

For a fresh lab, set the runtime to listen only on loopback. Create a password hash using Node-RED's interactive admin command:

```bash
sudo docker run --rm -it --entrypoint node-red "$IMAGE" admin hash-pw
```

Make a local /data/settings.js with the following example (replace REPLACE_WITH_BCRYPT_HASH with the output from the command; choose your own administrator name). Do not overwrite existing settings without review.

```javascript
module.exports = {
    uiHost: "127.0.0.1",
    uiPort: 1880,
    flowFile: "flows.json",
    adminAuth: {
        type: "credentials",
        users: [{
            username: "admin",
            password: "REPLACE_WITH_BCRYPT_HASH",
            permissions: "*"
        }]
    }
};
```

Save it as /opt/smartroom/node-red/data/settings.js; set owner to the runtime UID/GID and mode 0640. This editor login is separate from the viewer login at Nginx. Do not publish the settings file containing the hash.

Start Node-RED with host networking on the Linux VM, so the flow's 127.0.0.1 broker and HTTPS endpoint resolve to the VM itself. Do not publish port 1880 externally.

```bash
sudo docker run -d --name smartroom-nodered --restart unless-stopped \
  --network host -v "$NR_HOME/data:/data" -v "$NR_HOME/tls:/tls:ro" \
  "$IMAGE"
sudo docker logs --tail 80 smartroom-nodered
sudo ss -lntp | grep ':1880'
```

Expected: no unknown-node errors, listener on 127.0.0.1:1880. Check the editor locally (or via administrator-only SSH port forwarding to 1880):

- Three tabs: Flow 1, Smart Room Dashboard, Automatic Sensor Discovery.
- Broker: 127.0.0.1:8883, MQTT v5, TLS on.
- Both TLS config nodes: /tls/client.cert.pem, /tls/client.key.pem, /tls/ca.cert.pem, verify server certificate enabled; server name localhost.
- Both SQLite config nodes: /data/database/smartroom.db, read/write.
- Dashboard base /dashboard, page /overview.

The copied flow is loaded at startup; no duplicate import is needed. If importing manually into a fresh editor using Menu > Import, deploy only once.

## 6. Configure the HTTPS dashboard

The exported Nginx examples reference custom log formats and a WebSocket connection map not included in the export. Add this compatible example before enabling the sites; it avoids recording authorization headers, bodies and query strings. On Ubuntu, place it in /etc/nginx/conf.d/smartroom-common.conf in the http context:

```nginx
map $http_upgrade $smartroom_dashboard_connection {
    default upgrade;
    '' close;
}
log_format smartroom_dashboard_security escape=json '{"timestamp":"$time_iso8601","status":$status,"remote_addr":"$remote_addr","uri":"$uri","username":"$remote_user","tls_protocol":"$ssl_protocol","client_verify":"$ssl_client_verify"}';
log_format smartroom_security escape=json '{"timestamp":"$time_iso8601","status":$status,"remote_addr":"$remote_addr","uri":"$uri","tls_protocol":"$ssl_protocol","client_verify":"$ssl_client_verify"}';
```

Install the local CA, leaf cert and key; Nginx's root master can read the key. Create the viewer account interactively (do not put its password on a command line):

```bash
sudo install -d -o root -g root -m 0750 /etc/nginx/smartroom-tls
sudo install -m 0644 "$PKI/ca.cert.pem" "$PKI/server.cert.pem" "$PKI/ca.crl.pem" /etc/nginx/smartroom-tls/
sudo install -m 0600 "$PKI/server.key.pem" /etc/nginx/smartroom-tls/
sudo install -d -o root -g www-data -m 0750 /etc/nginx/smartroom-auth
sudo htpasswd -c /etc/nginx/smartroom-auth/viewers.htpasswd viewer
sudo chown root:www-data /etc/nginx/smartroom-auth/viewers.htpasswd
sudo chmod 0640 /etc/nginx/smartroom-auth/viewers.htpasswd
sudo install -m 0644 "$REPO/nginx/smartroom-dashboard.example" /etc/nginx/sites-available/smartroom-dashboard
sudo ln -s /etc/nginx/sites-available/smartroom-dashboard /etc/nginx/sites-enabled/smartroom-dashboard
sudo nginx -t
sudo systemctl reload nginx
```

Use htpasswd without -c when adding another user to the existing file. Review/disable the stock default site if it exposes port 80 unnecessarily. Do not change existing unrelated hosts. Use only loopback or SSH tunneling, not public exposure.

Test from the VM:

```bash
curl -I --cacert "$PKI/ca.cert.pem" https://localhost:8443/dashboard/overview
curl -I --cacert "$PKI/ca.cert.pem" -u viewer https://localhost:8443/dashboard/overview
```

The first request should return 401; the second prompts for the password and should return a successful dashboard response. A browser is needed to verify WebSocket and chart updates. From Windows, use the tunnel described in [README.md](README.md#using-the-dashboard).

## 7. Run the virtual sensors

Create dedicated Linux accounts if they do not exist and install files with separate read access:

```bash
sudo install -d -m 0755 /opt/smartroom/simulators
sudo install -m 0755 "$REPO/simulators/publish_sensor.py" /opt/smartroom/simulators/publish_sensor.py
for id in 01 02; do
  user="smartroom-sim$id"
  cn="virtual-sensor-$id"
  if ! id "$user" >/dev/null 2>&1; then
    sudo adduser --system --group --no-create-home "$user"
  fi
  dest="/opt/smartroom/simulators/sensor-$id"
  sudo install -d -o "$user" -g "$user" -m 0700 "$dest"
  sudo install -o "$user" -g "$user" -m 0400 "$PKI/ca.cert.pem" "$dest/ca.crt"
  sudo install -o "$user" -g "$user" -m 0400 "$PKI/$cn.cert.pem" "$dest/client.crt"
  sudo install -o "$user" -g "$user" -m 0400 "$PKI/$cn.key.pem" "$dest/client.key"
done
```

Start sensor 01, wait until it is registered, then start sensor 02 in a second terminal:

```bash
sudo -u smartroom-sim01 python3 /opt/smartroom/simulators/publish_sensor.py --sensor 01 --interval 10
```

```bash
sudo -u smartroom-sim02 python3 /opt/smartroom/simulators/publish_sensor.py --sensor 02 --interval 10
```

Expected: periodic discovery and JSON telemetry messages. The flow refreshes the registry every 5 seconds, so initial telemetry may be rejected until synchronization completes.

Check your database in a third terminal:

```bash
sudo sqlite3 -header -column /opt/smartroom/node-red/data/database/smartroom.db \
  'SELECT sensor_id,device_id,certificate_cn FROM sensors ORDER BY sensor_id;'
sudo sqlite3 -header -column /opt/smartroom/node-red/data/database/smartroom.db \
  'SELECT sensor_id,temperature,humidity FROM telemetry ORDER BY reading_id DESC LIMIT 6;'
```

If this database was seeded with next_id=1 and sensor 01 registered first, expect SENSOR-001/VIRTUAL-SENSOR-01 and SENSOR-002/VIRTUAL-SENSOR-02. Discovery order may change allocation, but the identity should remain stable in the same database.

Open the HTTPS dashboard, check live charts, then stop and restart one simulator to check the watchdog. The original flow sends every accepted reading down a separate Mobius forwarding branch; until the next section is completed that branch is expected to report a connection error. This does not mean local telemetry storage failed.

## 8. Restore Mobius (full-system requirement)

This component **cannot be rebuilt exactly from the present export**. The local version record says 4.0.1, but the modified upstream files and database schema are deliberately excluded from the public release, and the complete matching source is not included. Do not substitute another KETI branch or unrelated Mobius4 release just because the version number looks similar.

First recover from the original VM (without exporting secrets):

```bash
git -C /opt/smartroom/mobius/source remote -v
git -C /opt/smartroom/mobius/source rev-parse HEAD
/opt/smartroom-node24/bin/node --version
sudo docker exec smartroom-nodered npm --prefix /data ls --depth=0
```

If Git metadata is absent, obtain the original upstream archive and its hash. Confirm the upstream license and notices, package.json and dependency lockfile. Recover the precise Mobius database initialization/resource creation procedure and a sanitized configuration template, not the real conf.json, database, admin origin secret or credential store. The public [Mobius reference](https://github.com/IoTKETI/Mobius) is useful background, not proof of the exact source revision.

Once the exact source is identified:

1. Install the correct Node.js v24 runtime at /opt/smartroom-node24 (the service unit expects bin/node there) and use the recorded dependency lockfile/install procedure. Create the dedicated iot service account if absent and the expected /opt/smartroom/mobius/source and /opt/smartroom/mobius/data paths with appropriate permissions.
2. Recover the authorized local modifications to acp.js, resource.js and log_safe.js from the original private development copy, confirm the precise upstream revision and license, then compare and apply them only where compatible. They are not distributed in this public repository.
3. Configure the original SQLite backend, with MOBIUS_SQLITE_PATH=/opt/smartroom/mobius/data/mobius.db. The original Mobius schema snapshot is not included or sufficient as a bootstrap; use the matching upstream initialization procedure and avoid initializing twice.
4. Initialize the CSE named Mobius and the SmartRoom AE/resource tree. Set up the authorized application origin CSmartRoomNodeRED, the SmartRoom parent and two containers virtual-sensor-01 and virtual-sensor-02. Grant only necessary retrieve/content-instance creation privileges to that origin and preserve separate private administration credentials.
5. Bind the HTTP backend to loopback port 7579. Review the smartroom-mobius.service unit and verify the process can start without external network access.
6. Use the backend guard described below before enabling normal application access. Do not expose port 7579 to the network.

When Mobius is ready, configure the HTTPS proxy:

```bash
openssl x509 -in "$PKI/nodered-service.cert.pem" -noout -serial
```

Copy nginx/smartroom-mobius.example to /etc/nginx/sites-available/smartroom-mobius and replace REPLACE_WITH_AUTHORIZED_CLIENT_SERIAL with the certificate's serial in the exact hexadecimal format Nginx reports (no serial= prefix). Enable the site, run sudo nginx -t, then reload Nginx.

A read-only probe using Node-RED's authorized certificate:

```bash
curl --cacert "$PKI/ca.cert.pem" --cert "$PKI/nodered-service.cert.pem" \
  --key "$PKI/nodered-service.key.pem" \
  -H 'X-M2M-RI: lab-verify-001' -H 'X-M2M-RVI: 3' \
  https://127.0.0.1/Mobius/SmartRoom
```

The proxy sets the application origin header. Valid forwarding should produce HTTP 201, oneM2M response status 2001 and matching content in the Node-RED "Verify Mobius Response" node. Validate that both sensors' content instances exist and unauthorized clients are rejected. Do not use curl -k.

## 9. Enable background services and security collection

Only after manual checks succeed on an isolated VM:

- Install the two reviewed virtual sensor units into /etc/systemd/system/. Stop manually launched sensor copies first. Run sudo systemctl daemon-reload, then sudo systemctl enable --now smartroom-virtual-sensor-01.service smartroom-virtual-sensor-02.service.
- Initialize /opt/smartroom/security/database/security.db using database/security-schema.sql only once. Keep the security directory root-owned/private. Install the Python collectors, purge script and run_collectors.sh in /opt/smartroom/security/scripts with executable permissions on the shell script. Use Linux LF line endings.
- Review the collector service and timer; they expect the Node-RED Docker container to be named smartroom-nodered, the Nginx access log files from the examples, the Mosquitto log path and Mobius journal. The OS collector expects traditional /var/log files; verify that logging is available. If Mobius is absent, do not claim the full collection coverage.
- For the retention unit, put the base unit and its separately marked 10-filesystem-access.conf drop-in into their respective systemd paths rather than treating the exported effective text as a single replacement. Review the permissions and capabilities.
- Before starting the backend guard, inspect the existing nftables/firewall configuration, ensure root and the Nginx worker UID (33 in the example) are the intended permitted local clients, and verify Mobius is loopback only. The rule is a dedicated table, not a replacement for the complete firewall. Preserve administrator SSH access. Copy security/backend-guard.nft to /etc/smartroom-firewall/backend-guard.nft and review the unit before starting. The guard deliberately rejects other local users' access to port 7579.

Example security database setup on a new VM:

```bash
sudo install -d -m 0700 /opt/smartroom/security/database /opt/smartroom/security/scripts
sudo sqlite3 /opt/smartroom/security/database/security.db < "$REPO/database/security-schema.sql"
sudo chmod 0600 /opt/smartroom/security/database/security.db
sudo install -m 0700 "$REPO"/security/collect_*.py "$REPO/security/purge_expired_events.py" "$REPO/security/run_collectors.sh" /opt/smartroom/security/scripts/
```
After installing and reviewing the units, verify them with systemd-analyze verify. Reload systemd, then start the collectors once and check the logs before enabling the timers:

```bash
sudo systemctl daemon-reload
sudo systemctl start smartroom-security-collect.service
sudo journalctl -u smartroom-security-collect.service -n 50 --no-pager
sudo python3 /opt/smartroom/security/scripts/purge_expired_events.py --help
sudo systemctl enable --now smartroom-security-collect.timer smartroom-security-retention.timer
systemctl list-timers --all | grep smartroom
```

The collection timer runs approximately every five minutes and the retention timer runs daily at 03:00 UTC. The retention service applies deletion of expired security events, so verify the database and policy first. Local telemetry cleanup runs from the Node-RED daily inject node. Keep periodic backups privately and review their separate retention policy.

### Start / stop / inspect

```bash
sudo systemctl status mosquitto nginx
sudo docker logs --tail 60 smartroom-nodered
sudo systemctl status smartroom-virtual-sensor-01 smartroom-virtual-sensor-02
sudo systemctl stop smartroom-virtual-sensor-01 smartroom-virtual-sensor-02
sudo systemctl start smartroom-virtual-sensor-01 smartroom-virtual-sensor-02
```

Use sudo docker stop smartroom-nodered to stop the flow and sudo docker start smartroom-nodered to resume it. Stopping a service does not delete its data; do not delete the bind-mounted directories. Only run commands for components already installed.

## Troubleshooting

| Problem | Check |
|---|---|
| MQTT connection refused | Mosquitto status/log, port 8883 and loopback binding |
| TLS authentication fails | Correct CA, service key permissions, client CN, server SAN, clock and CRL validity |
| Dashboard says registry unavailable | Sequence row exists, SQLite config path and database directory permissions |
| Unknown Node-RED nodes | Install FlowFuse Dashboard 2 and node-red-node-sqlite inside /data; restart container |
| No live readings | Simulator logs, discovery registration, MQTT ACL, fresh timestamps and 5-second registry refresh |
| HTTPS 401 | Use the viewer password, not Mobius or Node-RED editor credentials |
| HTTPS 502 | Node-RED running on VM loopback port 1880; Docker host networking |
| Mobius forwarding fails | Restore upstream source and resource tree; check authorized certificate serial, backend, access policy and response |
| Charts disappear after restart | Check preserved SQLite data and historical query; runtime state is rebuilt from database |
| Security events missing | Check log paths/formats, collector logs, source coverage and database permissions |

## Acceptance checklist

- [ ] Broker rejects a connection without a client certificate.
- [ ] Authorized clients cannot publish outside their own topics.
- [ ] Both virtual sensors are registered and publish numeric readings.
- [ ] IDs remain unchanged when a sensor restarts.
- [ ] Duplicate / out-of-range readings are not inserted.
- [ ] Dashboard login is required; the Node-RED editor and backend are inaccessible from untrusted networks.
- [ ] Sensor becomes offline when telemetry stops and online on return.
- [ ] Both Mobius containers receive valid content instances (full system only).
- [ ] Security collectors record events and retention behaves correctly.
- [ ] Review pending tests in [security/risk-register.md](security/risk-register.md).

The supplied export does not contain automated test files or physical ESP32 firmware. The checklist is a suggested verification plan, not a claim all checks were rerun. Keep local copies of configuration, version lockfiles and sanitized results for reproducibility; never commit private credentials or raw confidential evidence.
