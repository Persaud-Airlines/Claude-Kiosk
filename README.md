# EduSafe
### Classroom sign-out, emergency roll-call and kiosk management for schools, by DE-TECH-TIVE TECHNOLOGIES Inc

A touchscreen kiosk beside every classroom door records when students leave and come back by reading their student card. Staff see it live. In a lockdown or fire, every kiosk switches to sign-in only and the school sees who is where.

* **Schools:** live view of who is out, emergency locator and roll-call, flags that respect medical accommodations.
* **Organizations (school boards):** their schools, rooms and kiosks, remote restart and reset, one subscription per school.
* **Platform operator:** every organization with its payments, locations and kiosks. Never student records.

| | |
|---|---|
| ![Operator overview](docs/screenshots/portal_operator_overview.png) | ![Rooms and kiosks of a location](docs/screenshots/portal_location.png) |
| ![Payments](docs/screenshots/portal_payments.png) | ![School dashboard](docs/screenshots/portal_dashboard.png) |
| ![Kiosk home](docs/screenshots/kiosk_08_home.png) | ![Kiosk confirmation](docs/screenshots/kiosk_11_confirm_identity.png) |

**Start here:** [docs/GUIDE.md](docs/GUIDE.md) (using it), [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) (server PC, Stripe, backups), [docs/FIRMWARE.md](docs/FIRMWARE.md) (kiosks). The kiosk pictures are drawn by the real firmware code in the desktop simulator (`firmware/sim`).

---

## Architecture

```
 Classroom (Slave)                                   Master / Host (Windows 10/11 Pro PC)
┌───────────────────────────────┐   HTTPS + X-Device-Token   ┌───────────────────────────────────────────┐
│ Waveshare ESP32-S3-Touch-LCD-7 │ ─────────────────────────▶ │ FastAPI (Python 3.11+)                    │
│  • LVGL 8.3 UI, state machine  │  /kiosk/scan-card (JPEG)   │  • OpenCV card detect + perspective warp   │
│  • USB UVC webcam (OTG)        │  /kiosk/events (+batch)    │  • OCR: PaddleOCR › EasyOCR › Tesseract    │
│  • NTP clocks LOCAL + UTC      │  /kiosk/heartbeat          │  • roster fuzzy match / auto-registration  │
│  • NVS offline event queue     │ ◀───────────────────────── │  • flag engine + exemptions                │
│  • setup wizard + pairing      │   config, lockdown state   │  • RBAC, Argon2id, JWT, TOTP, audit log    │
└───────────────────────────────┘                            │  • Stripe Checkout / Portal / Webhooks     │
                                                             │ PostgreSQL (or SQLite with one .env flag)  │
 Staff (desktop / tablet / phone)   HTTPS + WebSocket        │ React + Vite + Tailwind portal (same host) │
 ──────────────────────────────────────────────────────────▶ └───────────────────────────────────────────┘
```

## Repository layout

```
backend/    FastAPI API, OCR pipeline, flag engine, Stripe, Alembic migrations, pytest suite
frontend/   React 18 + Vite + Tailwind staff portal (served by the backend in production)
firmware/   ESP-IDF 5.3 + LVGL 8.3 kiosk firmware (PlatformIO); firmware/sim = desktop UI simulator
deploy/     Windows installer, scheduled tasks, backups, Cloudflare Tunnel, Postgres compose file
docs/       GUIDE · DEPLOYMENT · FIRMWARE · SECURITY · API · TESTING · screenshots
```

## Quickstart (Windows 10/11 Pro)

```powershell
# As Administrator, after installing Python 3.12 (for all users), Node 20 and Tesseract:
cd C:\
git clone -b ccr-40a6b7fc-82qtaf https://github.com/Persaud-Airlines/Claude-Kiosk.git DeTechtive
cd C:\DeTechtive
powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1 -PublicUrl https://edu.detechtive.ca
```

Development on the same PC: `cd backend; .\run.ps1` (http://localhost:8000).

For production (the scheduled task, the Cloudflare Tunnel, Stripe and backups), see **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**. To flash the kiosks, see **[docs/FIRMWARE.md](docs/FIRMWARE.md)**.

## Kiosk flow

`BOOT_SPLASH` (3.5 s) → `SETUP_WIZARD` (Welcome → Language EN/FR/ES → Wi-Fi scan/connect → `XXXX-XXXX` + QR pairing) → `HOME` (**SIGN OUT** / **SIGN IN**) → `SIGNOUT_SELECT` (6 school-configurable destinations) → `CAMERA_SCAN` (live preview, 2–3 frames/s to OCR) → `CONFIRM_IDENTITY` (**CANCEL** red / **RETAKE** yellow / **CONFIRM** green) → `SUCCESS_FEEDBACK` (auto-return after 3.0 s).

Extras beyond the base spec, added for crisis resilience:
* **Manual name entry** appears when the card reader or host is unreachable, or after 8 s without a read. These events are marked `MANUAL` in the portal.
* The **offline queue** keeps each event's original NTP timestamp and an idempotency key, and replays events in chronological order.
* **Lockdown mode** turns every kiosk's top bar red ("LOCKDOWN — SIGN IN HERE") and drives the roll-call.
* A **hidden 5-second press** on the clocks opens diagnostics (IP, RSSI, firmware, queue depth, camera). Re-pair and factory reset require the room-admin PIN, which the server verifies.

## Tests

```bash
cd backend && pip install -r requirements-dev.txt && pytest          # SQLite (default)
TEST_DATABASE_URL=postgresql+asyncpg://u:p@localhost/db pytest       # same suite on PostgreSQL
cd frontend && npm run build                                         # strict TypeScript build
cmake -S firmware/sim -B build-sim && cmake --build build-sim && ./build-sim/kiosk_sim out/   # kiosk UI screenshots
cd firmware && pio run -e kiosk-mock-camera                          # firmware build (needs PlatformIO registry access)
```

See [docs/TESTING.md](docs/TESTING.md) for what each layer covers and an end-to-end bench test with a mock camera.
