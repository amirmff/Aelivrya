"""Update checking and self-replacement against the project's GitHub releases.

Flow: ``check()`` asks the GitHub API for the latest release, compares it with the
running version, and returns the release notes plus the asset URL. ``install()``
downloads the asset, verifies its digest when GitHub provides one, then hands the
swap to a detached PowerShell helper that waits for this process to exit before
replacing the executable and restarting it.

The URL can be overridden with ``AELIVRYA_UPDATE_API`` so the flow can be tested
against a local fixture.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Callable, Optional

REPO = "amirmff/Aelivrya"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_NAME = "Aelivrya.exe"
USER_AGENT = "Aelivrya-Updater"


def parse_version(value: str) -> tuple[int, ...]:
    """'v0.7.0' -> (0, 7, 0). Non-numeric parts are ignored."""
    parts = re.findall(r"\d+", value or "")
    return tuple(int(p) for p in parts[:3]) if parts else (0,)


def is_newer(remote: str, current: str) -> bool:
    return parse_version(remote) > parse_version(current)


def _api_url() -> str:
    return os.environ.get("AELIVRYA_UPDATE_API", API_URL)


def check(current: str, timeout: float = 6.0) -> Optional[dict]:
    """Return release info when a newer version exists, else None."""
    try:
        request = urllib.request.Request(
            _api_url(),
            headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.load(response)
    except Exception:
        return None

    tag = str(data.get("tag_name") or "")
    if not tag or not is_newer(tag, current):
        return None

    asset = next(
        (a for a in data.get("assets") or [] if a.get("name") == ASSET_NAME), None
    )
    return {
        "version": tag.lstrip("vV"),
        "tag": tag,
        "notes": (data.get("body") or "").strip(),
        "url": (asset or {}).get("browser_download_url") or "",
        "size": int((asset or {}).get("size") or 0),
        "digest": (asset or {}).get("digest") or "",
        "page": data.get("html_url") or f"https://github.com/{REPO}/releases",
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, progress: Optional[Callable[[int, int], None]] = None) -> Path:
    """Download the release asset to a temp file and return its path."""
    target = Path(tempfile.gettempdir()) / "Aelivrya-update.exe"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response, open(target, "wb") as handle:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = response.read(1 << 16)
            if not chunk:
                break
            handle.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return target


def verify(path: Path, digest: str) -> bool:
    """Check 'sha256:...' when the release provides one; otherwise accept."""
    if not digest.startswith("sha256:"):
        return True
    return _sha256(path).lower() == digest.split(":", 1)[1].strip().lower()


def install(asset_path: Path, restart: bool = True) -> None:
    """Replace this executable once the process exits, then relaunch it."""
    exe = Path(sys.executable).resolve()
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Updates can only be installed from the packaged executable")

    helper = Path(tempfile.gettempdir()) / "aelivrya-update.ps1"
    helper.write_text(
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        f"$pidToWait = {os.getpid()}\n"
        "while (Get-Process -Id $pidToWait -ErrorAction SilentlyContinue) {\n"
        "    Start-Sleep -Milliseconds 400\n"
        "}\n"
        f'Move-Item -LiteralPath "{asset_path}" -Destination "{exe}" -Force\n'
        + (f'Start-Process -FilePath "{exe}"\n' if restart else "")
        + "Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force\n",
        encoding="utf-8",
    )

    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(helper),
        ],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )
