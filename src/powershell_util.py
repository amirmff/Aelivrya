import subprocess
from typing import Tuple

_UTF8_PREAMBLE = (
    "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
    "$OutputEncoding = [System.Text.Encoding]::UTF8; "
)


def run_powershell(script: str, timeout: int = 60) -> Tuple[int, str, str]:
    full_script = _UTF8_PREAMBLE + script
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", full_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def run_powershell_stdout(script: str, timeout: int = 30) -> str:
    _, stdout, stderr = run_powershell(script, timeout=timeout)
    if stderr.strip():
        import logging

        logging.getLogger("aelivrya").debug("PowerShell stderr: %s", stderr.strip())
    return stdout
