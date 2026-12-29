# Security & Student-Data Protection

> **Note on scope:** the original specification was cut off at Section 4 ("1. **Auth…"). The controls below are the defence-in-depth baseline implemented in its place. Review them against your board's privacy obligations (e.g. MFIPPA / PIPEDA in Ontario, FERPA / COPPA in the US) and tell us about anything else Section 4 required.

## Identity & access
| Control | Implementation |
|---|---|
| Passwords | **Argon2id** (m=64 MiB, t=3, p=4); hashes upgrade automatically on login. Minimum 12 characters using 3 character classes. |
| Brute force | 5 failures lock the account for 15 min (HTTP 423). Sign-in is rate-limited per account, two-factor codes to 10 tries a minute per account. A whole school shares one public address, so the limit per address is only a flood ceiling: otherwise a staff room signing in during a lockdown would lock itself out. Timing is equalised for unknown e-mails, so they can't be enumerated. |
| Sessions | 30-min **JWT access token kept in memory only** (never in localStorage). 12-h refresh token in an `HttpOnly; SameSite=Strict; Path=/api/v1/auth` cookie (`Secure` in production). `token_version` revokes every session on password change, MFA change, role change, deactivation or "log out everywhere". |
| MFA | Optional **TOTP** (RFC 6238) per user. Enrolling shows a QR code; the secret is Fernet-encrypted at rest. |
| New accounts and lost passwords | One-time links. The person chooses their own password, so nobody else ever knows it. A link works once, for 7 days (invitation) or 24 hours (reset); a newer link ends older ones. The token follows the `#`, so browsers never send it in a web address and it cannot end up in a log. |
| Roles | `SUPERSUDO` (platform operator), `ORG_ADMIN` (organization), `PRINCIPAL`, `SCHOOL_ADMIN`, `TEACHER`. Who may manage whom is one table: `MANAGEABLE` in `services/accounts.py`. |
| Who sees student records | **Only the school's own staff.** The operator and organizations get locations, rooms, kiosks and billing, never students, sign-ins, flags, accommodations, the live feed or teachers. `test_platform_privacy.py` checks every one of those addresses for both roles. What they do in a school appears in that school's audit log. |
| Tenant isolation | Student records go through `resolve_school_id` / `ensure_same_school`; rooms, kiosks and billing through `get_location` / `get_organization`. Cross-tenant IDs return **404**, so other schools' resources are not revealed to exist. Covered by `test_tenant_isolation`. |

## Kiosks
* **Pairing:** an 8-character code from an unambiguous alphabet, valid for 15 minutes, collision-checked. The kiosk also receives a random **pairing secret** and must present it while polling, so knowing a device UID is not enough to steal a token. The token is delivered **exactly once**.
* **Device tokens:** 320-bit random values. Only the **SHA-256 digest** is stored. Removing a kiosk ends its access at once, and the unit erases itself the next time it connects. It does so only when it reads the exact answer `device_revoked`: a login page or proxy in front of the server can never wipe your kiosks. The server gives that answer only for access it remembers ending, so a lost or restored database cannot wipe them either. A kiosk without a record on the server can be paired again without the PIN, since no school could check it.
* **Remote commands** (restart, identify, factory reset) are never delivered during a lockdown or fire. An undelivered restart expires after 10 minutes. The kiosk stores the id of the last command, so none runs twice.
* **Moving a kiosk to another school** never moves names with it: before re-pairing, sign-ins that are still waiting are sent to the old school and the rest is erased.
* **Nobody at the kiosk:** after 45 seconds without a touch it returns to the home screen, so a name never stays on the screen for the next student and the camera stops sending pictures.
* **Serial numbers** are reported by the device, so they are never trusted across schools: a forged one cannot affect another school's kiosk (`test_a_serial_number_never_affects_another_school`).
* Each request is rate-limited per device. `X-Device-UID` must match the token's device.
* Card images are at most 2.5 MB, must be JPEG/PNG (checked by magic bytes, not just headers) and 160–4096 px. They are processed **in memory and never stored**. Only the OCR result is kept (24 h `card_scan_sessions` rows, linked to events).
* Client timestamps are trusted only within ±5 min online, or up to 72 h old for offline replays. Future timestamps are clamped to server time.
* Firmware secure profile: **flash encryption, Secure Boot v2 and encrypted NVS**, so the device token, Wi-Fi password and offline queue are encrypted at rest; serial console disabled. The kiosk admin PIN is verified **server-side**, with Argon2 hashing and a limit of 5 tries/min.
* TLS: Mozilla CA bundle by default (e.g. Cloudflare Tunnel), or a pinned private CA via `certs/host_ca.pem`.

## Data protection
* **Health / IEP information:** exemption `reason_notes` and MFA secrets are **Fernet-encrypted columns** (`FIELD_ENCRYPTION_KEY`). Exemption category and notes are returned only to admin roles. Teachers see "Approved Accommodation on File". Every admin read is audited (`VIEW_STUDENT_EXEMPTION`).
* **Audit log** (`security_audit_logs`): logins (success, failure, lockout), MFA, pairing and revocation, lockdown start/end, every locator search (`LOCKDOWN_SEARCH`, which logs the query length, not the name), roster imports, staff-entered events, user/role changes, settings changes, Stripe status changes, kiosk PIN attempts. There is no API to edit or delete entries.
* `hall_pass_events` is **append-only** through the API: no update/delete endpoints.
* **Retention:** sign-ins, flags, commands and audit entries are erased after 90 or 180 days (each school chooses); scan results after 24 h. Payments are the operator's financial records and are not erased.
* **Data minimisation:** no student photos, no images on disk (`OCR_DEBUG_DIR` is refused in production), no PII in URLs (WebSocket auth uses the first message, not a query string).

## Windows host
* Student data is protected at rest by **BitLocker** (Windows 10/11 Pro). `install.ps1` checks it and warns if it is off.
* The whole program folder is restricted with `icacls` to SYSTEM, Administrators and the installing user. Folders on `C:` can otherwise be changed by any user of the PC, and the server runs with system rights.
* Requests are not written to log files, so staff addresses are not collected there.
* The server runs as **NT AUTHORITY\SYSTEM** from a scheduled task, bound to `127.0.0.1` and reachable only through the Cloudflare Tunnel. No inbound firewall ports are opened.

## Transport & browser hardening
`Strict-Transport-Security` (production), CSP (`default-src 'self'`, `frame-ancestors 'none'`), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cache-Control: no-store` on all API responses, a strict CORS allow-list, and OpenAPI docs disabled in production. The server **refuses to start in production** with default secrets, insecure cookies or OCR debug mode.

## Safety-first availability
An unpaid school's kiosks stop taking everyday sign-ins after 7 days of grace. Lockdown and fire sign-in, the locator and the roll-call are never switched off (`test_unpaid_school_kiosks_unavailable_but_emergencies_still_work`). Calls to Stripe run outside the server's main loop and never while the database is locked, so a slow Stripe cannot delay a sign-in. Kiosks keep working offline and replay events later. Any staff member can **start** a lockdown roll-call; only admins can **end** one.

## Scaling out / known limits
* The rate limiter and realtime hub are **in-process**, so run one uvicorn worker (the scheduled task does). To run several workers or hosts, back `SlidingWindowLimiter` and `RealtimeHub` with Redis (same interfaces) and move the maintenance loop to a single scheduler.
* Measured on a 4-core PC with SQLite: 40 kiosks scanning at the same moment, sign-ins saved in about 30 ms, cards read in 0.4 s (median) to 3 s (slowest). Reading cards is what needs processor power: about 7 cards per second on 4 cores.
* Manual name entry on kiosks (the fallback when the camera or host is down) is inherently spoofable. Such events are tagged `MANUAL` in every view so staff can tell them apart.
* OCR can misread a name. That is why the student must **confirm** it on the kiosk, roster matching corrects near-misses, and a student number only matches when the printed name also agrees (`test_student_number_requires_matching_name`).

## Reporting
Send vulnerabilities privately to the platform operator. Do not open public issues containing student data.
