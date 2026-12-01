"""The license gate (scripts/check_licenses.py) must reject what ADR-028 forbids."""

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "check_licenses.py"
_spec = importlib.util.spec_from_file_location("check_licenses", SCRIPT)
assert _spec and _spec.loader
lic = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = lic
_spec.loader.exec_module(lic)


@pytest.mark.parametrize(
    "license_text",
    [
        "GPL-3.0",
        "AGPL-3.0-only",
        "LGPL-2.1",
        "SSPL-1.0",
        "BUSL-1.1",
        "UNLICENSED",
        "UNKNOWN",
        "Commercial",
        "MIT AND GPL-2.0",
    ],
)
def test_forbidden_licenses_denied(license_text: str) -> None:
    assert lic.verdict(license_text) == "DENY"


@pytest.mark.parametrize(
    "license_text",
    [
        "MIT",
        "BSD-3-Clause",
        "Apache-2.0",
        "ISC",
        "MPL-2.0 AND (Apache-2.0 OR MIT)",
        "OFL-1.1",
        "PSF-2.0",
        "MIT OR GPL-3.0",
    ],
)
def test_permissive_licenses_allowed(license_text: str) -> None:
    assert lic.verdict(license_text) == "ok"


def test_unrecognised_license_needs_review() -> None:
    assert lic.verdict("Some Custom License") == "REVIEW"
