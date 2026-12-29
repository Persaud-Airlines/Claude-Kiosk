# Deploying the Master / Host on Windows 10 or 11 Pro

This guide covers a single Windows PC running the server, PostgreSQL or SQLite, and a Cloudflare Tunnel for `https://edu.detechtive.ca`. The same PC can run for a whole board, but read the **Scaling** notes at the end first.

## 1. Requirements
| Item | Why |
|---|---|
| Windows 10 (22H2) or Windows 11 **Pro** | BitLocker disk encryption for student data |
| Python **3.12**, *Install for all users* | The server runs as SYSTEM (a background service), which cannot use a per-user Python |
| Node.js **20 LTS** | Builds the staff portal once |
| Tesseract OCR (UB Mannheim installer) | Reads student cards. Tick "Additional language data" for French/Spanish |
| `cloudflared` (MSI from GitHub) | Publishes the server through the tunnel |
| Git | To clone the repository |
| PC set to never sleep, on UPS if possible | Kiosks and the locator must stay reachable |

Install the tools, then open **PowerShell as Administrator** for everything below.

## 2. Get the code
```powershell
cd C:\
git clone -b ccr-40a6b7fc-82qtaf https://github.com/Persaud-Airlines/Claude-Kiosk.git DeTechtive
cd C:\DeTechtive
```
Use `C:\DeTechtive` rather than a folder inside your user profile, so the service account can always read it.

## 3. Allow the scripts to run (once)
```powershell
Set-ExecutionPolicy -Scope LocalMachine RemoteSigned
```
The install script is also run with `-ExecutionPolicy Bypass`, so this step is optional for it.

## 4. Install
```powershell
powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1 -PublicUrl https://edu.detechtive.ca
```
The script:
1. checks Python, Node.js, Tesseract and BitLocker, and warns about anything missing,
2. downloads the Python packages and builds the portal (on an update, the old version keeps running meanwhile),
3. on an update: backs up the database,
4. stops the old server, switches to the new version and keeps `backend\.env` and all data (first install: creates `.env` with new secrets),
5. restricts the program folder to SYSTEM, Administrators and you,
6. registers two scheduled tasks that run as SYSTEM: **DE-TECH-TIVE Server** (starts with the PC, restarts if it stops) and **DE-TECH-TIVE Backup** (every night at 02:15),
7. starts the server and checks that the **new** version answers,
8. installs the Cloudflare Tunnel with the token you paste. An existing tunnel service is left alone; add `-ReplaceTunnel` to change its token.

