"""ADR-001: layer boundaries are enforced by import-linter, and the enforcement itself works."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
LINT = Path(sys.executable).with_name("lint-imports")


def _run(cwd: Path, extra_path: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if extra_path is not None:
        env["PYTHONPATH"] = str(extra_path)
    return subprocess.run(
        [str(LINT), "--config", str(cwd / ".importlinter"), "--no-cache"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_real_codebase_respects_contracts() -> None:
    result = _run(BACKEND)
    assert result.returncode == 0, result.stdout + result.stderr


def test_contracts_detect_a_domain_violation(tmp_path: Path) -> None:
    shutil.copytree(BACKEND / "app", tmp_path / "app", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(BACKEND / ".importlinter", tmp_path / ".importlinter")
    (tmp_path / "app" / "domain" / "_probe_violation.py").write_text("import fastapi  # noqa\n")
    result = _run(tmp_path, extra_path=tmp_path)
    assert result.returncode != 0
    assert "Domain is pure Python" in result.stdout
    assert "BROKEN" in result.stdout
