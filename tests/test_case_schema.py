"""Schema validation for every handcrafted case, plus the Sprint 1 Case 1 acceptance facts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from tests.conftest import CASE_MANIFESTS, load_json


def errors_for(validator: Draft202012Validator, manifest: dict[str, Any]) -> list[str]:
    return [f"{'/'.join(map(str, e.path))}: {e.message}" for e in validator.iter_errors(manifest)]


def test_at_least_one_case_exists() -> None:
    assert CASE_MANIFESTS


@pytest.mark.parametrize("path", CASE_MANIFESTS, ids=lambda p: p.parent.name)
def test_manifest_matches_schema(validator: Draft202012Validator, path: Path) -> None:
    manifest: dict[str, Any] = load_json(path)
    assert errors_for(validator, manifest) == []
    assert manifest["meta"]["case_id"] == path.parent.name


# --- The schema must actually reject broken manifests ---------------------------


def test_rejects_missing_section(validator: Draft202012Validator, case_01: dict[str, Any]) -> None:
    del case_01["solution_locks"]
    assert errors_for(validator, case_01)


def test_rejects_unknown_lock_type(validator: Draft202012Validator, case_01: dict[str, Any]) -> None:
    case_01["locks"][0]["type"] = "RETINA"
    assert errors_for(validator, case_01)


def test_rejects_pin_lock_without_pin(validator: Draft202012Validator, case_01: dict[str, Any]) -> None:
    lock: dict[str, Any] = next(l for l in case_01["locks"] if l["type"] == "PIN")
    lock["expected_pin"] = None
    assert errors_for(validator, case_01)


def test_rejects_mag_lock_without_switch(validator: Draft202012Validator, case_01: dict[str, Any]) -> None:
    lock: dict[str, Any] = next(l for l in case_01["locks"] if l["type"] == "MAG_BREAKER")
    lock["powered_by_switch"] = None
    assert errors_for(validator, case_01)


def test_rejects_missing_nullable_prop_field(validator: Draft202012Validator, case_01: dict[str, Any]) -> None:
    del case_01["echo_props"][0]["uv_hidden_text"]
    assert errors_for(validator, case_01)


def test_rejects_bad_app_target(validator: Draft202012Validator, case_01: dict[str, Any]) -> None:
    case_01["desk_records"][0]["app_target"] = "EMAIL"
    assert errors_for(validator, case_01)


def test_rejects_suspect_assertion_without_suspect(validator: Draft202012Validator, case_01: dict[str, Any]) -> None:
    case_01["clue_matrix"]["clues"][0]["asserts"] = [{"kind": "EXCLUDE", "axis": "TIME"}]
    assert errors_for(validator, case_01)


def test_rejects_stray_field(validator: Draft202012Validator, case_01: dict[str, Any]) -> None:
    case_01["suspects"][0]["shoe_size"] = 42
    assert errors_for(validator, case_01)


# --- Case 1 acceptance facts from the Sprint 1 brief ----------------------------


def test_case_01_meta(case_01: dict[str, Any]) -> None:
    meta: dict[str, Any] = case_01["meta"]
    assert (meta["date_str"], meta["sweep_timer_sec"], meta["max_fax_charges"]) == ("1994-11-14", 2400, 3)


def test_case_01_panel_e31(case_01: dict[str, Any]) -> None:
    panel: dict[str, Any] = case_01["electrical_panels"][0]
    assert (panel["panel_id"], panel["max_amps"], panel["penalty_sec"]) == ("E-31", 30, 300)
    assert {s["id"]: (s["amps"], s["shorted"]) for s in panel["switches"]} == {
        "SW-A": (15, False),
        "SW-B": (20, True),
        "SW-C": (10, False),
        "SW-D": (15, False),
    }


def test_case_01_dumbwaiter_pin_comes_from_circular_19(case_01: dict[str, Any]) -> None:
    lock: dict[str, Any] = next(l for l in case_01["locks"] if l["type"] == "PIN")
    assert lock["expected_pin"] == "0107"
    record: dict[str, Any] = next(r for r in case_01["desk_records"] if r["doc_id"] == lock["pin_source_doc_id"])
    assert record["app_target"] == "QUERY"
    assert "Warsaw Tariff Circular #19" in record["title"]
    assert "0107" in record["body_markdown"]


def test_case_01_suspects_and_solution(case_01: dict[str, Any]) -> None:
    assert {s["full_name"] for s in case_01["suspects"]} == {
        "Elena Rostova",
        "Marcus Vance",
        "Dr. Tomas Lindqvist",
        "Klara Novak",
    }
    solution: dict[str, Any] = case_01["solution_locks"]
    assert {k: v for k, v in solution.items() if k != "options"} == {
        "culprit_id": "elena_rostova",
        "accomplice_id": "none",
        "time_window_id": "22:10-22:18",
        "method_vector_id": "dumbwaiter_cyanide",
        "motive_id": "vistula_export_fraud",
    }


def test_case_01_story_beats_are_encoded(case_01: dict[str, Any]) -> None:
    props: dict[str, dict[str, Any]] = {p["prop_id"]: p for p in case_01["echo_props"]}
    records_text: str = " ".join(r["body_markdown"] for r in case_01["desk_records"])
    assert "22:45" in props["CLOCK_305"]["surface_description"]
    assert "Tipp-Ex" in props["CLOCK_305"]["uv_hidden_text"]
    assert "22:18" in records_text  # pacemaker pager telemetry
    assert props["KLARA_TIMER_301"]["rf_signal_freq"] is not None
    assert props["MARCUS_BOOTH_303"]["room_id"] == "ROOM_303"
    assert "+44-171-555-0192" in records_text
    assert "VISTULA HOLDINGS" in props["SHREDDED_FICHE_302"]["surface_description"]
    assert props["SHREDDED_FICHE_302"]["faxable_asset_id"] is not None
    assert {r["display_name"].split()[0] for r in case_01["rooms"]} >= {"301", "302", "303", "304", "305"}