### Choosing SQLite or PostgreSQL
* **SQLite (default)**: a single file in `backend\data\detechtive.db`. Tested with 40 kiosks signing students in at the same moment.
* **PostgreSQL 16** (recommended for a large board): decide this **before the first installation**. There is no tool yet that moves existing data from SQLite. Install PostgreSQL with the EDB installer, create a database and user, then install with
  ```powershell
  powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1 -PublicUrl https://edu.detechtive.ca -PostgresUrl "postgresql+asyncpg://detechtive:PASSWORD@localhost:5432/detechtive"
  ```
  Add `pg_dump` (in PostgreSQL's `bin` folder) to PATH, or set the `PG_DUMP` variable, so backups work.

## 5. Check it works
1. Open `https://edu.detechtive.ca`. You should see the website, with the sign-in page under **Staff sign in** (`/app`). Before the tunnel is set up, use `http://127.0.0.1:8000` on the PC.
2. Open `backend\data\INITIAL_ADMIN_PASSWORD.txt`, sign in as the admin shown in it, change the password, enable MFA under **My account**, then **delete that file**.
3. Check `backend\logs\` for errors. Each start writes `server-<time>.log`; errors go to `server-<time>-error.log`.

## 6. Cloudflare Tunnel
In the Cloudflare Zero Trust dashboard, the published route should read:

| Hostname | Service |
|---|---|
| `edu.detechtive.ca` | `http://localhost:8000` |

To use a different tunnel, run `install.ps1 -ReplaceTunnel` and paste its token. Kiosks and staff then reach the server through the tunnel, and **no inbound ports need to be opened** on the router or the Windows firewall.

## 7. First steps in the portal
See [GUIDE.md](GUIDE.md): adding organizations, locations and kiosks, payments, and what to do when something is wrong.

## 8. Kiosks
* Kiosks use `https://edu.detechtive.ca` unless you change it with the gear icon on their Wi-Fi screen.
* Flash them with the `kiosk` build ([FIRMWARE.md](FIRMWARE.md)). The `kiosk-mock-camera` build always shows the sample card.

## 9. Card payments (Stripe)
Stripe takes the payments. This server follows along: new subscriptions, payments, failed cards, refunds and cancellations appear by themselves within seconds.

1. In Stripe, open **Developers > API keys** and choose **Create secret key**. Name it `EduSafe` and copy it (`sk_live_…`). Stripe shows it only once. Never send it to anyone, and never paste it into a chat.
2. On the server PC, in an Administrator PowerShell:
   ```powershell
   cd C:\DeTechtive
   powershell -ExecutionPolicy Bypass -File deploy\windows\connect-stripe.ps1
   ```
   Paste the key when it asks. The script finds or creates the prices ($49.99 CAD a month, $499 CAD a year), the customer page and the webhook, saves the settings on this PC, restarts the server and checks the connection. You should see **Everything is connected**. Running it again creates nothing twice.

Check the connection at any time with `connect-stripe.ps1 -Check`.

* **Try it without real money first:** create the key in a Stripe *sandbox* (`sk_test_…`) and pay with card number `4242 4242 4242 4242`. To go live, remove the `STRIPE_…` values from `backend\.env` and run the script with the live key.
* **Other prices:** set `SCHOOL_PRICE_MONTH_CENTS` and `SCHOOL_PRICE_YEAR_CENTS` in `backend\.env`, run the script again, and change the prices in `site\index.html`. New subscriptions pay the new price. Existing ones keep theirs.
* **Tax:** nothing is added to the prices. If you have to charge HST, register it in Stripe Tax first and have automatic tax switched on in the program.
* **Start subscriptions in EduSafe**, with **Subscribe** or a payment link, not by hand in Stripe. Otherwise EduSafe cannot know which school they are for.

Without Stripe you can still record payments yourself, so schools keep working.

## 10. Security checklist
* **BitLocker on** for the system drive (Settings > Privacy & security > Device encryption). Pro edition has a full BitLocker option under Control Panel > BitLocker Drive Encryption.
* **Windows Update** set to install automatically, and the PC restarted at night (the server restarts itself after a reboot).
* **Use Windows 11 if your hardware supports it.** Windows 10 reached end of support in October 2025, so it no longer receives security fixes.
* Keep `backend\.env` and `backend\backups` private. The install script restricts them to SYSTEM, Administrators and your user account.
* Do not run the tunnel and the local server on a PC that other people use to browse the web.

## 11. Operations
| Task | How |
|---|---|
| Logs | `backend\logs\` |
| Backups | Nightly at 02:15 to `backend\backups\` (30 days kept). Run one now: `Start-ScheduledTask "DE-TECH-TIVE Backup"` |
| **Second backup** | A backup on the same disk does not survive the disk. Set `BACKUP_COPY_DIR=E:\EduSafe` in `backend\.env` (an encrypted USB drive). Also keep a copy of `backend\.env` in a password manager: without its key, medical notes in a backup cannot be read |
| Restore a backup | `powershell -ExecutionPolicy Bypass -File deploy\windows\restore.ps1` lists them; add `-File NAME` to put one back. It checks the file first and saves the current data |
| Restart the server (after changing `.env`) | `powershell -ExecutionPolicy Bypass -File deploy\windows\restart.ps1` as Administrator |
| Update to a new version | `git stash`, `git pull`, then `powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1`. (`git stash` puts changed program files aside, which would stop the update. Your settings and data are not affected.) Kiosks are without a server for well under a minute and keep sign-ins until it is back |
| Lost operator password | `cd backend; .\.venv\Scripts\python scripts\operator_access.py` |
| Remove the services | `powershell -ExecutionPolicy Bypass -File deploy\windows\uninstall.ps1` (keeps your data) |

### When the server PC is broken
You need two things from the old PC: a **backup** and its **`backend\.env`**. That is why both belong somewhere else too (see "Second backup").

1. On the new PC, follow steps 1 and 2 of this guide.
2. Copy the saved `.env` to `C:\DeTechtive\backend\.env`.
3. Run `install.ps1` (step 4) and paste the tunnel token from the Cloudflare dashboard. The address stays the same.
4. `powershell -ExecutionPolicy Bypass -File deploy\windows\restore.ps1 -File E:\EduSafe\detechtive-….db.gz`

Sign in with your old password. The `INITIAL_ADMIN_PASSWORD.txt` written on the new PC no longer applies, so delete it.

Kiosks reconnect by themselves. In the meantime they keep taking sign-ins and send them later. A kiosk that was paired after the backup was made shows "Not registered" (hold the clock for 5 seconds): choose **Re-pair** there, no PIN is needed.

Without the old `.env` everything works except what was encrypted with it: notes on medical accommodations have to be entered again, and staff with two-factor sign-in need a reset (yourself: `operator_access.py EMAIL --reset-two-factor`).

## 12. Developing on Windows (without the service)
```powershell
cd C:\DeTechtive\backend
.\run.ps1              # http://localhost:8000, auto-reloads, reachable on the LAN
.\run.ps1 -Production  # the production settings, bound to 127.0.0.1 for the tunnel
```

## Scaling
* The realtime feed and rate limiter run inside one server process, so keep **one** worker (the scheduled task does this).
* A single PC handles many schools. Reading cards is what needs processor power: about 7 per second on 4 cores. For a whole board, use a separate PC for the server and the database, and see `docs/SECURITY.md` ("Scaling out").

## 13. Google sign-in (staff)
Schools can sign staff in with Google. Only accounts that a principal has already added are accepted, and only from the school's allowed email domains.

1. In Google Cloud Console, create a project and an **OAuth client ID** of type **Web application**.
2. Add this authorized redirect URI: `https://edu.detechtive.ca/api/v1/auth/google/callback`
3. Put the client ID and secret in `backend\.env`:
   ```
   GOOGLE_CLIENT_ID=...apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=...
   ```
4. Run `restart.ps1`. The Google button appears on the sign-in page.
5. For each school, set **School Settings → Google sign-in email domains** (for example `lakeview.edu.ca`).

The platform operator (you) always signs in with a password and an authenticator app. Google sign-in is not offered for that account.

## 14. One domain
Everything is served from `https://edu.detechtive.ca`:

| Path | What |
|---|---|
| `/` | Public marketing site (`site\`) |
| `/app` | Staff portal |
| `/api` | API used by the portal and the kiosks |

## 15. Records, grace period and emergencies
* **Records** (sign-ins, flags, commands, audit entries) are erased after 90 days, or 180 days if the school chooses. Set this in School Settings.
* **Unpaid schools:** kiosks become unavailable 7 days after a payment fails or a recorded payment runs out. After a cancellation they stop when the paid time is over, without extra days. When you update from a version without this rule, every unpaid school gets its 7 days from the moment of the update. Lockdown and fire emergencies keep working in every state, so a school never loses its emergency sign-in because of billing. A new school also gets 7 days to subscribe.
* **Emergencies:** lockdown and fire put every kiosk in the school into sign-in-only mode. Start and end them on the Emergency Locator page.
* **Deleting** a classroom, a school or an organization is permanent. You must type the name exactly and re-enter your password. The deletion is recorded in the audit log.
