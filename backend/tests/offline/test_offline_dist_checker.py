"""The offline dist checker must catch the violations it claims to catch (it gates CI)."""

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "check_offline_dist.py"
_spec = importlib.util.spec_from_file_location("check_offline_dist", SCRIPT)
assert _spec and _spec.loader
checker = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = checker  # required by @dataclass during exec
_spec.loader.exec_module(checker)


def _dist(tmp_path: Path, html: str, css: str = "", js: str = "") -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text(js)
    (tmp_path / "assets" / "app.css").write_text(css)
    (tmp_path / "assets" / "font.woff2").write_bytes(b"\0")
    (tmp_path / "index.html").write_text(html)
    return tmp_path


OK_HTML = (
    '<script type="module" src="./assets/app.js"></script><link rel="stylesheet" href="./assets/app.css">'
)


def test_clean_dist_passes(tmp_path: Path) -> None:
    d = _dist(
        tmp_path,
        OK_HTML,
        "/*! x | https://tailwindcss.com */ @font-face{src:url(./font.woff2)}",
        'const ns="http://www.w3.org/2000/svg";',
    )
    assert checker.scan(d) == []


@pytest.mark.parametrize(
    ("html", "css", "js", "expected"),
    [
        ('<script src="https://cdn.example.com/x.js"></script>', "", "", "remote reference in HTML"),
        ('<link href="//fonts.googleapis.com/css">', "", "", "remote reference in HTML"),
        (OK_HTML, "@import url('https://fonts.googleapis.com/css2');", "", "remote reference in CSS"),
        (OK_HTML, "a{background:url(//cdn.x/y.png)}", "", "remote reference in CSS"),
        (OK_HTML, "", 'fetch("https://telemetry.example.com/v1")', "absolute URL not on allowlist"),
        ('<script src="./assets/missing.js"></script>', "", "", "missing local asset"),
        (OK_HTML, "@font-face{src:url(./nope.woff2)}", "", "missing local asset"),
    ],
)
def test_violations_are_detected(tmp_path: Path, html: str, css: str, js: str, expected: str) -> None:
    problems = [f.problem for f in checker.scan(_dist(tmp_path, html, css, js))]
    assert any(expected in p for p in problems), problems


def test_source_maps_rejected(tmp_path: Path) -> None:
    d = _dist(tmp_path, OK_HTML)
    (d / "assets" / "app.js.map").write_text("{}")
    assert any("source map" in f.problem for f in checker.scan(d))


def test_missing_build_reported(tmp_path: Path) -> None:
    assert "index.html missing" in checker.scan(tmp_path)[0].problem
