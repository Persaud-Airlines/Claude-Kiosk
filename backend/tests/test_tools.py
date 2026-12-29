"""Command-line tools the operator runs on the server, and database upgrades."""
from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from app.core.config import BACKEND_DIR, Settings

from .conftest import accept_link, login

PY = sys.executable


def tool(name, *args, **env):
    return subprocess.run([PY, str(BACKEND_DIR / "scripts" / name), *args], capture_output=True, text=True, cwd=BACKEND_DIR,
                          env={**os.environ, **env}, timeout=60)


def test_operator_can_get_back_in_from_the_server(client, super_headers):
    r = tool("operator_access.py")
    assert r.returncode == 0 and "root@test.local" in r.stdout
    assert tool("operator_access.py", "nobody@test.local").returncode == 1
    r = tool("operator_access.py", "second@test.local", "--create", "Second Operator")
    assert r.returncode == 0, r.stderr
    url = re.search(r"http://portal\.test/app/set-password#token=\S+", r.stdout).group(0)
    accept_link(client, {"url": url}, "Second-Operator-1!")
    h = login(client, "second@test.local", "Second-Operator-1!")
    assert client.get("/api/v1/admin/overview", headers=h).status_code == 200
    r = tool("operator_access.py", "second@test.local", "--reset-two-factor")
    assert r.returncode == 0 and "set-password#token=" in r.stdout


def test_operator_tool_never_touches_school_accounts(client, school):
    r = tool("operator_access.py", f"principal{school['n']}@school.test")
    assert r.returncode == 1 and "not an operator" in r.stderr


def test_stripe_setup_keeps_other_settings(tmp_path):
    sys.path.insert(0, str(BACKEND_DIR / "scripts"))
    import stripe_setup

    env = tmp_path / ".env"
    env.write_text("# comment stays\nJWT_SECRET=keep=me\nSCHOOL_MONTHLY_PRICE_CENTS=1999\nSTRIPE_SECRET_KEY=\nSMTP=1\n", encoding="utf-8")
    stripe_setup.set_env({"STRIPE_SECRET_KEY": "sk_test_x", "BILLING_CURRENCY": "cad"}, env)
    assert env.read_text(encoding="utf-8") == "# comment stays\nJWT_SECRET=keep=me\nSTRIPE_SECRET_KEY=sk_test_x\nSMTP=1\nBILLING_CURRENCY=cad\n"
    r = tool("stripe_setup.py", "--yes", PUBLIC_BASE_URL="http://localhost:8000")
    assert r.returncode == 1 and "https" in r.stderr  # Stripe could never reach this server


def test_stripe_setup_asks_for_every_notification_the_server_handles():
    sys.path.insert(0, str(BACKEND_DIR / "scripts"))
    import stripe_setup

    code = (BACKEND_DIR / "app" / "routers" / "billing.py").read_text(encoding="utf-8")
    handled = set(re.findall(r'"((?:checkout\.session|customer\.subscription|invoice|charge)\.[a-z_]+)"', code))
    assert handled - {"invoice.payment_succeeded"} <= set(stripe_setup.EVENTS)  # same moment as invoice.paid


def _sqlite_env(path: Path) -> dict:
    return {"USE_SQLITE": "true", "SQLITE_PATH": str(path), "ALEMBIC_SKIP_LOGGING": "1"}


def test_second_backup_place(tmp_path):
    db = tmp_path / "live.db"
    sqlite3.connect(db).execute("CREATE TABLE t (v TEXT)")
    env = {**_sqlite_env(db), "BACKUP_DIR": str(tmp_path / "first"), "BACKUP_COPY_DIR": str(tmp_path / "usb" / "EduSafe")}
    r = tool("backup.py", **env)
    assert r.returncode == 0, r.stderr
    first, second = list((tmp_path / "first").glob("*.db.gz")), list((tmp_path / "usb" / "EduSafe").glob("*.db.gz"))
    assert len(first) == len(second) == 1 and first[0].read_bytes() == second[0].read_bytes()
    (tmp_path / "file").write_text("x")  # the drive is gone: the first backup must still be made
    r = tool("backup.py", **{**env, "BACKUP_COPY_DIR": str(tmp_path / "file" / "nope")})
    assert r.returncode == 2 and "WARNING" in r.stderr and "backup written" in r.stdout


