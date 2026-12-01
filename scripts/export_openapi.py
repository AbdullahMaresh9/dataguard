"""Export the backend OpenAPI document to shared/contracts/openapi.json (ADR-016/031).

Usage (from repo root):  backend/.venv/bin/python scripts/export_openapi.py [--check]
--check exits with status 1 if the committed file differs from the generated one.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import Settings  # noqa: E402 - needs sys.path set above
from app.main import create_app  # noqa: E402

TARGET = ROOT / "shared" / "contracts" / "openapi.json"


def generate() -> str:
    spec = create_app(Settings(mode="test", web_dist_dir=None)).openapi()
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    text = generate()
    if "--check" in sys.argv:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current != text:
            print(f"OpenAPI drift: {TARGET.relative_to(ROOT)} is out of date. Run scripts/export_openapi.py")
            return 1
        print("OpenAPI contract up to date.")
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(text, encoding="utf-8")
    print(f"wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
