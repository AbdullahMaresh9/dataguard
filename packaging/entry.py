"""Entry point frozen into ``DataGuardExcel.exe`` (PyInstaller, ADR-035). Same code path as
``python -m app`` — see ``app.launcher``."""

import sys

from app.launcher import main

if __name__ == "__main__":
    sys.exit(main())
