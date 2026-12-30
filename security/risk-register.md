# Smart Room Security Risk Register

## W01 - Unsupported operating system

- Component: Ubuntu 25.10 server
- Support status: End of life
- End-of-life date: 9 July 2026
- Risk rating: High (provisional)
- Status: Intentionally deferred
- Purpose: Academic weakness demonstration
- Existing controls: Restricted SSH, UFW,
  mTLS, HTTPS, access control and monitoring
- Recommended remediation: Ubuntu 26.04 LTS
- Specific exploitable CVEs: Not tested
- Residual risk: Open

## Outstanding implementation and verification gaps

| ID | Item | Status |
|---|---|---|
| L01 | Physical ESP32 integration | Pending CSR |
| L02 | MQTT external hostname/IP validation | Pending |
| L03 | Runtime revoked certificate rejection | Pending test |
| L04 | Full VM reboot persistence | Pending test |
| L05 | WebSocket upgrade verification | Pending test |
| L06 | Durable Mobius outage replay | Not implemented |
| L07 | Shared service UID isolation | Review required |
| L08 | ACP self-privilege management | Review required |
| L09 | Security denial-event coverage | Partial |
| L10 | Automated CRL renewal | Not verified |

These gaps are not classified as passed controls.
The system is an academic prototype and is not
certified against ISO/IEC 27001 or ETSI EN 303 645.
