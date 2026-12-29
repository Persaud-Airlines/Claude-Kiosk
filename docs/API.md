# API reference (summary)

Interactive documentation: `http://<host>:8000/api/docs` (switched off when `ENVIRONMENT=production`). All paths start with `/api/v1`.

**Access:** O = platform operator, G = organization administrator (own organization), A = principal or school administrator (own school), T = teacher (own school). Anything outside a caller's own organization or school answers `404`.

## Kiosks as devices (headers `X-Device-Token`, `X-Device-UID`)
| Method | Path | Purpose |
|---|---|---|
| POST | `/kiosk/pair/init` | *(no sign-in)* `{device_uid, serial_number?, firmware_version}` → pairing code, secret, QR address |
| GET | `/kiosk/pair/status/{device_uid}` | header `X-Pairing-Secret` → `pending`, `expired`, `revoked`, or `paired` with the token (delivered once) |
| GET | `/kiosk/config` | School, room, name, destinations, timezone, emergency, whether everyday use is off |
| POST | `/kiosk/heartbeat` | Health report; answers with the config and a waiting `command: {id, type}` |
| POST | `/kiosk/commands/{id}/ack` | `{succeeded, message?}`. Confirming a factory reset ends the kiosk's access |
| POST | `/kiosk/scan-card` | JPEG body → name, confidence, `scan_session_id` |
| POST | `/kiosk/events`, `/kiosk/events/batch` | One sign-in or sign-out; offline replay (idempotent on `client_event_id`) |
| POST | `/kiosk/verify-pin`, `/kiosk/unpair` | PIN for the kiosk's own menu; reset on site |

A `401` with the detail `device_revoked` tells a kiosk to erase itself; it is sent only for access that was ended on purpose. `device_unknown` means that the server has no record of the kiosk: it keeps everything and may be paired again without the PIN. Any other `401` means "try again later". `423 kiosk_unavailable`: the school has not paid and there is no emergency.

## Organizations, locations, kiosks, payments
| Method | Path | Access |
|---|---|---|
| GET, POST | `/organizations` | O (G reads its own) |
| GET, PATCH, DELETE | `/organizations/{id}` | O, G (deleting: O, with name and password) |
| GET, POST | `/organizations/{id}/admins` | O, G |
| POST | `/organizations/{id}/locations` | O, G |
| GET | `/locations`, `/locations/{id}` | O, G (`/{id}` also A): rooms with their kiosks, billing, recent commands |
| PATCH, DELETE | `/locations/{id}` | O, G (deleting: with name and password) |
| GET, POST | `/locations/{id}/admins` | G (O may only POST: add or help a principal) |
| POST | `/locations/{id}/restart-kiosks` | O, G, A |
| GET | `/kiosks?school_id&organization_id&q&state` | O, G, A |
| POST | `/kiosks/claim` | O, G, A: pairing code plus room |
| GET, PATCH, DELETE | `/kiosks/{id}` | O, G, A: details, `{name?, classroom_id?}`, remove |
| POST, GET | `/kiosks/{id}/commands` | O, G, A: `{command: RESTART, IDENTIFY or FACTORY_RESET}`. `409` during an emergency |
| DELETE | `/kiosks/{id}/commands/{id}` | O, G, A: withdraw a command the kiosk has not received |
| GET | `/kiosks/{id}/log` | A |
| GET | `/payments`, `/payments/summary`, `/payments/export.csv` | O, G, A (each its own) |
| POST | `/payments/manual`, `/payments/{id}/void`, `/payments/sync` | O |
| GET | `/billing/status` | whoever sees the location: state, plan, prices |
| POST | `/billing/create-checkout-session`, `/billing/create-portal-session` | whoever pays for the location. `{school_id?, plan: "month" or "year"}` |
| POST | `/billing/webhook` | Stripe (signed) |
| GET | `/admin/overview`, `/admin/activity` | O |

## School records (A, T unless noted)
| Area | Paths |
|---|---|
| School | `GET /schools/current`, `PATCH /schools/{id}` (A), `GET /schools/{id}/dashboard`, `POST /schools/{id}/emergency?kind=LOCKDOWN or FIRE&active=` (ending one: A) |
| Classrooms | `GET /schools/{id}/classrooms`, `POST` (A), `PATCH`, `DELETE /schools/classrooms/{id}` (A) |
| Live | `GET /classrooms/{id}/events`, `/schools/{id}/events`, `/schools/{id}/out-now`, `POST /events/staff`, WebSocket `/ws/schools/{id}` (first message `{"token": "…"}`) |
| Locator | `GET /schools/{id}/locate?q=`, `/students/{id}/locate`, `/schools/{id}/roll-call` |
| Students | `GET, POST /students`, `PATCH /students/{id}` (A), `POST /students/import` (A), `GET /students/{id}/events`, `/students/{id}/events.csv` (A) |
| Accommodations, flags | `GET /students/{id}/exemptions`, `POST /exemptions`, `PATCH /exemptions/{id}`, `GET /flags`, `PATCH /flags/{id}` |
| Staff, audit log | `GET, POST /users` (A), `GET /audit-logs` (A) |

## Accounts
`POST /auth/login`, `/auth/mfa/verify`, `/auth/refresh`, `/auth/logout`, `/auth/logout-all`, `/auth/change-password`, `/auth/mfa/{enroll,confirm,disable}`, `/auth/set-password/check`, `/auth/set-password` (one-time link), `GET /auth/me`, `/auth/providers`, `/auth/google/start`.
`PATCH, DELETE /users/{id}` and `POST /users/{id}/password-link` work for people the caller may manage.
