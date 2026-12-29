"""Cross-platform file helpers (POSIX permissions do not restrict access on Windows)."""
from __future__ import annotations

import logging
import os
import re
import subprocess
from pathlib import Path

log = logging.getLogger("detechtive.fs")

# Well-known SIDs, so the command works on every Windows language edition.
_SYSTEM_SID = "*S-1-5-18"
_ADMINS_SID = "*S-1-5-32-544"
_EVERYONE_ELSE = ("*S-1-1-0", "*S-1-5-11", "*S-1-5-32-545")  # Everyone, Authenticated Users, Users


def _current_sid() -> str | None:
    """The account by its SID. The server runs as SYSTEM, whose USERNAME is "PCNAME$": Windows cannot look that up."""
    out = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, check=False).stdout
    found = re.search(r'"(S-1-[0-9-]+)"', out)
    return f"*{found.group(1)}" if found else None


def restrict_to_owner(path: Path) -> None:
    """Keep other users of the computer out of a secret file or folder.

    On Windows only the broad groups lose their access. Whoever installed the program keeps theirs: the server creates the
    first password file as SYSTEM, and that person must still be able to open it.
    """
    if os.name != "nt":
        os.chmod(path, 0o700 if path.is_dir() else 0o600)  # without "x" nobody can open a folder, not even its owner
        return
    rights = "(OI)(CI)F" if path.is_dir() else "F"
    accounts = [a for a in (_SYSTEM_SID, _ADMINS_SID, _current_sid()) if a]
    for args in (["/grant", *(f"{a}:{rights}" for a in accounts)], ["/inheritance:d"], ["/remove:g", *_EVERYONE_ELSE]):
        result = subprocess.run(["icacls", str(path), *args], capture_output=True, text=True, check=False)
        if result.returncode != 0:
            log.warning("Could not restrict permissions on %s: %s", path, (result.stderr or result.stdout).strip())
            return
