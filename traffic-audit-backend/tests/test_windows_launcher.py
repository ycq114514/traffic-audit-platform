import os
import subprocess
from pathlib import Path

import pytest


def test_cmd_launcher_is_ascii_with_windows_newlines():
    launcher = Path(__file__).resolve().parents[1] / "configure-api.cmd"
    content = launcher.read_bytes()
    assert content.isascii()
    assert b"\r\n" in content
    assert b"\n" not in content.replace(b"\r\n", b"")


@pytest.mark.skipif(os.name != "nt", reason="Windows CMD smoke check")
def test_launcher_reaches_python_without_requesting_key():
    root = Path(__file__).resolve().parents[1]
    candidates = [
        root.parent.parent / "work" / "backend-venv" / "Scripts" / "python.exe",
        root / ".venv" / "Scripts" / "python.exe",
    ]
    if not any(candidate.exists() for candidate in candidates):
        pytest.skip("Launcher-specific virtual environment is not available")
    result = subprocess.run(
        ["cmd.exe", "/d", "/c", str(root / "configure-api.cmd"), "--check"],
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "configuration module are ready" in result.stdout
    assert "No API request was sent" in result.stdout
