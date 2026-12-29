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
    env.write_text("# comment stays\nJWT_SECRET=keep=me\nSTRIPE_SECRET_KEY=\nSMTP=1\n", encoding="utf-8")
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
