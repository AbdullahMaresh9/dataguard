# PyInstaller spec — DataGuard Excel ready-to-run folder (Phase 9, ADR-035, ADR-029).
#
#   pyinstaller --noconfirm --clean --distpath <out> --workpath <work> packaging/DataGuardExcel.spec
#
# Output (onedir, no unpacking to %TEMP%, no UPX — friendlier to antivirus, RM-06):
#   DataGuardExcel/
#     DataGuardExcel.exe        console launcher (the window shows the status; closing it stops)
#     _internal/                Python runtime + backend + web/ (the built frontend)
#
# Inputs: DG_WEB_DIST (default apps/web/dist, must contain index.html), the backend sources and
# the Alembic migrations (shipped as .py sources: Alembic lists versions/*.py at run time).
# Data never lives in the program folder: %LOCALAPPDATA%\DataGuardExcel\data (app.core.config).
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 (defined by PyInstaller)
BACKEND = ROOT / "backend"
WEB = Path(os.environ.get("DG_WEB_DIST") or ROOT / "apps" / "web" / "dist").resolve()
ICON = ROOT / "packaging" / "assets" / "DataGuardExcel.ico"
MIGRATIONS = BACKEND / "app" / "infrastructure" / "database" / "migrations"

if not (WEB / "index.html").is_file():
    raise SystemExit(f"frontend build not found: {WEB} (run `npm run build` first)")

sys.path.insert(0, str(BACKEND))
from app.core.config import APP_VERSION  # noqa: E402

# ---------------------------------------------------------------- data files
datas = [(str(WEB), "web")]
for kind in ("catalog", "workspace"):
    for source in sorted((MIGRATIONS / kind).rglob("*")):
        if source.is_file() and source.suffix in {".py", ".mako"} and "__pycache__" not in source.parts:
            datas.append((str(source), str(source.parent.relative_to(BACKEND))))


# ---------------------------------------------------------------- modules
def _keep(name: str) -> bool:
    return not any(part in name for part in (".tests", ".testing", "migrations.catalog", "migrations.workspace"))


hiddenimports = sorted(
    set(
        collect_submodules("app", filter=_keep)
        + collect_submodules("uvicorn", filter=_keep)
        + collect_submodules("alembic", filter=_keep)
        + ["sqlalchemy.dialects.sqlite", "sqlalchemy.dialects.sqlite.pysqlite"]
    )
)
excludes = [
    "tkinter",
    "_tkinter",
    "pytest",
    "_pytest",
    "hypothesis",
    "xlsxwriter",
    "IPython",
    "matplotlib",
    "PIL",
    "pip",
    "setuptools",
    "pkg_resources",
    "pydoc_data",
    "lib2to3",
]

# ---------------------------------------------------------------- Windows version resource
def _version_resource() -> str | None:
    """Writes the VERSIONINFO resource (Windows only; ``pefile`` exists only there)."""
    if sys.platform != "win32":
        return None
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    v = tuple(int(x) for x in (APP_VERSION.split(".") + ["0", "0", "0"])[:4])
    strings = {
        "CompanyName": "DataGuard",
        "FileDescription": "DataGuard Excel (local, offline)",
        "FileVersion": APP_VERSION,
        "InternalName": "DataGuardExcel",
        "OriginalFilename": "DataGuardExcel.exe",
        "ProductName": "DataGuard Excel",
        "ProductVersion": APP_VERSION,
        "LegalCopyright": "Internal, non-commercial distribution",
    }
    info = VSVersionInfo(
        ffi=FixedFileInfo(filevers=v, prodvers=v),
        kids=[
            StringFileInfo([StringTable("040904B0", [StringStruct(k, x) for k, x in strings.items()])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )
    target = Path(workpath) / "version_info.txt"  # noqa: F821 (defined by PyInstaller)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(str(info), encoding="utf-8")
    return str(target)


version_file = _version_resource()

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(BACKEND)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DataGuardExcel",
    console=True,
    icon=str(ICON),
    version=version_file,
    upx=False,
    strip=False,
    debug=False,
    contents_directory="_internal",
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    name="DataGuardExcel",
    upx=False,
    strip=False,
)
