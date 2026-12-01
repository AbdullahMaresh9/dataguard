"""Cleaning and validation over HTTP (FR-04, FR-05; API_CONTRACTS.md §7, §8; TEST M; AC-03..AC-06)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.fixtures import factory
from tests.support import API, create_ws, edit, import_file, revision, rows, wait_job, worksheets


@pytest.fixture
def dirty(client: TestClient, tmp_path: Path) -> dict[str, Any]:
    ws = create_ws(client)
    f = import_file(client, ws, factory.dirty_quality(tmp_path / "dirty.xlsx"))
    sh = worksheets(client, f["id"])[0]
    return {"ws": ws, "file": f, "sheet": sh["id"]}


def _ok(r: Any, code: int = 200) -> Any:
    assert r.status_code == code, r.text
    return r.json()


def _profile(client: TestClient, ws: str, kind: str, body: dict[str, Any]) -> dict[str, Any]:
    data: dict[str, Any] = _ok(client.post(f"{API}/workspaces/{ws}/{kind}/profiles", json=body), 201)
    return data


def _run(client: TestClient, ws: str, kind: str, profile_id: str, **scope: Any) -> dict[str, Any]:
    acc = _ok(
        client.post(f"{API}/workspaces/{ws}/{kind}/runs", json={"profileId": profile_id, "scope": scope}), 202
    )
    job = wait_job(client, acc["jobId"])
    assert job["status"] == "succeeded", job
    run: dict[str, Any] = _ok(client.get(f"{API}/{kind}/runs/{acc['runId']}"))
    assert run["status"] == "completed"
    return run


def _issues(client: TestClient, run_id: str, **params: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cursor = None
    while True:
        q = {**params, "limit": 2, **({"cursor": cursor} if cursor else {})}
        page = _ok(client.get(f"{API}/validation/runs/{run_id}/issues", params=q))
        items += page["items"]
        cursor = page["nextCursor"]
        if cursor is None:
            return items


def _proposals(client: TestClient, run_id: str, **params: Any) -> list[dict[str, Any]]:
    page = _ok(client.get(f"{API}/cleaning/runs/{run_id}/proposals", params={"limit": 500, **params}))
    items: list[dict[str, Any]] = page["items"]
    return items


def _step(client: TestClient, ws: str, direction: str) -> None:
    r = client.post(
        f"{API}/transactions/{direction}",
        json={"workspaceId": ws},
        headers={"If-Match": revision(client, ws)},
    )
    assert r.status_code == 200, r.text


def _cv(v: dict[str, Any] | None) -> dict[str, Any] | None:
    return None if v is None else {k: x for k, x in v.items() if x is not None}


def _col(sheet: str, col: int) -> dict[str, Any]:
    return {"worksheetId": sheet, "col": col}


# ------------------------------------------------------------------ validation
def test_default_profiles_are_created_once(client: TestClient, dirty: dict[str, Any]) -> None:
    first = _ok(client.get(f"{API}/workspaces/{dirty['ws']}/validation/profiles"))["items"]
    again = _ok(client.get(f"{API}/workspaces/{dirty['ws']}/validation/profiles"))["items"]
    assert [p["id"] for p in first] == [p["id"] for p in again] and first[0]["isDefault"]
    cleaning = _ok(client.get(f"{API}/workspaces/{dirty['ws']}/cleaning/profiles"))["items"][0]
    enabled = {r["ruleType"] for r in cleaning["rules"] if r["enabled"]}
    assert enabled == {"trim", "collapse_spaces", "nbsp", "invisible_chars", "bidi_marks", "tatweel"}
    off = {r["ruleType"] for r in cleaning["rules"] if not r["enabled"]}
    assert {"alef_normalize", "taa_marbuta", "arabic_digits"} <= off  # never on by default


def test_validation_run_reports_issues_with_location(client: TestClient, dirty: dict[str, Any]) -> None:
    sh = dirty["sheet"]
    p = _profile(
        client,
        dirty["ws"],
        "validation",
        {
            "name": "طلاب",
            "rules": [
                {"ruleType": "required", "scope": "column", "target": _col(sh, 6), "severity": "critical"},
                {"ruleType": "required", "scope": "column", "target": _col(sh, 3), "severity": "warning"},
                {
                    "ruleType": "name_completeness",
                    "scope": "column",
                    "target": _col(sh, 2),
                    "params": {"minParts": 4},
                },
                {"ruleType": "email", "scope": "column", "target": _col(sh, 3)},
                {"ruleType": "phone", "scope": "column", "target": _col(sh, 4)},
                {
                    "ruleType": "numeric_range",
                    "scope": "column",
                    "target": _col(sh, 5),
                    "params": {"min": 5, "max": 100},
                },
                {"ruleType": "unique", "scope": "column", "target": _col(sh, 1), "severity": "critical"},
                {"ruleType": "invisible_chars", "scope": "sheet", "severity": "info"},
            ],
        },
    )
    run = _run(client, dirty["ws"], "validation", p["id"], fileIds=[dirty["file"]["id"]])
    issues = _issues(client, run["id"])
    found = {(i["ruleType"], i["location"]["ref"]) for i in issues}
    # AC-03: empty cells (F4 department, C6 email)
    assert ("required", "F4") in found and ("required", "C6") in found
    # AC-04: short names need review (B4 two words, B6 "abd al-rahman yahya" = 2 parts)
    short = {i["location"]["ref"]: i for i in issues if i["ruleType"] == "name_completeness"}
    assert set(short) == {"B4", "B6"}
    assert short["B6"]["explanationKey"] == "validation.issue.nameIncomplete"
    assert short["B6"]["explanationParams"] == {"parts": 2, "min": 4}
    assert ("email", "C4") in found and ("email", "C5") in found
    c5 = next(i for i in issues if i["ruleType"] == "email" and i["location"]["ref"] == "C5")
    assert _cv(c5["suggestedValue"]) == {"t": "s", "raw": "i@x.com"}
    assert ("phone", "D4") in found
    assert ("numeric_range", "E5") in found and ("numeric_range", "E6") in found  # 230; "19" as text
    assert {i["location"]["ref"] for i in issues if i["ruleType"] == "unique"} == {"A2", "A7"}
    assert ("invisible_chars", "B4") in found
    assert c5["location"]["sheet"] == "البيانات" and c5["recordUid"] and c5["location"]["row"] == 5
    assert _cv(c5["originalValue"]) == {"t": "s", "raw": "i@x.com "}
    assert c5["status"] == "open" and not c5["changedSinceRun"]
    empty = next(i for i in issues if i["location"]["ref"] == "F4")
    assert empty["originalValue"] is None
    stats = run["stats"]
    assert stats["issues"] == len(issues) and stats["bySeverity"]["critical"] == 3
    per_rule = {r["ruleId"]: r for r in stats["rules"]}
    required_f = p["rules"][0]["id"]
    assert per_rule[required_f] == {"ruleId": required_f, "checked": 6, "failed": 1, "passed": 5}
    counts = _ok(client.get(f"{API}/validation/runs/{run['id']}/counts"))
    assert sum(counts["bySeverity"].values()) == len(issues)
    crit = _issues(client, run["id"], severity="critical")
    assert {i["severity"] for i in crit} == {"critical"} and len(crit) == 3


def test_ignore_issue_and_changed_flag(client: TestClient, dirty: dict[str, Any]) -> None:
    sh = dirty["sheet"]
    p = _profile(
        client,
        dirty["ws"],
        "validation",
        {"name": "p", "rules": [{"ruleType": "required", "scope": "column", "target": _col(sh, 6)}]},
    )
    run = _run(client, dirty["ws"], "validation", p["id"])
    (issue,) = _issues(client, run["id"])
    r = client.patch(f"{API}/validation/issues/{issue['id']}", json={"status": "ignored", "reason": "مقبول"})
    assert _ok(r)["status"] == "ignored" and r.json()["statusReason"] == "مقبول"
    assert _issues(client, run["id"], status="open") == []
    edit(client, dirty["ws"], sh, 4, 6, {"t": "s", "raw": "الطب"})
    assert _issues(client, run["id"])[0]["changedSinceRun"]
    # a new run over the same sheet supersedes the old one
    run2 = _run(client, dirty["ws"], "validation", p["id"])
    assert _issues(client, run2["id"]) == []
    assert _ok(client.get(f"{API}/validation/runs/{run['id']}"))["status"] == "superseded"


def test_apply_suggestion_resolves_issue_and_undo_reopens(client: TestClient, dirty: dict[str, Any]) -> None:
    sh = dirty["sheet"]
    p = _profile(
        client,
        dirty["ws"],
        "validation",
        {"name": "p", "rules": [{"ruleType": "email", "scope": "column", "target": _col(sh, 3)}]},
    )
    run = _run(client, dirty["ws"], "validation", p["id"])
    c5 = next(i for i in _issues(client, run["id"]) if i["location"]["ref"] == "C5")
    url = f"{API}/validation/issues/{c5['id']}/apply-suggestion"
    assert client.post(url, json={}).status_code == 428
    op = _ok(client.post(url, json={}, headers={"If-Match": revision(client, dirty["ws"])}))
    assert op["type"] == "cell_set"
    assert rows(client, sh, 5, 5)[0]["cells"][2]["raw"] == "i@x.com"
    assert next(i for i in _issues(client, run["id"]) if i["id"] == c5["id"])["status"] == "resolved"
    _step(client, dirty["ws"], "undo")
    assert next(i for i in _issues(client, run["id"]) if i["id"] == c5["id"])["status"] == "open"


def test_invalid_rules_are_rejected(client: TestClient, dirty: dict[str, Any]) -> None:
    ws, sh = dirty["ws"], dirty["sheet"]
    bad = [
        {"ruleType": "regex", "scope": "column", "target": _col(sh, 1), "params": {"pattern": "("}},
        {"ruleType": "text_length", "scope": "column", "target": _col(sh, 1), "params": {}},
        {"ruleType": "required", "scope": "column"},
        {"ruleType": "cross_field", "scope": "column", "target": _col(sh, 1), "params": {"op": "lt"}},
    ]
    for rule in bad:
        r = client.post(f"{API}/workspaces/{ws}/validation/profiles", json={"name": "x", "rules": [rule]})
        assert r.status_code == 422, (rule, r.text)
    _profile(client, ws, "validation", {"name": "dup"})
    assert client.post(f"{API}/workspaces/{ws}/validation/profiles", json={"name": "dup"}).status_code == 409


def test_profile_rules_crud_and_archive(client: TestClient, dirty: dict[str, Any]) -> None:
    ws, sh = dirty["ws"], dirty["sheet"]
    p = _profile(client, ws, "validation", {"name": "crud"})
    p = _ok(
        client.post(
            f"{API}/validation/profiles/{p['id']}/rules",
            json={"ruleType": "word_count", "scope": "column", "target": _col(sh, 2), "params": {"min": 2}},
        ),
        201,
    )
    rule = p["rules"][0]
    assert rule["params"] == {"min": 2, "max": None} and p["version"] == 2
    p = _ok(
        client.put(
            f"{API}/validation/rules/{rule['id']}",
            json={"ruleType": "word_count", "scope": "column", "target": _col(sh, 2), "params": {"min": 3}},
        )
    )
    assert p["rules"][0]["id"] == rule["id"] and p["rules"][0]["params"]["min"] == 3
    _run(client, ws, "validation", p["id"])
    r = _ok(client.delete(f"{API}/validation/profiles/{p['id']}"))
    assert r == {"deleted": False, "archived": True}  # it has runs
    assert client.get(f"{API}/validation/profiles/{p['id']}").status_code == 404
    empty = _profile(client, ws, "validation", {"name": "temp"})
    assert _ok(client.delete(f"{API}/validation/profiles/{empty['id']}")) == {
        "deleted": True,
        "archived": False,
    }


def test_canonical_field_mapping_targets(client: TestClient, dirty: dict[str, Any]) -> None:
    ws, sh = dirty["ws"], dirty["sheet"]
    field = _ok(
        client.post(
            f"{API}/workspaces/{ws}/canonical-fields",
            json={"key": "full_name", "labelAr": "الاسم الكامل", "semanticType": "name"},
        ),
        201,
    )
    m = _ok(
        client.put(
            f"{API}/workspaces/{ws}/column-mappings",
            json={"worksheetId": sh, "mappings": [{"col": 2, "canonicalFieldId": field["id"]}]},
        )
    )
    assert m["items"] == [
        {"worksheetId": sh, "col": 2, "canonicalFieldId": field["id"], "fieldKey": "full_name"}
    ]
    p = _profile(
        client,
        ws,
        "validation",
        {
            "name": "by-field",
            "rules": [
                {
                    "ruleType": "name_completeness",
                    "scope": "column",
                    "target": {"canonicalFieldId": field["id"]},
                }
            ],
        },
    )
    run = _run(client, ws, "validation", p["id"])
    assert {i["location"]["ref"] for i in _issues(client, run["id"])} == {"B4", "B6"}
    bad = client.put(
        f"{API}/workspaces/{ws}/column-mappings",
        json={
            "worksheetId": sh,
            "mappings": [
                {"col": 2, "canonicalFieldId": field["id"]},
                {"col": 3, "canonicalFieldId": field["id"]},
            ],
        },
    )
    assert bad.status_code == 422


# ------------------------------------------------------------------ cleaning
def test_cleaning_preview_is_stateless(client: TestClient) -> None:
    body = {
        "value": {"t": "s", "raw": "  \u0623\u062d\u0645\u062f\u200b   \u0639\u0644\u064a "},
        "rules": [{"ruleType": "trim"}, {"ruleType": "collapse_spaces"}, {"ruleType": "invisible_chars"}],
    }
    out = _ok(client.post(f"{API}/cleaning/preview", json=body))
    assert out["changed"] and out["proposed"]["raw"] == "\u0623\u062d\u0645\u062f \u0639\u0644\u064a"
    assert [r["ruleType"] for r in out["appliedRules"]] == ["invisible_chars", "collapse_spaces", "trim"]
    assert out["invisibleChars"] == [{"codepoint": "U+200B", "name": "ZERO WIDTH SPACE", "index": 6}]
    # AC-06: alef normalisation is a suggestion only when the rule is chosen
    alef = {"value": {"t": "s", "raw": "\u0623\u062d\u0645\u062f"}, "rules": [{"ruleType": "alef_normalize"}]}
    assert (
        _ok(client.post(f"{API}/cleaning/preview", json=alef))["proposed"]["raw"]
        == "\u0627\u062d\u0645\u062f"
    )
    alef["rules"] = [{"ruleType": "trim"}]
    assert not _ok(client.post(f"{API}/cleaning/preview", json=alef))["changed"]


def _cleaning_run(client: TestClient, dirty: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    profile = _ok(client.get(f"{API}/workspaces/{dirty['ws']}/cleaning/profiles"))["items"][0]
    run = _run(client, dirty["ws"], "cleaning", profile["id"])
    return run, _proposals(client, run["id"])


def test_cleaning_run_proposes_without_changing_data(client: TestClient, dirty: dict[str, Any]) -> None:
    sh = dirty["sheet"]
    before = rows(client, sh)
    rev = revision(client, dirty["ws"])
    run, props = _cleaning_run(client, dirty)
    by_ref = {p["location"]["ref"]: p for p in props}
    # AC-05: repeated / leading / trailing spaces
    assert by_ref["B3"]["proposedValue"]["raw"] == "فاطمة عبد الله صالح ناصر"
    assert {r["ruleType"] for r in by_ref["B3"]["appliedRules"]} == {"collapse_spaces", "trim"}
    assert by_ref["B4"]["proposedValue"]["raw"] == "خالد أحمد"
    assert by_ref["B4"]["invisibleChars"][0]["name"] == "ZERO WIDTH SPACE"
    assert by_ref["B7"]["proposedValue"]["raw"] == "محمد صالح علي حسن"  # tatweel
    assert by_ref["C5"]["proposedValue"]["raw"] == "i@x.com"
    assert "B5" not in by_ref and "B2" not in by_ref  # hamza/alef untouched by default
    assert all(p["status"] == "proposed" for p in props)
    assert run["stats"]["proposals"] == len(props)
    assert rows(client, sh) == before and revision(client, dirty["ws"]) == rev  # nothing written
    counts = _ok(client.get(f"{API}/cleaning/runs/{run['id']}/counts"))
    assert counts["byStatus"] == {"proposed": len(props)} and counts["byRule"]["trim"] >= 2


def test_approve_apply_undo_redo(client: TestClient, dirty: dict[str, Any]) -> None:
    ws, sh = dirty["ws"], dirty["sheet"]
    run, props = _cleaning_run(client, dirty)
    by_ref = {p["location"]["ref"]: p for p in props}
    url = f"{API}/cleaning/runs/{run['id']}"
    # nothing approved yet: apply refuses
    r = client.post(f"{url}/apply", json={}, headers={"If-Match": revision(client, ws)})
    assert r.status_code == 422
    d = _ok(
        client.post(
            f"{url}/decisions", json={"approve": [by_ref["B3"]["id"]], "reject": [by_ref["B7"]["id"]]}
        )
    )
    assert d["changed"] == 2 and d["counts"]["approved"] == 1 and d["counts"]["rejected"] == 1
    assert client.post(f"{url}/apply", json={}).status_code == 428
    out = _ok(client.post(f"{url}/apply", json={}, headers={"If-Match": revision(client, ws)}))
    assert out["applied"] == 1 and out["remaining"] == 0 and out["operation"]["type"] == "cleaning_apply"
    assert rows(client, sh, 3, 3)[0]["cells"][1]["raw"] == "فاطمة عبد الله صالح ناصر"
    assert rows(client, sh, 7, 7)[0]["cells"][1]["raw"] == "مـحـمـد صالح علي حسن"  # rejected: untouched
    status = {p["id"]: p["status"] for p in _proposals(client, run["id"])}
    assert status[by_ref["B3"]["id"]] == "applied" and status[by_ref["B7"]["id"]] == "rejected"
    hist = _ok(client.get(f"{API}/workspaces/{ws}/history"))
    assert hist["undo"][0]["type"] == "cleaning_apply"
    _step(client, ws, "undo")
    assert rows(client, sh, 3, 3)[0]["cells"][1]["raw"] == factory.QUALITY_ROWS[1][1]
    assert {p["id"]: p["status"] for p in _proposals(client, run["id"])}[by_ref["B3"]["id"]] == "reverted"
    _step(client, ws, "redo")
    assert {p["id"]: p["status"] for p in _proposals(client, run["id"])}[by_ref["B3"]["id"]] == "applied"


def test_m_stale_proposal_is_never_applied(client: TestClient, dirty: dict[str, Any]) -> None:
    """TEST M: a cell edited after the run makes its proposal stale; apply refuses it."""
    ws, sh = dirty["ws"], dirty["sheet"]
    run, props = _cleaning_run(client, dirty)
    by_ref = {p["location"]["ref"]: p for p in props}
    url = f"{API}/cleaning/runs/{run['id']}"
    _ok(client.post(f"{url}/decisions", json={"approve": [by_ref["B3"]["id"], by_ref["B4"]["id"]]}))
    edit(client, ws, sh, 3, 2, {"t": "s", "raw": "اسم جديد كتبه المستخدم"})
    listed = {p["id"]: p["status"] for p in _proposals(client, run["id"])}
    assert listed[by_ref["B3"]["id"]] == "stale" and listed[by_ref["B4"]["id"]] == "approved"
    r = client.post(f"{url}/apply", json={}, headers={"If-Match": revision(client, ws)})
    assert r.status_code == 409 and r.json()["code"] == "STALE_PROPOSAL"
    assert r.json()["params"]["proposalIds"] == [by_ref["B3"]["id"]]
    assert rows(client, sh, 3, 3)[0]["cells"][1]["raw"] == "اسم جديد كتبه المستخدم"
    assert rows(client, sh, 4, 4)[0]["cells"][1]["raw"] == factory.QUALITY_ROWS[2][1]  # nothing written
    out = _ok(client.post(f"{url}/apply", json={}, headers={"If-Match": revision(client, ws)}))
    assert out["applied"] == 1  # the remaining approved one
    # approving a stale proposal again keeps it stale
    d = _ok(client.post(f"{url}/decisions", json={"approve": [by_ref["B3"]["id"]]}))
    assert d["stale"] == 0 and d["changed"] == 0  # already stale: not an open decision any more


def test_approve_all_with_filter_and_apply_by_file(client: TestClient, dirty: dict[str, Any]) -> None:
    ws, sh = dirty["ws"], dirty["sheet"]
    run, props = _cleaning_run(client, dirty)
    url = f"{API}/cleaning/runs/{run['id']}"
    d = _ok(client.post(f"{url}/decisions", json={"approveAll": {"ruleType": "tatweel"}}))
    assert d["counts"]["approved"] == 1
    d = _ok(client.post(f"{url}/decisions", json={"approveAll": {}}))
    assert d["counts"]["approved"] == len(props)
    out = _ok(
        client.post(
            f"{url}/apply", json={"fileId": dirty["file"]["id"]}, headers={"If-Match": revision(client, ws)}
        )
    )
    assert out["applied"] == len(props) and out["remaining"] == 0
    names = [r["cells"][1]["raw"] for r in rows(client, sh, 2, 7)]
    assert all("  " not in n and n == n.strip() and "\u200b" not in n and "\u0640" not in n for n in names)


def test_cleaning_runs_on_csv_never_change_types(client: TestClient, tmp_path: Path) -> None:
    ws = create_ws(client)
    path = tmp_path / "n.csv"
    path.write_text("id,v\n1, 0123 \n2,15.5\n", encoding="utf-8")
    import_file(client, ws, path)
    p = _profile(
        client,
        ws,
        "cleaning",
        {"name": "nums", "rules": [{"ruleType": "trim"}, {"ruleType": "numeric_text"}]},
    )
    run = _run(client, ws, "cleaning", p["id"])
    props = _proposals(client, run["id"])
    assert [(x["location"]["ref"], _cv(x["proposedValue"])) for x in props] == [
        ("B2", {"t": "s", "raw": "0123"})
    ]
