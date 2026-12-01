"""ADR-014 / ADR-032: forbidden frontend packages must not enter the npm dependency graph."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LOCK = ROOT / "package-lock.json"

FORBIDDEN = {
    "ag-grid-enterprise": "AG Grid Enterprise requires a commercial license (ADR-014)",
    "@ag-grid-enterprise/core": "AG Grid Enterprise requires a commercial license (ADR-014)",
    "handsontable": "commercial license (ADR-014)",
    "@sentry/browser": "telemetry is forbidden (NFR-01)",
    "@sentry/react": "telemetry is forbidden (NFR-01)",
    "posthog-js": "telemetry is forbidden (NFR-01)",
}


@pytest.mark.skipif(not LOCK.is_file(), reason="package-lock.json not generated yet")
def test_lockfile_has_no_forbidden_packages() -> None:
    packages = json.loads(LOCK.read_text(encoding="utf-8")).get("packages", {})
    names = {path.rsplit("node_modules/", 1)[-1] for path in packages if "node_modules/" in path}
    hits = {n: why for n, why in FORBIDDEN.items() if n in names}
    assert not hits, hits
