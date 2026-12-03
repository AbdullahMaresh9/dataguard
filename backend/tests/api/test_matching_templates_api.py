"""Phase 8.1: rule templates kept by header name, header synonyms, stale results after edits."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import xlsxwriter
from fastapi.testclient import TestClient

from tests.fixtures import factory
from tests.support import API, create_ws, edit, import_file, record_uid, revision, wait_job, worksheets

# left (matching_pair): A الرقم الوطني, B الاسم, C تاريخ الميلاد, D الهاتف
RULES = [
    {"sourceCol": 1, "targetCol": 2, "comparator": "identifier", "role": "primary", "weight": 3},
    {"sourceCol": 2, "targetCol": 1, "comparator": "token_sort", "role": "primary", "weight": 2},
    {"sourceCol": 3, "targetCol": 4, "comparator": "date_equal", "weight": 1},
]


def _ok(r: Any, code: int = 200) -> Any:
    assert r.status_code == code, r.text
    return r.json()


def _other_forms(path: Path) -> Path:
    """Two new sheets: different headers (synonyms), different column order, extra columns."""
    wb = xlsxwriter.Workbook(str(path))
    a = wb.add_worksheet("كشف المستفيدين")
    a.write_row(0, 0, ["م", "اسم المستفيد", "الجوال", "رقم البطاقة الشخصية", "تاريخ الولادة"])
    a.write_row(1, 0, ["1", "علي أحمد", "777000111", "01010101", "2001-01-01"])
    a.write_row(2, 0, ["2", "سعاد محمد", "777000222", "02020202", "1999-05-05"])
    b = wb.add_worksheet("الحصر الميداني")
    b.write_row(0, 0, ["الرقم الوطني", "تاريخ الميلاد", "الإسم الرباعي", "ملاحظات"])
    b.write_row(1, 0, ["01010101", "2001-01-01", "علي احمد", ""])
    b.write_row(2, 0, ["03030303", "1990-02-02", "منى علي", ""])
    wb.close()
    return path


@pytest.fixture
def ws(client: TestClient, tmp_path: Path) -> dict[str, Any]:
    ws = create_ws(client)
    f = import_file(client, ws, factory.matching_pair(tmp_path / "match.xlsx"))
    s = worksheets(client, f["id"])
    g = import_file(client, ws, _other_forms(tmp_path / "forms.xlsx"))
    t = worksheets(client, g["id"])
    return {"ws": ws, "left": s[0]["id"], "right": s[1]["id"], "newLeft": t[0]["id"], "newRight": t[1]["id"]}


def test_saved_rules_follow_headers_to_new_sheets(client: TestClient, ws: dict[str, Any]) -> None:
    body = {"name": "مطابقة المستفيدين", "sourceWorksheetId": ws["left"], "targetWorksheetId": ws["right"]}
    body["rules"] = RULES
    body["blocking"] = {"keys": [{"sourceCol": 1, "method": "exact"}]}
    _ok(client.post(f"{API}/workspaces/{ws['ws']}/matching/profiles", json=body), 201)
    templates = _ok(client.get(f"{API}/workspaces/{ws['ws']}/matching/templates"))["items"]
    assert [t["name"] for t in templates] == ["مطابقة المستفيدين"]
    assert templates[0]["fields"][0] == {"sourceHeader": "الرقم الوطني", "targetHeader": "رقم الهوية"}

    apply = {"sourceWorksheetId": ws["newLeft"], "targetWorksheetId": ws["newRight"]}
    m = _ok(client.post(f"{API}/workspaces/{ws['ws']}/matching/templates/apply", json=apply))
    assert m is not None and m["coverage"] == 1.0 and m["missing"] == []
    pairs = {(r["sourceCol"], r["targetCol"], r["comparator"]) for r in m["rules"]}
    # الرقم الوطني -> رقم البطاقة الشخصية (D) / الرقم الوطني (A); الاسم -> اسم المستفيد / الإسم الرباعي
    assert pairs == {(4, 1, "identifier"), (2, 3, "token_sort"), (5, 2, "date_equal")}
    assert m["blocking"]["keys"] == [{"sourceCol": 4, "method": "exact", "length": 3}]
    assert _ok(client.get(f"{API}/workspaces/{ws['ws']}/matching/templates"))["items"][0]["useCount"] == 1

    # the re-pointed rules are valid as a profile, and the user may add fields
    extra = {"sourceCol": 3, "targetCol": 4, "comparator": "normalized_exact", "weight": 1}
    new = {**apply, "name": "حصر جديد", "rules": [*m["rules"], extra]}
    _ok(client.post(f"{API}/workspaces/{ws['ws']}/matching/profiles", json=new), 201)
    assert len(_ok(client.get(f"{API}/workspaces/{ws['ws']}/matching/templates"))["items"]) == 2

    # a sheet pair with nothing in common gets no template
    none = {"sourceWorksheetId": ws["newRight"], "targetWorksheetId": ws["newRight"]}
    assert _ok(client.post(f"{API}/workspaces/{ws['ws']}/matching/templates/apply", json=none)) is None
    tid = templates[0]["id"]
    _ok(client.delete(f"{API}/workspaces/{ws['ws']}/matching/templates/{tid}"))
    names = [t["name"] for t in _ok(client.get(f"{API}/workspaces/{ws['ws']}/matching/templates"))["items"]]
    assert names == ["حصر جديد"]


def test_synonym_headers_are_suggested(client: TestClient, ws: dict[str, Any]) -> None:
    body = {"sourceWorksheetId": ws["newLeft"], "targetWorksheetId": ws["newRight"]}
    items = _ok(client.post(f"{API}/workspaces/{ws['ws']}/matching/column-suggestions", json=body))["items"]
    best = {}
    for s in sorted(items, key=lambda s: -s["score"]):
        best.setdefault(s["sourceCol"], s)
    assert best[4]["targetCol"] == 1  # رقم البطاقة الشخصية = الرقم الوطني
    assert best[2]["targetCol"] == 3  # اسم المستفيد = الإسم الرباعي
    assert best[5]["targetCol"] == 2
    keys = {r["key"] for r in best[4]["reasons"]}
    assert "header_synonym" in keys or "values_overlap" in keys


def test_edits_mark_results_stale_and_block_decisions(client: TestClient, ws: dict[str, Any]) -> None:
    body = {"name": "p", "sourceWorksheetId": ws["left"], "targetWorksheetId": ws["right"], "rules": RULES}
    profile = _ok(client.post(f"{API}/workspaces/{ws['ws']}/matching/profiles", json=body), 201)
    acc = _ok(
        client.post(f"{API}/workspaces/{ws['ws']}/matching/runs", json={"profileId": profile["id"]}), 202
    )
    assert wait_job(client, acc["jobId"])["status"] == "succeeded"
    run = _ok(client.get(f"{API}/matching/runs/{acc['runId']}"))
    assert run["stale"] is False and run["staleReasons"] == []

    groups = _ok(client.get(f"{API}/matching/runs/{run['id']}/groups", params={"limit": 50}))["items"]
    uid = record_uid(client, ws["left"], 2)
    changed_g = next(
        g
        for g in groups
        if uid in {r["recordUid"] for r in _ok(client.get(f"{API}/matching/groups/{g['id']}"))["records"]}
    )
    edit(client, ws["ws"], ws["left"], 2, 2, {"t": "s", "raw": "اسم بعد التعديل"})

    run = _ok(client.get(f"{API}/matching/runs/{run['id']}"))
    assert run["stale"] is True and run["staleReasons"] == ["edited"]
    listed = _ok(client.get(f"{API}/workspaces/{ws['ws']}/matching/runs"))["items"]
    assert listed[0]["stale"] is True
    detail = _ok(client.get(f"{API}/matching/groups/{changed_g['id']}"))
    assert detail["changedRecords"] == [uid]
    cand = detail["candidates"][0]
    r = client.post(
        f"{API}/matching/groups/{changed_g['id']}/decision",
        json={"action": "confirm_pair", "candidateId": cand["id"]},
    )
    assert r.status_code == 409 and r.json()["code"] == "RECORDS_CHANGED"
    # labels that change nothing stay allowed
    _ok(client.post(f"{API}/matching/groups/{changed_g['id']}/decision", json={"action": "ignore"}))
    # groups whose records did not change can still be decided
    other = next(
        g
        for g in groups
        if g["id"] != changed_g["id"]
        and not _ok(client.get(f"{API}/matching/groups/{g['id']}"))["changedRecords"]
    )
    oc = _ok(client.get(f"{API}/matching/groups/{other['id']}"))["candidates"][0]
    decided = client.post(
        f"{API}/matching/groups/{other['id']}/decision",
        json={"action": "confirm_pair", "candidateId": oc["id"]},
    )
    _ok(decided)

    # undoing the edit makes the results current again
    undo = client.post(
        f"{API}/transactions/undo",
        json={"workspaceId": ws["ws"]},
        headers={"If-Match": revision(client, ws["ws"])},
    )
    _ok(undo)
    assert _ok(client.get(f"{API}/matching/runs/{run['id']}"))["stale"] is False
