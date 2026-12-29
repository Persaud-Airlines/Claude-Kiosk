#!/usr/bin/env python3
"""Put a backup back. On Windows use deploy\\windows\\restore.ps1, which also stops and starts the server.

  python scripts/restore.py                                        # lists the backups
  python scripts/restore.py detechtive-20270115-021500.db.gz       # a name from that list, or a path (E:\\EduSafe\\...)

The backup is checked before anything is replaced, and the current data is saved first. The server must be stopped.
A backup from an older version is fine: the server upgrades it when it starts.
"""
from __future__ import annotations

import argparse
import gzip
import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from backup import BACKEND, backup_sqlite  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.fsutil import restrict_to_owner  # noqa: E402


def describe(path: Path) -> str:
    """What is in this database, in words. Raises ValueError if it is damaged or not from EduSafe."""
    con = sqlite3.connect(path)
    try:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("the file is damaged")
        schools, kiosks = (con.execute(q).fetchone()[0] for q in (
            "SELECT count(*) FROM schools", "SELECT count(*) FROM kiosk_devices WHERE pairing_status = 'paired'"))
        last = con.execute("SELECT max(recorded_at_utc) FROM hall_pass_events").fetchone()[0]
        return f"{schools} school(s), {kiosks} paired kiosk(s), last sign-in {f'{last[:16]} UTC' if last else 'none'}"
    except sqlite3.DatabaseError as exc:
        raise ValueError(f"it is not an EduSafe database ({exc})") from exc
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?")
    args = ap.parse_args()
    s = get_settings()
    folder = Path(os.environ.get("BACKUP_DIR") or BACKEND / "backups")
    if not s.use_sqlite:
        print("This server uses PostgreSQL. Stop the server, then run:\n"
              "  pg_restore --clean --if-exists --no-owner --dbname=detechtive FILE.dump", file=sys.stderr)
        return 1
    if not args.file:
        found = sorted(folder.glob("detechtive-*.db.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
        print(f"Backups in {folder}, newest first:" if found else f"There are no backups in {folder}.")
        for p in found:
            print(f"  {p.name}  ({p.stat().st_size / 1024:.0f} KB)")
        return 0

    source = Path(args.file) if Path(args.file).is_file() else folder / args.file
    if not source.is_file():
        print(f"{args.file} was not found. Nothing was changed.", file=sys.stderr)
        return 1
    db = s.sqlite_file
    db.parent.mkdir(parents=True, exist_ok=True)
    fresh = db.with_name(db.name + ".restoring")
    try:
        with gzip.open(source, "rb") as fin, open(fresh, "wb") as fout:
            shutil.copyfileobj(fin, fout)
        content = describe(fresh)
    except (OSError, EOFError, ValueError) as exc:
        fresh.unlink(missing_ok=True)
        print(f"{source.name} cannot be used: {exc}. Nothing was changed.", file=sys.stderr)
        return 1

    if db.exists():
        folder.mkdir(parents=True, exist_ok=True)
        keep = folder / f"detechtive-before-restore-{datetime.now():%Y%m%d-%H%M%S}.db.gz"
        try:
            backup_sqlite(db, keep)
        except sqlite3.DatabaseError:  # the damaged database may be the very reason for restoring: keep the raw file
            keep = keep.with_name(keep.name.replace(".db.gz", ".damaged"))
            shutil.copy2(db, keep)
        restrict_to_owner(keep)
        print(f"The current data was saved to {keep}")
    try:
        for extra in ("-wal", "-shm"):  # belong to the old database; SQLite would mix them into the new one
            db.with_name(db.name + extra).unlink(missing_ok=True)
        os.replace(fresh, db)
    except PermissionError:
        fresh.unlink(missing_ok=True)
        print("The database is in use. Stop the server first. Nothing was changed.", file=sys.stderr)
        return 1
    print(f"Restored {source.name}: {content}")
    print("Sign in with the passwords from the time of that backup. A newer INITIAL_ADMIN_PASSWORD.txt does not apply any more.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
