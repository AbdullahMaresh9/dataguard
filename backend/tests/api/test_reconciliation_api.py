"""Duplicates, merge and reconciliation over HTTP (FR-07, FR-08; API_CONTRACTS.md §10-§11).

TEST D' (merge touches only the chosen cells of the primary record), TEST E (field sources,
UNRESOLVED_CONFLICT), TEST F' (undo/redo of a merge), TEST L (nothing happens without approval).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import xlsxwriter
from fastapi.testclient import TestClient

from app.core.config import Settings
from tests.fixtures import factory
from tests.integrity.test_preservation_save import parts, row_cells, sheet_rows
from tests.support import (
    API,
    create_ws,
    current_version_file,
    edit,
    import_file,
    revision,
    rows,
    save,
    wait_job,
    worksheets,
)

ID = {"sourceCol": 1, "targetCol": 1, "comparator": "identifier", "role": "primary", "weight": 3}
NAME = {"sourceCol": 2, "targetCol": 2, "comparator": "token_sort", "role": "primary", "weight": 2}
PHONE = {"sourceCol": 3, "targetCol": 3, "comparator": "identifier", "weight": 1}


def _ok(r: Any, code: int = 200) -> Any:
    assert r.status_code == code, r.text
    return r.json()


def _run(client: TestClient, ws: str, body: dict[str, Any]) -> dict[str, Any]:
    prof = _ok(client.post(f"{API}/workspaces/{ws}/matching/profiles", json=body), 201)
    acc = _ok(client.post(f"{API}/workspaces/{ws}/matching/runs", json={"profileId": prof["id"]}), 202)
    assert wait_job(client, acc["jobId"])["status"] == "succeeded"
    run: dict[str, Any] = _ok(client.get(f"{API}/matching/runs/{acc['runId']}"))
    return run


def _groups(client: TestClient, run_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = _ok(
        client.get(f"{API}/matching/runs/{run_id}/groups", params={"limit": 500})
    )["items"]
    return items


def _values(client: TestClient, sheet: str) -> dict[int, list[str | None]]:
    out: dict[int, list[str | None]] = {}
    for r in rows(client, sheet):
        cells = [c.get("raw") or None if c else None for c in r["cells"]]
        while cells and cells[-1] is None:
            cells.pop()
        out[r["row"]] = cells + [None] * (5 - len(cells))
    return out


def _op(client: TestClient, ws: str, body: dict[str, Any], if_match: str | None = None) -> Any:
    return client.post(
        f"{API}/operations",
        json={"workspaceId": ws, **body},
        headers={"If-Match": if_match or revision(client, ws)},
    )


@pytest.fixture
def dups(client: TestClient, tmp_path: Path) -> dict[str, Any]:
    ws = create_ws(client)
    f = import_file(client, ws, factory.duplicates(tmp_path / "dups.xlsx"))
    sheet = worksheets(client, f["id"])[0]["id"]
    run = _run(client, ws, {"name": "مكررات", "sourceWorksheetId": sheet, "rules": [ID, NAME, PHONE]})
    groups = _groups(client, run["id"])
    by_rows = {(g["best"]["left"]["row"], g["best"]["right"]["row"]): g for g in groups}
    return {"ws": ws, "file": f, "sheet": sheet, "run": run, "groups": by_rows}


def _merge_body(
    group: dict[str, Any], primary: str, secondary: str, sources: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "type": "merge_fields",
        "primaryRecordUid": primary,
        "secondaryRecordUid": secondary,
        "matchGroupId": group["id"],
        "fieldSources": sources,
        "reason": "دمج سجل مكرر",
    }


# ------------------------------------------------------------------ duplicates (FR-07.02)
def test_duplicate_kind_is_reported(client: TestClient, dups: dict[str, Any]) -> None:
    g = dups["groups"]
    assert (2, 3) in g and (4, 5) in g
    assert g[(2, 3)]["best"]["duplicateKind"] == "exact"
    assert g[(4, 5)]["best"]["duplicateKind"] == "by_id"
    assert g[(2, 3)]["groupType"] == "duplicate_cluster"
    assert g[(2, 3)]["cohesion"] is None  # two records: nothing to check
    detail = _ok(client.get(f"{API}/matching/groups/{g[(2, 3)]['id']}"))
    assert [f["leftCol"] for f in detail["fields"]] == [1, 2, 3, 4, 5]  # one sheet: every column
    assert detail["fields"][1]["header"] == "الاسم"
    assert all(x["status"] == "open" and x["primaryRecordUid"] is None for x in g.values())


# ------------------------------------------------------------------ E: field sources
def test_merge_requires_a_source_for_every_differing_field(client: TestClient, dups: dict[str, Any]) -> None:
    ws, sheet = dups["ws"], dups["sheet"]
    group = dups["groups"][(4, 5)]
    detail = _ok(client.get(f"{API}/matching/groups/{group['id']}"))
    uid = {r["row"]: r["recordUid"] for r in detail["records"]}
    before, rev = _values(client, sheet), revision(client, ws)
    # name (2), phone (3, missing on the primary) and note (5) differ; only the name is decided
    r = _op(client, ws, _merge_body(group, uid[5], uid[4], [{"col": 2, "source": "primary"}]))
    assert r.status_code == 409 and r.json()["code"] == "UNRESOLVED_CONFLICT", r.text
    assert sorted(f["col"] for f in r.json()["params"]["fields"]) == [3, 5]
    assert _values(client, sheet) == before and revision(client, ws) == rev  # nothing changed


def test_merge_preview_approve_undo_redo(client: TestClient, dups: dict[str, Any]) -> None:
    ws, sheet = dups["ws"], dups["sheet"]
    group = dups["groups"][(4, 5)]
    detail = _ok(client.get(f"{API}/matching/groups/{group['id']}"))
    uid = {r["row"]: r["recordUid"] for r in detail["records"]}
    before = _values(client, sheet)
    sources = [
        {"col": 2, "source": "secondary"},  # name from row 4
        {"col": 3, "source": "secondary"},  # fill the missing phone from row 4
        {"col": 5, "source": "custom", "value": {"t": "s", "raw": "مدمج"}},
    ]
    rev = revision(client, ws)
    preview = _ok(_op(client, ws, _merge_body(group, uid[5], uid[4], sources), rev))
    assert preview["status"] == "previewed" and preview["approval"] == "pending"
    assert preview["confirmationToken"] and preview["impact"]["cellsChanged"] == 3
    assert {c["location"]["ref"] for c in preview["impact"]["sample"]} == {"B5", "C5", "E5"}
    assert preview["destructive"] is True  # B5 and E5 had values
    # TEST L: a preview changes nothing and is not on the undo stack
    assert _values(client, sheet) == before and revision(client, ws) == rev
    assert _ok(client.get(f"{API}/workspaces/{ws}/history"))["canUndo"] is False
    wrong = client.post(f"{API}/operations/{preview['id']}/approve", json={"confirmationToken": "x" * 64})
    assert wrong.status_code == 409 and wrong.json()["code"] == "CONFIRMATION_MISMATCH"
    applied = _ok(
        client.post(
            f"{API}/operations/{preview['id']}/approve",
            json={"confirmationToken": preview["confirmationToken"]},
        )
    )
    assert applied["status"] == "applied" and applied["approval"] == "approved" and applied["itemCount"] == 3
    after = _values(client, sheet)
    assert after[5][1] == before[4][1] and after[5][2] == before[4][2] and after[5][4] == "مدمج"
    assert after[5][0] == before[5][0] and after[5][3] == before[5][3]  # primary-only fields kept
    assert after[4] == before[4]  # the secondary record is unchanged
    assert {k: v for k, v in after.items() if k != 5} == {k: v for k, v in before.items() if k != 5}
    g = _ok(client.get(f"{API}/matching/groups/{group['id']}"))["group"]
    assert (
        g["status"] == "resolved" and g["decisionOpId"] == preview["id"] and g["primaryRecordUid"] == uid[5]
    )
    # a token is single use
    again = client.post(
        f"{API}/operations/{preview['id']}/approve", json={"confirmationToken": preview["confirmationToken"]}
    )
    assert again.status_code == 422
    # decisions on a merged group are refused until the merge is undone
    r = client.post(f"{API}/matching/groups/{group['id']}/decision", json={"action": "keep_both"})
    assert r.status_code == 422
    # TEST F': undo restores every cell and reopens the group; redo merges again
    _ok(
        client.post(
            f"{API}/transactions/undo", json={"workspaceId": ws}, headers={"If-Match": revision(client, ws)}
        )
    )
    assert _values(client, sheet) == before
    assert _ok(client.get(f"{API}/matching/groups/{group['id']}"))["group"]["status"] == "open"
    _ok(
        client.post(
            f"{API}/transactions/redo", json={"workspaceId": ws}, headers={"If-Match": revision(client, ws)}
        )
    )
    assert _values(client, sheet) == after
    assert _ok(client.get(f"{API}/matching/groups/{group['id']}"))["group"]["status"] == "resolved"
    ops = _ok(client.get(f"{API}/workspaces/{ws}/operations", params={"type": "merge_fields"}))["items"]
    assert [o["id"] for o in ops] == [preview["id"]] and ops[0]["fileId"] == dups["file"]["id"]


def test_approval_fails_when_data_changed_after_the_preview(client: TestClient, dups: dict[str, Any]) -> None:
    ws, sheet = dups["ws"], dups["sheet"]
    group = dups["groups"][(2, 3)]
    detail = _ok(client.get(f"{API}/matching/groups/{group['id']}"))
    uid = {r["row"]: r["recordUid"] for r in detail["records"]}
    body = _merge_body(
        group, uid[2], uid[3], [{"col": 5, "source": "custom", "value": {"t": "s", "raw": "x"}}]
    )
    preview = _ok(_op(client, ws, body))
    edit(client, ws, sheet, 7, 4, {"t": "s", "raw": "عدن"})  # any change moves the revision
    r = client.post(
        f"{API}/operations/{preview['id']}/approve", json={"confirmationToken": preview["confirmationToken"]}
    )
    assert r.status_code == 409 and r.json()["code"] == "CONFIRMATION_MISMATCH"
    assert _values(client, sheet)[2][4] is None  # not applied
    rejected = _ok(client.post(f"{API}/operations/{preview['id']}/reject", json={"reason": "قديم"}))
    assert rejected["status"] == "rejected" and rejected["approval"] == "rejected"
    listed = _ok(client.get(f"{API}/workspaces/{ws}/operations", params={"status": "rejected"}))["items"]
    assert [o["id"] for o in listed] == [preview["id"]]


def test_merge_without_changes_and_bad_requests(client: TestClient, dups: dict[str, Any]) -> None:
    ws = dups["ws"]
    group = dups["groups"][(2, 3)]
    detail = _ok(client.get(f"{API}/matching/groups/{group['id']}"))
    uid = {r["row"]: r["recordUid"] for r in detail["records"]}
    same = _op(client, ws, _merge_body(group, uid[2], uid[3], []))
    assert same.status_code == 422 and same.json()["params"]["reason"] == "no_changes"
    self_merge = _op(client, ws, _merge_body(group, uid[2], uid[2], []))
    assert self_merge.status_code == 422
    unknown = _op(client, ws, {"type": "explode", "matchGroupId": group["id"]})
    assert unknown.status_code == 422
    no_if_match = client.post(
        f"{API}/operations", json={"workspaceId": ws, **_merge_body(group, uid[2], uid[3], [])}
    )
    assert no_if_match.status_code == 428


# ------------------------------------------------------------------ D': only the primary's cells
@pytest.mark.integrity
def test_d_merge_changes_only_the_chosen_cells(
    client: TestClient, settings: Settings, dups: dict[str, Any], tmp_path: Path
) -> None:
    ws, f = dups["ws"], dups["file"]
    src = factory.duplicates(tmp_path / "again.xlsx")  # same bytes as the imported file
    group = dups["groups"][(4, 5)]
    detail = _ok(client.get(f"{API}/matching/groups/{group['id']}"))
    uid = {r["row"]: r["recordUid"] for r in detail["records"]}
    sources = [
        {"col": 2, "source": "primary"},
        {"col": 3, "source": "secondary"},
        {"col": 5, "source": "secondary"},
    ]
    preview = _ok(_op(client, ws, _merge_body(group, uid[5], uid[4], sources)))
    _ok(
        client.post(
            f"{API}/operations/{preview['id']}/approve",
            json={"confirmationToken": preview["confirmationToken"]},
        )
    )
    assert save(client, f["id"])["status"] == "succeeded"
    out = current_version_file(settings.data_dir, ws, client.get(f"{API}/files/{f['id']}").json())
    a, b = parts(src), parts(out)
    assert list(a) == list(b)
    assert [n for n in a if a[n] != b[n]] == ["xl/worksheets/sheet1.xml"]
    rows_a, rows_b = sheet_rows(a["xl/worksheets/sheet1.xml"]), sheet_rows(b["xl/worksheets/sheet1.xml"])
    assert rows_a.keys() == rows_b.keys()  # row count unchanged
    assert [r for r in rows_a if rows_a[r] != rows_b[r]] == [5]
    cells_a, cells_b = row_cells(rows_a[5]), row_cells(rows_b[5])
    assert sorted(c for c in cells_b if cells_a.get(c) != cells_b[c]) == ["C5", "E5"]
    head = a["xl/worksheets/sheet1.xml"].split(b"<sheetData", 1)[0]
    assert b["xl/worksheets/sheet1.xml"].startswith(head)  # dimension untouched


# ------------------------------------------------------------------ decisions (DB-only)
def test_group_decisions_are_operations_without_cell_changes(
    client: TestClient, dups: dict[str, Any]
) -> None:
    ws, sheet = dups["ws"], dups["sheet"]
    group = dups["groups"][(2, 3)]
    detail = _ok(client.get(f"{API}/matching/groups/{group['id']}"))
    uid = {r["row"]: r["recordUid"] for r in detail["records"]}
    before, rev = _values(client, sheet), revision(client, ws)
    kept = _ok(_op(client, ws, {"type": "keep_both", "matchGroupId": group["id"], "reason": "شخصان"}))
    assert kept["type"] == "keep_both" and kept["status"] == "applied" and kept["itemCount"] == 0
    g = _ok(client.get(f"{API}/matching/groups/{group['id']}"))["group"]
    assert g["status"] == "kept_both"
    assert g["decisionOpId"] == kept["id"]
    chosen = _ok(
        _op(client, ws, {"type": "choose_primary", "matchGroupId": group["id"], "recordUid": uid[3]})
    )
    assert chosen["type"] == "choose_primary"
    assert _ok(client.get(f"{API}/matching/groups/{group['id']}"))["group"]["primaryRecordUid"] == uid[3]
    bad = _op(client, ws, {"type": "choose_primary", "matchGroupId": group["id"], "recordUid": "nope"})
    assert bad.status_code == 422
    assert _values(client, sheet) == before and revision(client, ws) == rev  # no data change
    assert _ok(client.get(f"{API}/workspaces/{ws}/history"))["canUndo"] is False
    types = [o["type"] for o in _ok(client.get(f"{API}/workspaces/{ws}/operations"))["items"]]
    assert types == ["choose_primary", "keep_both"]
    _ok(client.post(f"{API}/matching/groups/{group['id']}/decision", json={"action": "reopen"}))
    g = _ok(client.get(f"{API}/matching/groups/{group['id']}"))["group"]
    assert g["status"] == "open" and g["primaryRecordUid"] is None and g["decisionOpId"] is None


# ------------------------------------------------------------------ two files
@pytest.fixture
def two_files(client: TestClient, tmp_path: Path) -> dict[str, Any]:
    ws = create_ws(client)
    left_p, right_p = factory.matching_files(tmp_path / "students.xlsx", tmp_path / "registry.xlsx")
    left_f = import_file(client, ws, left_p)
    right_f = import_file(client, ws, right_p)
    left = worksheets(client, left_f["id"])[0]["id"]
    right = worksheets(client, right_f["id"])[0]["id"]
    rules = [
        {"sourceCol": 1, "targetCol": 2, "comparator": "identifier", "role": "primary", "weight": 3,
         "conflictPolicy": "conflict_if_different"},
        {"sourceCol": 2, "targetCol": 1, "comparator": "token_sort", "role": "primary", "weight": 2},
        {"sourceCol": 3, "targetCol": 4, "comparator": "date_equal", "weight": 1},
        {"sourceCol": 4, "targetCol": 3, "comparator": "identifier", "weight": 1},
    ]  # fmt: skip
    run = _run(
        client,
        ws,
        {"name": "طلاب/سجل", "sourceWorksheetId": left, "targetWorksheetId": right, "rules": rules},
    )
    return {"ws": ws, "left_f": left_f, "right_f": right_f, "left": left, "right": right, "run": run}


def test_cross_file_merge_writes_only_the_primary_file(client: TestClient, two_files: dict[str, Any]) -> None:
    t = two_files
    ws = t["ws"]
    group = next(
        g
        for g in _groups(client, t["run"]["id"])
        if (g["best"]["left"]["row"], g["best"]["right"]["row"]) == (3, 3)
    )
    detail = _ok(client.get(f"{API}/matching/groups/{group['id']}"))
    assert [(f["leftCol"], f["rightCol"]) for f in detail["fields"]] == [(1, 2), (2, 1), (3, 4), (4, 3)]
    left_uid = next(r["recordUid"] for r in detail["records"] if r["worksheetId"] == t["left"])
    right_uid = next(r["recordUid"] for r in detail["records"] if r["worksheetId"] == t["right"])
    left_before = _values(client, t["left"])
    # primary = registry row 3 (right); the student sheet spells the name correctly.
    # Columns of the primary (right) sheet: 1 name, 2 id, 3 phone, 4 birth (mapped from the profile).
    body = _merge_body(group, right_uid, left_uid, [{"col": 1, "source": "secondary"}])
    preview = _ok(_op(client, ws, body))
    assert preview["fileId"] == t["right_f"]["id"]
    _ok(
        client.post(
            f"{API}/operations/{preview['id']}/approve",
            json={"confirmationToken": preview["confirmationToken"]},
        )
    )
    assert _values(client, t["right"])[3][0] == left_before[3][1]
    assert _values(client, t["left"]) == left_before
    files = {f["id"]: f for f in _ok(client.get(f"{API}/workspaces/{ws}/files"))["items"]}
    assert files[t["left_f"]["id"]]["pendingChanges"] == 0
    assert files[t["right_f"]["id"]]["pendingChanges"] == 1
    assert save(client, t["right_f"]["id"])["status"] == "succeeded"
    left_file = _ok(client.get(f"{API}/files/{t['left_f']['id']}"))
    assert left_file["currentVersion"]["versionNo"] == 1  # X's file gets no new version


# ------------------------------------------------------------------ reconciliation (FR-08)
def test_reconciliation_session_categories_and_apply(client: TestClient, two_files: dict[str, Any]) -> None:
    t = two_files
    ws, run_id = t["ws"], t["run"]["id"]
    assert client.get(f"{API}/matching/runs/{run_id}/reconciliation").status_code == 404
    session = _ok(client.post(f"{API}/matching/runs/{run_id}/reconciliation"), 201)
    assert _ok(client.post(f"{API}/matching/runs/{run_id}/reconciliation"))["id"] == session["id"]  # once
    assert [(f["leftCol"], f["rightCol"]) for f in session["fields"]] == [(1, 2), (2, 1), (3, 4), (4, 3)]
    cats = session["categories"]
    assert cats["only_source"] >= 1 and cats["only_target"] >= 1
    assert sum(cats.values()) == session["items"]
    items = _ok(client.get(f"{API}/reconciliation/{session['id']}/items", params={"limit": 200}))["items"]
    by_rows = {(i["item"]["leftRow"], i["item"]["rightRow"]): i for i in items}
    assert by_rows[(2, 2)]["item"]["category"] == "identical"
    assert by_rows[(2, 2)]["item"]["status"] == "resolved"
    assert by_rows[(3, 3)]["item"]["category"] == "partial"
    assert by_rows[(3, 3)]["states"][1] == "different"  # the name
    assert by_rows[(6, 6)]["item"]["category"] == "conflict"
    assert by_rows[(8, 8)]["item"]["category"] == "duplicate"
    assert by_rows[(10, None)]["item"]["category"] == "only_source"
    assert by_rows[(None, 11)]["item"]["category"] == "only_target"
    assert by_rows[(10, None)]["right"] is None and by_rows[(10, None)]["states"] == []
    only = _ok(client.get(f"{API}/reconciliation/{session['id']}/items", params={"category": "only_target"}))
    assert all(i["item"]["category"] == "only_target" for i in only["items"])
    # apply: the student sheet (left) is the reference for the name of registry row 3
    item = by_rows[(3, 3)]["item"]
    left_vals = _values(client, t["left"])
    body = {
        "type": "reconcile_apply",
        "entries": [
            {"itemId": item["id"], "referenceSide": "left", "fields": [{"col": 1, "source": "reference"}]}
        ],
    }
    preview = _ok(_op(client, ws, body))
    assert preview["status"] == "previewed" and preview["impact"]["cellsChanged"] == 1
    assert preview["impact"]["sample"][0]["location"]["ref"] == "A3"
    _ok(
        client.post(
            f"{API}/operations/{preview['id']}/approve",
            json={"confirmationToken": preview["confirmationToken"]},
        )
    )
    assert _values(client, t["right"])[3][0] == left_vals[3][1]
    assert _values(client, t["left"]) == left_vals
    fresh = _ok(client.get(f"{API}/reconciliation/{session['id']}/items", params={"status": "applied"}))[
        "items"
    ]
    assert [i["item"]["id"] for i in fresh] == [item["id"]]
    assert fresh[0]["states"][1] == "equal" and fresh[0]["item"]["operationId"] == preview["id"]
    # undo puts the item back to open
    _ok(
        client.post(
            f"{API}/transactions/undo", json={"workspaceId": ws}, headers={"If-Match": revision(client, ws)}
        )
    )
    back = _ok(client.get(f"{API}/reconciliation/{session['id']}/items", params={"status": "applied"}))[
        "items"
    ]
    assert back == []
    # single-side items cannot be applied; they can be skipped (BR-08: left unchanged)
    lone = by_rows[(10, None)]["item"]
    r = _op(
        client,
        ws,
        {
            "type": "reconcile_apply",
            "entries": [{"itemId": lone["id"], "referenceSide": "left", "fields": []}],
        },
    )
    assert r.status_code == 422
    skipped = _ok(client.post(f"{API}/reconciliation/items/{lone['id']}/status", json={"status": "skipped"}))
    assert skipped["status"] == "skipped"
    counts = _ok(client.get(f"{API}/reconciliation/{session['id']}"))["statusCounts"]
    assert counts["skipped"] == 1


def test_reconciliation_needs_two_sheets(client: TestClient, dups: dict[str, Any]) -> None:
    r = client.post(f"{API}/matching/runs/{dups['run']['id']}/reconciliation")
    assert r.status_code == 422 and r.json()["params"]["reason"] == "single_sheet_run"


def test_chained_cluster_is_flagged_low_cohesion(client: TestClient, tmp_path: Path) -> None:
    path = tmp_path / "chain.xlsx"
    wb = xlsxwriter.Workbook(str(path))
    sh = wb.add_worksheet("s")
    sh.write_row(0, 0, ["f1", "f2", "f3", "f4"])
    # A~B share 3 of 4 fields (75), B~C share 3 of 4 (75), A~C only 2 (50)
    for r, row in enumerate([("a", "b", "c", "d"), ("a", "b", "c", "e"), ("a", "b", "f", "e")], start=1):
        sh.write_row(r, 0, row)
    wb.close()
    ws = create_ws(client)
    f = import_file(client, ws, path)
    sheet = worksheets(client, f["id"])[0]["id"]
    rules = [{"sourceCol": c, "targetCol": c, "comparator": "identifier", "weight": 1} for c in (1, 2, 3, 4)]
    run = _run(client, ws, {"name": "سلسلة", "sourceWorksheetId": sheet, "rules": rules})
    groups = _groups(client, run["id"])
    assert len(groups) == 1
    g = groups[0]
    assert g["groupType"] == "duplicate_cluster" and g["candidateCount"] == 2
    assert g["cohesion"] == "low_cohesion" and g["minPairScore"] == 50 and g["maxScore"] == 75


def test_restore_original_reopens_merged_groups(client: TestClient, dups: dict[str, Any]) -> None:
    ws, f = dups["ws"], dups["file"]
    group = dups["groups"][(4, 5)]
    detail = _ok(client.get(f"{API}/matching/groups/{group['id']}"))
    uid = {r["row"]: r["recordUid"] for r in detail["records"]}
    sources = [{"col": c, "source": "secondary"} for c in (2, 3, 5)]
    preview = _ok(_op(client, ws, _merge_body(group, uid[5], uid[4], sources)))
    token = {"confirmationToken": preview["confirmationToken"]}
    _ok(client.post(f"{API}/operations/{preview['id']}/approve", json=token))
    assert save(client, f["id"])["status"] == "succeeded"
    r = client.post(
        f"{API}/files/{f['id']}/restore-original",
        json={"confirm": True, "reason": "تراجع"},
        headers={"If-Match": revision(client, ws)},
    )
    assert r.status_code == 202, r.text
    assert wait_job(client, r.json()["jobId"])["status"] == "succeeded"
    g = _ok(client.get(f"{API}/matching/groups/{group['id']}"))["group"]
    assert g["status"] == "open" and g["decisionOpId"] is None
