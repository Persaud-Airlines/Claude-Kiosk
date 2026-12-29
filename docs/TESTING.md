# Testing

| Layer | Command | Covers |
|---|---|---|
| Server (SQLite and PostgreSQL) | `cd backend && pytest` · `TEST_DATABASE_URL=postgresql+asyncpg://… pytest` | Kiosk flow with real OCR, offline replay, emergencies, organizations and tenant isolation, privacy of student records, payments (late, repeated and out-of-order Stripe notices, refunds, cheques), remote commands, one-time links, rate limits at school size, upgrades from older databases, operator tools. Tests never contact Stripe. |
| Portal | `cd frontend && npm run build` | Strict TypeScript and the production bundle |
| Kiosk screens | `firmware/sim` | The real UI code draws every screen and checks behaviour, e.g. that a lockdown closes whatever covers the sign-in screen |
| Firmware | `pio run -e kiosk` / `-e kiosk-mock-camera` | Full build for the ESP32-S3 |
| Windows | CI job `windows-install` | A real installation on Windows: install, sign in, update, check that data and settings survived, nightly backup, restart, uninstall |

Everything runs on GitHub for every push (`.github/workflows/ci.yml`).

## OCR bench test
```bash
cd backend
python scripts/make_test_card.py --first Émilie --last "O'Brien" --layout labels -o /tmp/card.jpg
python -c "from app.services.ocr import analyze_card_image as a; print(a(open('/tmp/card.jpg','rb').read()))"
```
Photograph a few of the school's real cards in the enclosure and run them the same way before go-live. If confidence is low, raise lighting diffusion, or set `OCR_ENGINE=easyocr`/`paddle`.

## End-to-end bench test (no webcam)
1. Start the backend and `python scripts/seed_demo.py`.
2. Flash `pio run -e kiosk-mock-camera -t upload`, complete the wizard and pair the kiosk to Room 204 in the portal.
3. Tap **SIGN OUT → Washroom**. The mock card ("Jordan Taylor") is uploaded, then **CONFIRM** takes you to **Signed out successfully**. The portal dashboard updates live.
4. Turn off the access point and do **SIGN IN** → "Card reader offline — type your name". Enter the name, **CONFIRM**, and you should see "Saved on this kiosk". The Wi-Fi symbol turns red.
5. Restore Wi-Fi. Within about 10 s the queued event appears in the portal with an *offline* badge and its original time.
6. In the portal, **Emergency Locator → Start lockdown**. The kiosk top bar turns red within one heartbeat (≤ 30 s). Sign the student in on a second kiosk and search their name: the current room shows the **cross-room** badge.
