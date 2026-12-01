"""Offline guarantee for the built frontend (NFR offline, TESTING_STRATEGY test J / ROADMAP Phase 1).

Fails (exit 1) if the dist directory:
  * loads anything from a remote origin (HTML src/href, CSS url()/@import, protocol-relative URLs),
  * contains an absolute http(s) URL in JS that is not on the explicit allowlist of inert strings,
  * references a local asset that does not exist in dist,
  * ships source maps (they embed absolute local paths).

Usage:  python3 scripts/check_offline_dist.py apps/web/dist
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

# Absolute URLs that may appear as *inert strings* in third-party bundles. They are never fetched.
# Every entry needs a reason; extend only after reviewing the code that contains the string.
ALLOWED_INERT_URLS: dict[str, str] = {
    "http://www.w3.org/2000/svg": "XML namespace identifier (React DOM / lucide)",
    "http://www.w3.org/1999/xlink": "XML namespace identifier (React DOM)",
    "http://www.w3.org/XML/1998/namespace": "XML namespace identifier (React DOM)",
    "http://www.w3.org/1998/Math/MathML": "XML namespace identifier (React DOM)",
    "http://www.w3.org/1999/xhtml": "XML namespace identifier (React DOM)",
    "https://react.dev/errors/": "React production error message text, not requested",
    "https://react.i18next.com/latest/usetranslation-hook": "react-i18next console warning text",
    "https://www.ag-grid.com": "AG Grid console warning/licence text (ag-grid-community), never requested",
}

# Inert strings whose exact text depends on the minifier (variable names inside template literals).
ALLOWED_INERT_PATTERNS: dict[str, str] = {
    # AG Grid theming: Google-Fonts URL template, used only when a theme sets `googleFont` and the
    # grid option `loadThemeGoogleFonts` is on. Neither is used (GridAdapter: fontFamily "inherit"),
    # and the CSP (font-src/style-src 'self') would block it anyway. Phase 4 spike, ADR-014.
    r"https://\$\{[A-Za-z_$][\w$]*\}/css2\?family=\$\{encodeURIComponent": "AG Grid Google-Fonts template",
}

URL_RE = re.compile(r"""https?://[^\s"'`()<>\\,;]+""")
HTML_REF_RE = re.compile(r"""\b(?:src|href|action|poster|data)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
CSS_URL_RE = re.compile(r"""url\(\s*["']?([^"')]+)["']?\s*\)""", re.IGNORECASE)
CSS_IMPORT_RE = re.compile(r"""@import\s+(?:url\()?\s*["']([^"']+)["']""", re.IGNORECASE)
CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
TEXT_SUFFIXES = {
    ".html",
    ".js",
    ".mjs",
    ".css",
    ".json",
    ".svg",
    ".txt",
    ".webmanifest",
}


@dataclass(frozen=True)
class Finding:
    file: str
    problem: str


def _is_remote(ref: str) -> bool:
    r = ref.strip().lower()
    return r.startswith(("http://", "https://", "//", "ftp://", "ws://", "wss://"))


def _check_local(ref: str, base: Path, root: Path) -> bool:
    clean = ref.split("#", 1)[0].split("?", 1)[0]
    if not clean or clean.startswith(("data:", "blob:", "mailto:", "javascript:", "#")):
        return True
    target = (root / clean.lstrip("/")) if clean.startswith("/") else (base / clean)
    return target.resolve().is_file()


def scan(dist: Path) -> list[Finding]:
    findings: list[Finding] = []
    if not (dist / "index.html").is_file():
        return [Finding(str(dist), "index.html missing — run the build first")]
    for path in sorted(p for p in dist.rglob("*") if p.is_file()):
        rel = str(path.relative_to(dist))
        if path.suffix == ".map":
            findings.append(Finding(rel, "source map shipped in dist"))
            continue
        if path.suffix not in TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix == ".html":
            for ref in HTML_REF_RE.findall(text):
                if _is_remote(ref):
                    findings.append(Finding(rel, f"remote reference in HTML: {ref}"))
                elif not _check_local(ref, path.parent, dist):
                    findings.append(Finding(rel, f"missing local asset: {ref}"))
        if path.suffix == ".css":
            css = CSS_COMMENT_RE.sub("", text)
            for ref in CSS_URL_RE.findall(css) + CSS_IMPORT_RE.findall(css):
                if _is_remote(ref):
                    findings.append(Finding(rel, f"remote reference in CSS: {ref}"))
                elif not _check_local(ref, path.parent, dist):
                    findings.append(Finding(rel, f"missing local asset: {ref}"))
            text = css
        for url in sorted(set(URL_RE.findall(text))):
            if url not in ALLOWED_INERT_URLS and not any(
                re.fullmatch(pattern, url) for pattern in ALLOWED_INERT_PATTERNS
            ):
                findings.append(Finding(rel, f"absolute URL not on allowlist: {url}"))
    return findings


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    dist = Path(argv[1]).resolve()
    findings = scan(dist)
    if findings:
        print(f"OFFLINE CHECK FAILED — {len(findings)} problem(s) in {dist}:")
        for f in findings:
            print(f"  {f.file}: {f.problem}")
        return 1
    files = sum(1 for p in dist.rglob("*") if p.is_file())
    print(f"OFFLINE CHECK PASSED — {files} files in {dist}, no remote references.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