@pytest.mark.parametrize("start", ["0001_initial", "0002_platform_policies"])
def test_upgrading_an_older_database(tmp_path, start):
    db = tmp_path / "old.db"
    env = {**os.environ, **_sqlite_env(db)}
    alembic = lambda *a: subprocess.run([PY, "-m", "alembic", *a], cwd=BACKEND_DIR, env=env, check=True, capture_output=True)  # noqa: E731
    alembic("upgrade", start)
    con = sqlite3.connect(db)
    now, a, b = "2026-01-05 12:00:00.000000", uuid.uuid4().hex, uuid.uuid4().hex
    cols = "id, name, timezone, subscription_status, kiosk_destinations_json, flag_threshold_count, flag_threshold_weekly_count, flag_duration_minutes, lockdown_active, created_at"
    for sid, status in ((a, "none"), (b, "active")):
        con.execute(f"INSERT INTO schools ({cols}) VALUES (?, 'Same Name', 'America/Toronto', ?, '[\"Office\"]', 3, 8, 15, 0, ?)", (sid, status, now))
    con.commit()
    con.close()
    alembic("upgrade", "head")
    con = sqlite3.connect(db)
    rows = dict(con.execute("SELECT s.id, o.name FROM schools s JOIN organizations_boards o ON o.id = s.board_id").fetchall())
    assert sorted(rows.values()) == ["Same Name", "Same Name (2)"], "every school has its own organization"
    lapsed = dict(con.execute("SELECT id, subscription_lapsed_at FROM schools").fetchall())
    assert lapsed[a] and not lapsed[a].startswith("2026-01"), "an unpaid school gets its 7 days from the update, not from January"
    assert lapsed[b] is None


def test_the_database_matches_the_models(tmp_path):
    r = subprocess.run([PY, "-m", "alembic", "upgrade", "head"], cwd=BACKEND_DIR, capture_output=True, text=True,
                       env={**os.environ, **_sqlite_env(tmp_path / "x.db")})
    assert r.returncode == 0, r.stderr
    r = subprocess.run([PY, "-m", "alembic", "check"], cwd=BACKEND_DIR, capture_output=True, text=True,
                       env={**os.environ, **_sqlite_env(tmp_path / "x.db")})
    assert r.returncode == 0, r.stdout + r.stderr


def test_settings_from_an_older_installation_are_accepted(tmp_path, monkeypatch):
    """The .env written by earlier installers kept records for 400 days."""
    monkeypatch.setenv("DATA_RETENTION_DAYS", "400")
    assert Settings(_env_file=None).retention_days == 180
    monkeypatch.setenv("FRONTEND_BASE_URL", "https://edu.detechtive.ca/")
    assert Settings(_env_file=None).portal_url("/pair?code=1") == "https://edu.detechtive.ca/app/pair?code=1"


def test_every_import_is_in_the_requirements():
    """A package that only the tests install lets the tests pass and the real server crash on start."""
    names = {"PIL": "pillow", "cv2": "opencv-python-headless", "jwt": "pyjwt", "argon2": "argon2-cffi", "pydantic_settings": "pydantic-settings"}
    optional = {"paddleocr", "easyocr"}
    declared = {re.split(r"[\[=<>~ ]", ln)[0].lower() for ln in (BACKEND_DIR / "requirements.txt").read_text(encoding="utf-8").splitlines()
                if ln and not ln.startswith("#")}
    missing = set()
    for f in [*(BACKEND_DIR / "app").rglob("*.py"), *(BACKEND_DIR / "scripts").glob("*.py"), BACKEND_DIR / "alembic" / "env.py"]:
        for m in re.finditer(r"^\s*(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)", f.read_text(encoding="utf-8"), re.M):
            top = m.group(1)
            local = top in {"app"} or (f.parent / f"{top}.py").exists()
            if top not in sys.stdlib_module_names and not local and top not in optional and names.get(top, top).lower() not in declared:
                missing.add(f"{top} ({f.name})")
    assert not missing


def test_stripe_setup_creates_the_webhook_once(monkeypatch):
    sys.path.insert(0, str(BACKEND_DIR / "scripts"))
    import stripe_setup

    url = "https://edu.example.com/api/v1/billing/webhook"

    class Hook(dict):
        __getattr__ = dict.__getitem__
        to_dict = dict.copy

    class Endpoints:
        def __init__(self, existing, secret="whsec_new"):
            self.items, self.secret, self.calls = existing, secret, []

        def list(self, params):
            return Hook(data=self.items)

        def update(self, wid, params):
            self.calls.append(("update", wid, params["enabled_events"] == stripe_setup.EVENTS))

        def delete(self, wid):
            self.calls.append(("delete", wid))

        def create(self, params):
            self.calls.append(("create", params["url"]))
            return Hook(id="we_new", **({"secret": self.secret} if self.secret else {}))

    def run(endpoints, have_secret):
        client = type("C", (), {"v1": type("V", (), {"webhook_endpoints": endpoints})})
        return stripe_setup.webhook(client, url, have_secret), endpoints.calls

    mine, other = Hook(id="we_1", url=url), Hook(id="we_2", url="https://someone-else.example.com/hook")
    assert run(Endpoints([other]), False) == ("whsec_new", [("create", url)])
    assert run(Endpoints([other, mine]), True) == (None, [("update", "we_1", True)])
    # The secret of an existing webhook cannot be read again: it is replaced. Webhooks of other programs are not touched.
    assert run(Endpoints([other, mine]), False) == ("whsec_new", [("delete", "we_1"), ("create", url)])
    assert run(Endpoints([], secret=None), False)[0] == ""


