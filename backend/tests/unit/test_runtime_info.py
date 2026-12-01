from app.core.runtime_info import probe_sqlite


def test_sqlite_probe_reports_capabilities() -> None:
    caps = probe_sqlite()
    assert caps.version.count(".") == 2
    # JSON functions are built into SQLite >= 3.38 and required by DATABASE.md.
    assert caps.json is True
