# DataGuard Excel — third-party licenses

This folder bundles:

- **CPython 3.13** runtime — Python Software Foundation License 2.0.
- **PyInstaller bootloader** (the `DataGuardExcel.exe` stub) — GPL-2.0-or-later *with the
  PyInstaller bootloader exception*, which allows distributing the resulting program under any
  license. PyInstaller itself is a build tool and is not included.
- **NumPy** with its bundled **OpenBLAS** (`numpy.libs`) — BSD-3-Clause.
- **SQLite** (in the Python runtime) — public domain.
- **OpenSSL** (in the Python runtime) — Apache-2.0.
- The web interface's JavaScript packages — see the "npm" rows below.

The table below is produced by `scripts/check_licenses.py` from the hash-locked runtime
dependencies (`backend/requirements.lock`, `package-lock.json`).

