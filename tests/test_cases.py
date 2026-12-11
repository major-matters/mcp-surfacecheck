"""Mandatory deduction verification gate.

Schema validation for every handcrafted case, the Case 1 acceptance facts, the clue-matrix
solver (must pass good cases and catch each class of broken case), and 1,000 procedural seeds.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from solver.clue_matrix_solver import SolverReport, candidates, solve
from solver.seed_generator import generate_manifest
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



def clue(manifest: dict[str, Any], clue_id: str) -> dict[str, Any]:
    return next(c for c in manifest["clue_matrix"]["clues"] if c["clue_id"] == clue_id)


def drop_clue(manifest: dict[str, Any], clue_id: str) -> None:
    manifest["clue_matrix"]["clues"].remove(clue(manifest, clue_id))


@pytest.mark.parametrize("path", CASE_MANIFESTS, ids=lambda p: p.parent.name)
def test_handcrafted_case_is_uniquely_solvable(path: Path) -> None:
    report: SolverReport = solve(load_json(path))
    assert report.errors == []
    assert len(report.valid_solutions) == 1
    assert report.unsafe_noncritical_props == []
    assert report.safety_ratio >= 0.70


def test_case_01_resolves_to_declared_culprit(case_01: dict[str, Any]) -> None:
    report: SolverReport = solve(case_01)
    assert report.valid_solutions == [case_01["solution_locks"]["culprit_id"]]
    assert report.ground_truth_solutions == report.valid_solutions


def test_forged_alibi_stands_until_the_dictaphone_is_found(case_01: dict[str, Any]) -> None:
    culprit: str = case_01["solution_locks"]["culprit_id"]
    assert culprit not in candidates(case_01, frozenset({"DICTAPHONE_302"}))
    assert culprit in candidates(case_01)


def test_staged_clock_keeps_suspicion_alive_until_uv_inspection(case_01: dict[str, Any]) -> None:
    # Without the clock, the forged duty cable contests Lindqvist's gate-ledger alibi.
    assert "tomas_lindqvist" in candidates(case_01, frozenset({"CLOCK_305"}), ["TIME"])
    assert "tomas_lindqvist" not in candidates(case_01, frozenset(), ["TIME"])


def test_detects_second_ground_truth_solution(case_01: dict[str, Any]) -> None:
    culprit: dict[str, Any] = case_01["suspects"][0]
    case_01["suspects"][3]["traits"] = culprit["traits"]
    report: SolverReport = solve(case_01)
    assert any("ground truth" in e for e in report.errors)
    assert any("false EXCLUDE" in e for e in report.errors)


def test_detects_ambiguous_case(case_01: dict[str, Any]) -> None:
    drop_clue(case_01, "C13_CODE_HOLDERS")
    drop_clue(case_01, "C22_KLARA_LOCKER")
    drop_clue(case_01, "C23_PASS_STUB")
    report: SolverReport = solve(case_01)
    assert len(report.valid_solutions) == 2
    assert any("valid_solutions" in e for e in report.errors)


def test_detects_partial_clue_safety_violation(case_01: dict[str, Any]) -> None:
    # Klara is now cleared only by her locker, a non-critical prop.
    drop_clue(case_01, "C23_PASS_STUB")
    code_holders: dict[str, Any] = clue(case_01, "C13_CODE_HOLDERS")
    code_holders["asserts"] = [a for a in code_holders["asserts"] if a["suspect_id"] != "klara_novak"]
    report: SolverReport = solve(case_01)
    assert report.valid_solutions == ["elena_rostova"]
    assert report.unsafe_noncritical_props == ["KLARA_LOCKER_301"]
    assert any("partial clue safety" in e for e in report.errors)


def test_detects_uncontradicted_forgery(case_01: dict[str, Any]) -> None:
    del clue(case_01, "C05_DICTATION_ALIBI")["refuted_by_props"]
    assert any("not contradicted by any prop" in e for e in solve(case_01).errors)


def test_detects_forged_record_missing_from_matrix(case_01: dict[str, Any]) -> None:
    drop_clue(case_01, "C21_PATROL_TAPE")
    assert any("DOC_PATROL_TAPE" in e for e in solve(case_01).errors)


def test_detects_lying_genuine_source(case_01: dict[str, Any]) -> None:
    clue(case_01, "C17_GATE_LOG")["asserts"][0]["suspect_id"] = "elena_rostova"
    assert any("false EXCLUDE" in e for e in solve(case_01).errors)


def test_detects_unestablished_axis(case_01: dict[str, Any]) -> None:
    drop_clue(case_01, "C03_CLOCK_STAGED")
    assert any("PHYSICAL_TRACE is never established" in e for e in solve(case_01).errors)


def test_detects_solution_disagreeing_with_truth(case_01: dict[str, Any]) -> None:
    case_01["solution_locks"]["time_window_id"] = "22:40-22:45"
    assert any("disagrees with clue_matrix.truth.TIME" in e for e in solve(case_01).errors)


def test_detects_dangling_references(case_01: dict[str, Any]) -> None:
    case_01["echo_props"][0]["room_id"] = "ROOM_999"
    case_01["clue_matrix"]["critical_props"].append("GHOST_PROP")
    errors: list[str] = solve(case_01).errors
    assert any("unknown room ROOM_999" in e for e in errors)
    assert any("GHOST_PROP" in e for e in errors)


def test_detects_lock_wired_to_shorted_switch(case_01: dict[str, Any]) -> None:
    lock: dict[str, Any] = next(l for l in case_01["locks"] if l["lock_id"] == "DOOR_305_MAG")
    lock["powered_by_switch"] = "SW-B"
    assert any("unopenable" in e for e in solve(case_01).errors)


def test_detects_underivable_pin(case_01: dict[str, Any]) -> None:
    next(l for l in case_01["locks"] if l["type"] == "PIN")["expected_pin"] = "9999"
    assert any("not derivable" in e for e in solve(case_01).errors)


SEED_COUNT: int = 1000
SEEDS: list[str] = [(date(1994, 1, 1) + timedelta(days=i)).isoformat() for i in range(SEED_COUNT)]


def test_generation_is_deterministic() -> None:
    assert generate_manifest("1994-11-14") == generate_manifest("1994-11-14")
    assert generate_manifest("1994-11-14") != generate_manifest("1994-11-15")


@pytest.mark.parametrize("seed", ["", "tomorrow", "1994-13-01", "19941114", "1994-11-14T00:00"])
def test_rejects_malformed_seed(seed: str) -> None:
    with pytest.raises(ValueError):
        generate_manifest(seed)


def test_thousand_seeds_validate_and_solve(validator: Draft202012Validator) -> None:
    failures: dict[str, list[str]] = {}
    fingerprints: set[str] = set()
    culprit_slots: set[int] = set()
    for seed in SEEDS:
        manifest: dict[str, Any] = generate_manifest(seed)
        problems: list[str] = [e.message for e in validator.iter_errors(manifest)]
        if not problems:
            report = solve(manifest)
            problems = list(report.errors)
            if len(report.valid_solutions) != 1:
                problems.append(f"valid_solutions={report.valid_solutions}")
        if problems:
            failures[seed] = problems
        fingerprints.add(json.dumps(manifest["clue_matrix"], sort_keys=True))
        suspect_ids: list[str] = [s["id"] for s in manifest["suspects"]]
        culprit_slots.add(suspect_ids.index(manifest["solution_locks"]["culprit_id"]))
    assert failures == {}, f"{len(failures)}/{SEED_COUNT} seeds failed: {dict(list(failures.items())[:3])}"
    assert len(fingerprints) > SEED_COUNT * 0.99
    assert culprit_slots == {0, 1, 2, 3}


def test_generated_case_breaks_when_a_record_exclusion_is_removed() -> None:
    """Guard against a vacuous solver: sabotaging a generated case must be caught."""
    manifest: dict[str, Any] = generate_manifest("1994-11-14")
    clues: list[dict[str, Any]] = manifest["clue_matrix"]["clues"]
    victim: dict[str, Any] = next(
        c for c in clues if c["source_type"] == "RECORD" and c["asserts"][0]["kind"] == "EXCLUDE"
        and "refuted_by_props" not in c
    )
    clues.remove(victim)
    assert any("partial clue safety" in e for e in solve(manifest).errors)