def _live_database(path: Path, school: str) -> dict:
    env = _sqlite_env(path)
    subprocess.run([PY, "-m", "alembic", "upgrade", "head"], cwd=BACKEND_DIR, env={**os.environ, **env}, check=True, capture_output=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("INSERT INTO organizations_boards (id, name, created_at) VALUES (?, 'Board', '2027-01-01 08:00:00.000000')", (uuid.uuid4().hex,))
    _add_school(con, school)
    con.close()
    return env


def _add_school(con, name: str) -> None:
    cols = [c for c in con.execute("PRAGMA table_info(schools)").fetchall() if c[3] and c[4] is None]  # NOT NULL without a default
    known = {"id": uuid.uuid4().hex, "name": name, "timezone": "America/Toronto", "subscription_status": "none",
             "kiosk_destinations_json": "[]", "created_at": "2027-01-01 08:00:00.000000", "allowed_email_domains": "[]"}
    values = {c[1]: known.get(c[1], 0) for c in cols}
    con.execute(f"INSERT INTO schools ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", list(values.values()))
    con.commit()


def _schools(path: Path) -> list[str]:
    con = sqlite3.connect(path)
    try:
        return sorted(r[0] for r in con.execute("SELECT name FROM schools"))
    finally:
        con.close()


def test_restoring_a_backup(tmp_path):
    db, folder = tmp_path / "live.db", tmp_path / "backups"
    env = {**_live_database(db, "Before"), "BACKUP_DIR": str(folder)}
    assert tool("backup.py", **env).returncode == 0
    backup = next(folder.glob("*.db.gz"))
    con = sqlite3.connect(db)
    _add_school(con, "After the backup")
    con.close()
    assert backup.name in tool("restore.py", **env).stdout, "without a file name the backups are listed"

    # A wrong file never replaces the data.
    (folder / "detechtive-broken.db.gz").write_bytes(backup.read_bytes()[:2000])
    (tmp_path / "photo.db.gz").write_bytes(b"not a backup")
    for wrong in ("detechtive-broken.db.gz", str(tmp_path / "photo.db.gz"), "missing.db.gz"):
        r = tool("restore.py", wrong, **env)
        assert r.returncode == 1 and "Nothing was changed" in r.stderr, (wrong, r.stdout, r.stderr)
    assert _schools(db) == ["After the backup", "Before"]

    r = tool("restore.py", backup.name, **env)
    assert r.returncode == 0 and "1 school(s)" in r.stdout, r.stderr
    assert _schools(db) == ["Before"]
    saved = next(folder.glob("detechtive-before-restore-*.db.gz"))
    assert tool("restore.py", saved.name, **env).returncode == 0  # and back again: nothing was lost
    assert _schools(db) == ["After the backup", "Before"]


def test_restoring_over_a_damaged_database(tmp_path):
    db, folder = tmp_path / "live.db", tmp_path / "backups"
    env = {**_live_database(db, "Kept"), "BACKUP_DIR": str(folder)}
    assert tool("backup.py", **env).returncode == 0
    db.write_bytes(b"\x00" * 5000)
    r = tool("restore.py", next(folder.glob("*.db.gz")).name, **env)
    assert r.returncode == 0, r.stderr
    assert _schools(db) == ["Kept"] and list(folder.glob("detechtive-before-restore-*.damaged"))


def test_a_new_pc_without_a_database_has_nothing_to_back_up(tmp_path):
    r = tool("backup.py", **_sqlite_env(tmp_path / "none.db"), BACKUP_DIR=str(tmp_path / "b"))
    assert r.returncode == 0 and "nothing to back up" in r.stdout and not (tmp_path / "none.db").exists()


def test_a_lost_encryption_key_refuses_codes_instead_of_crashing():
    from app.core.security import verify_totp

    assert verify_totp("[unreadable: encryption key mismatch]", "123456") is False


def test_demo_accounts_are_never_created_on_a_live_server(tmp_path):
    """Their passwords are printed in the repository."""
    from cryptography.fernet import Fernet

    env = _sqlite_env(tmp_path / "demo.db")
    live = {"ENVIRONMENT": "production", "SECURE_COOKIES": "true", "JWT_SECRET": "x" * 64, "FIELD_ENCRYPTION_KEY": Fernet.generate_key().decode()}
    r = tool("seed_demo.py", **env, **live)
    assert r.returncode != 0 and "live server" in r.stderr and not (tmp_path / "demo.db").exists(), r.stderr
    assert tool("seed_demo.py", **env).returncode == 0


def test_stripe_setup_makes_two_prices_of_one_product():
    sys.path.insert(0, str(BACKEND_DIR / "scripts"))
    import stripe_setup

    class Obj(dict):
        __getattr__ = dict.__getitem__
        to_dict = dict.copy

    class Collection:
        def __init__(self):
            self.items = []

        def list(self, params):
            keys = params.get("lookup_keys")
            return Obj(data=[i for i in self.items if not keys or i.get("lookup_key") in keys])

        def create(self, params):
            self.items.append(Obj(id=f"id_{len(self.items) + 1}", **params))
            return self.items[-1]

        def update(self, oid, params):
            next(i for i in self.items if i.id == oid).update(params)
            return Obj(id=oid)

    v1 = type("V", (), {"prices": Collection(), "products": Collection(), "billing_portal": type("B", (), {"configurations": Collection()})})
    client, cents = type("C", (), {"v1": v1}), {"month": 4999, "year": 49900}
    product, prices = stripe_setup.find_or_create_prices(client, "cad", cents)
    made = [(p.unit_amount, p.recurring["interval"], p.product) for p in v1.prices.items]
    assert made == [(4999, "month", product), (49900, "year", product)]
    assert stripe_setup.find_or_create_prices(client, "cad", cents) == (product, prices)  # nothing is made twice
    stripe_setup.find_or_create_prices(client, "cad", {**cents, "month": 5999})  # a price change: same product, one new price
    assert len(v1.prices.items) == 3 and {p.product for p in v1.prices.items} == {product}

    mine = v1.billing_portal.configurations
    mine.items.append(Obj(id="made_in_the_dashboard", metadata={}))
    page = stripe_setup.customer_page(client, product, list(prices.values()))
    assert stripe_setup.customer_page(client, product, list(prices.values())) == page and len(mine.items) == 2
    assert mine.items[0] == {"id": "made_in_the_dashboard", "metadata": {}}
    assert mine.items[1].features["subscription_update"]["products"] == [
        {"product": product, "prices": list(prices.values()), "adjustable_quantity": {"enabled": False}}]


def test_stripe_setup_check_finds_what_is_missing(monkeypatch, capsys):
    sys.path.insert(0, str(BACKEND_DIR / "scripts"))
    import stripe_setup

    class Obj(dict):
        __getattr__ = dict.__getitem__
        to_dict = dict.copy

    url = "https://edu.example.com/api/v1/billing/webhook"
    good = {"month": Obj(active=True, unit_amount=4999, currency="cad", recurring={"interval": "month"}),
            "year": Obj(active=True, unit_amount=49900, currency="cad", recurring={"interval": "year"})}
    hook = Obj(url=url, status="enabled", enabled_events=[*stripe_setup.EVENTS, "extra.event"])

    def run(prices=good, hooks=(hook,), answer=400):
        v1 = type("V", (), {"prices": type("P", (), {"retrieve": staticmethod(lambda pid: prices[pid])}),
                            "webhook_endpoints": type("W", (), {"list": staticmethod(lambda params: Obj(data=list(hooks)))})})
        monkeypatch.setattr(stripe_setup.httpx, "post", lambda *_a, **_k: type("R", (), {"status_code": answer}))
        s = Settings(_env_file=None, stripe_price_month="month", stripe_price_year="year", billing_currency="cad")
        code = stripe_setup.check(type("C", (), {"v1": v1}), s, url)
        return code, capsys.readouterr().out

    code, out = run()
    assert code == 0 and "Everything is connected" in out and "PROBLEM" not in out
    assert run(prices={**good, "year": Obj(good["year"], unit_amount=19900)})[0] == 1
    assert run(hooks=())[0] == 1 and run(hooks=(Obj(hook, status="disabled"),))[0] == 1
    assert run(hooks=(Obj(hook, enabled_events=["invoice.paid"]),))[0] == 1, "cancellations would never arrive"
    assert "Restart it" in run(answer=503)[1] and "tunnel" in run(answer=502)[1]
