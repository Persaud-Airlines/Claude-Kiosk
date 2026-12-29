"""Platform-independent checks for the Windows / cross-platform changes."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from app.core.config import BACKEND_DIR, Settings
from app.services.timeutil import posix_tz_for


def test_relative_sqlite_path_resolves_under_backend_dir_not_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # a Windows service may start in any folder
    s = Settings(sqlite_path="data/x.db", use_sqlite=True)
    assert s.sqlite_file == BACKEND_DIR / "data" / "x.db"
    assert s.effective_database_url.startswith("sqlite+aiosqlite:///")
    assert "\\" not in s.effective_database_url  # forward slashes only, valid on Windows


def test_env_file_is_loaded_from_backend_dir():
    assert Settings.model_config["env_file"] == BACKEND_DIR / ".env"


def test_posix_tz_from_bundled_tzdata_package():
    # Windows has no system zone database; this must work from the tzdata package alone.
    assert posix_tz_for("Europe/London") == "GMT0BST,M3.5.0/1,M10.5.0"
    assert posix_tz_for("Asia/Kolkata") == "IST-5:30"


def test_restrict_to_owner(tmp_path, monkeypatch):
    from app.core import fsutil

    warnings, restrict_to_owner = [], fsutil.restrict_to_owner
    monkeypatch.setattr(fsutil.log, "warning", lambda msg, *args: warnings.append(msg % args))
    folder, f = tmp_path / "secrets", tmp_path / "secrets" / "secret.txt"
    folder.mkdir()
    f.write_text("x", encoding="utf-8")
    restrict_to_owner(folder)
    restrict_to_owner(f)
    assert not warnings
    (folder / "new.txt").write_text("the owner can still use the folder", encoding="utf-8")
    assert f.read_text(encoding="utf-8") == "x"
    if os.name == "nt":
        listing = subprocess.run(["icacls", str(folder), "/t"], capture_output=True, text=True, check=True).stdout
        assert not re.search(r"Everyone|Authenticated Users|BUILTIN\\Users", listing), listing
    else:
        assert (folder.stat().st_mode & 0o777, f.stat().st_mode & 0o777) == (0o700, 0o600)


def test_windows_permissions_never_depend_on_account_names(tmp_path, monkeypatch):
    """As SYSTEM, USERNAME is "PCNAME$", which icacls rejects: the password file stayed readable for every user."""
    from app.core import fsutil

    class FakeWindows:  # only this module's view of the system, so that pathlib and pytest are not affected
        name, chmod = "nt", staticmethod(lambda *_a: None)

    calls = []

    def fake(cmd, **_kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout='"nt authority\\system","S-1-5-18"\n', stderr="")

    monkeypatch.setattr(fsutil, "os", FakeWindows)
    monkeypatch.setattr(fsutil.subprocess, "run", fake)
    monkeypatch.setenv("USERNAME", "SCHOOLPC$")
    fsutil.restrict_to_owner(tmp_path)
    icacls = [c for c in calls if c[0] == "icacls"]
    assert not any("SCHOOLPC$" in a for c in icacls for a in c)
    assert "/grant" in icacls[0], "access is granted before anything is taken away"
    assert not any("/inheritance:r" in c for c in icacls), "that would lock out the person who installed the program"
    assert "*S-1-5-32-545" in icacls[-1]


def test_backup_script_sqlite_roundtrip(tmp_path, monkeypatch):
    import gzip
    import sqlite3
    import sys

    sys.path.insert(0, str(Path(BACKEND_DIR / "scripts")))
    import backup  # noqa: E402

    src = tmp_path / "src.db"
    con = sqlite3.connect(src)
    con.execute("CREATE TABLE t (v TEXT)")
    con.execute("INSERT INTO t VALUES ('hello')")
    con.commit()
    con.close()
    target = tmp_path / "out.db.gz"
    backup.backup_sqlite(src, target)
    raw = gzip.open(target, "rb").read()
    out = tmp_path / "restored.db"
    out.write_bytes(raw)
    assert sqlite3.connect(out).execute("SELECT v FROM t").fetchone() == ("hello",)
