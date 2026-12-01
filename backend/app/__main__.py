"""``python -m app`` — same entry point as ``DataGuardExcel.exe`` (``app.launcher``). Binds 127.0.0.1 only."""

from app.launcher import main

if __name__ == "__main__":
    raise SystemExit(main())
