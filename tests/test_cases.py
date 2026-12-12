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


# --- Case 1 acceptance facts (docs/GDD_CASE_01_SPEC.md) -------------------------


def test_case_01_meta(case_01: dict[str, Any]) -> None:
    meta: dict[str, Any] = case_01["meta"]
    assert (meta["date_str"], meta["sweep_timer_sec"], meta["max_fax_charges"]) == ("1994-11-14", 2400, 3)
    assert (case_01["victim"]["true_tod"], case_01["victim"]["staged_tod"]) == ("22:18", "22:45")


def test_case_01_panel_e31(case_01: dict[str, Any]) -> None:
    panel: dict[str, Any] = case_01["electrical_panels"][0]
    assert (panel["panel_id"], panel["max_amps"], panel["penalty_sec"]) == ("E-31", 30, 300)
    switches: dict[str, dict[str, Any]] = {s["id"]: s for s in panel["switches"]}
    assert {k: (s["amps"], s["shorted"]) for k, s in switches.items()} == {
        "SW-A": (15, False),
        "SW-B": (20, True),
        "SW-C": (10, False),
        "SW-D": (15, False),
    }
    # GDD Act I: SW-A + SW-C = 25 A is the working combination and powers the 302 override.
    assert switches["SW-A"]["amps"] + switches["SW-C"]["amps"] <= panel["max_amps"]
    override: dict[str, Any] = next(l for l in case_01["locks"] if l["type"] == "DESK_OVERRIDE")
    assert (override["lock_id"], override["powered_by_switch"]) == ("DOOR_302_MAG", "SW-C")


def test_case_01_dumbwaiter_pin_comes_from_circular_19(case_01: dict[str, Any]) -> None:
    lock: dict[str, Any] = next(l for l in case_01["locks"] if l["type"] == "PIN")
    assert (lock["expected_pin"], lock["pin_source_doc_id"]) == ("0107", "CIRC-19")
    record: dict[str, Any] = next(r for r in case_01["desk_records"] if r["doc_id"] == "CIRC-19")
    assert record["app_target"] == "QUERY" and "01/07" in record["body_markdown"]


def test_case_01_suspects_and_solution(case_01: dict[str, Any]) -> None:
    assert {s["full_name"]: s["badge_id"] for s in case_01["suspects"]} == {
        "Elena Rostova": "102",
        "Marcus Vance": "104",
        "Dr. Tomas Lindqvist": "VIS-09",
        "Klara Novak": "101",
    }
    solution: dict[str, Any] = case_01["solution_locks"]
    assert {k: v for k, v in solution.items() if k != "options"} == {
        "culprit_id": "elena_rostova",
        "accomplice_id": "acted_alone_framed_marcus_vance",
        "time_window_id": "22:10_22:18",
        "method_vector_id": "cyanide_tea_via_room_304_dumbwaiter",
        "motive_id": "conceal_1.2m_dm_vistula_export_embezzlement",
    }


def test_case_01_story_beats_are_encoded(case_01: dict[str, Any]) -> None:
    props: dict[str, dict[str, Any]] = {p["prop_id"]: p for p in case_01["echo_props"]}
    records: dict[str, dict[str, Any]] = {r["doc_id"]: r for r in case_01["desk_records"]}
    assert "22:45" in props["shattered_wall_clock"]["surface_description"]
    assert "Tipp-Ex" in props["shattered_wall_clock"]["uv_hidden_text"]
    assert "22:18" in props["pacemaker_pager"]["surface_description"]
    assert props["checkpoint_2_sensor"]["rf_signal_freq"] and "timer" in props["checkpoint_2_sensor"]["rf_hidden_text"]
    assert props["basement_door_reader"]["rf_signal_freq"] and props["acoustic_booth"]["room_id"] == "room_303"
    assert "+44-171-555-0192" in props["dictaphone_rig"]["surface_description"]
    assert "Speaking Clock" in records["DIR-INTL"]["body_markdown"]
    assert props["shredded_microfiche"]["faxable_asset_id"] == "FAX_VISTULA_1200000_DM"
    assert "22:04 EXIT SIDE" in props["turnstile_receipt"]["surface_description"]
    assert "SPOOFED" not in " ".join(r["body_markdown"] for r in case_01["desk_records"])
    assert {r["doc_id"] for r in case_01["desk_records"] if r["is_forged"]} == {
        "SW-LOG-1114-A", "SW-LOG-1114-D", "SW-LOG-1114-E", "SW-LOG-1114-F",
    }


# --- Clue-matrix solver ---------------------------------------------------------


def clue(manifest: dict[str, Any], clue_id: str) -> dict[str, Any]:
    return next(c for c in manifest["clue_matrix"]["clues"] if c["clue_id"] == clue_id)


def drop_clue(manifest: dict[str, Any], clue_id: str) -> None:
    manifest["clue_matrix"]["clues"].remove(clue(manifest, clue_id))


def drop_assertions(manifest: dict[str, Any], clue_id: str, suspect_id: str) -> None:
    target: dict[str, Any] = clue(manifest, clue_id)
    target["asserts"] = [a for a in target["asserts"] if a.get("suspect_id") != suspect_id]


@pytest.mark.parametrize("path", CASE_MANIFESTS, ids=lambda p: p.parent.name)
def test_handcrafted_case_is_uniquely_solvable(path: Path) -> None:
    report: SolverReport = solve(load_json(path))
    assert report.errors == []
    assert len(report.valid_solutions) == 1
    assert report.unsafe_noncritical_props == []
    assert report.safety_ratio >= 0.70


def test_case_01_resolves_to_declared_culprit(case_01: dict[str, Any]) -> None:
    report: SolverReport = solve(case_01)
    assert report.valid_solutions == ["elena_rostova"]
    assert report.ground_truth_solutions == report.valid_solutions


def test_spoofed_call_log_is_an_alibi_until_the_dictaphone_is_found(case_01: dict[str, Any]) -> None:
    assert "elena_rostova" not in candidates(case_01, frozenset({"dictaphone_rig"}))
    assert "elena_rostova" in candidates(case_01)


def test_badge_replay_frames_vance_until_echo_finds_the_proof(case_01: dict[str, Any]) -> None:
    missed: frozenset[str] = frozenset({"acoustic_booth", "basement_door_reader"})
    assert "marcus_vance" in candidates(case_01, missed, ["TIME"])
    assert "marcus_vance" not in candidates(case_01, frozenset(), ["TIME"])


def test_guard_wand_log_collapses_when_the_timer_is_found(case_01: dict[str, Any]) -> None:
    # With the timer found the wand log is void, so only the notebook clears Novak on TIME.
    assert "klara_novak" in candidates(case_01, frozenset({"klara_notebook"}), ["TIME"])
    assert "klara_novak" not in candidates(case_01, frozenset({"checkpoint_2_sensor"}), ["TIME"])


def test_detects_second_ground_truth_solution(case_01: dict[str, Any]) -> None:
    case_01["suspects"][3]["traits"] = case_01["suspects"][0]["traits"]
    report: SolverReport = solve(case_01)
    assert any("ground truth" in e for e in report.errors)
    assert any("false EXCLUDE" in e for e in report.errors)


def test_detects_ambiguous_case(case_01: dict[str, Any]) -> None:
    drop_assertions(case_01, "C11_DISPATCH_ACL", "klara_novak")
    drop_clue(case_01, "C19_NOTEBOOK")
    report: SolverReport = solve(case_01)
    assert report.valid_solutions == ["elena_rostova", "klara_novak"]
    assert any("valid_solutions" in e for e in report.errors)


def test_detects_partial_clue_safety_violation(case_01: dict[str, Any]) -> None:
    # Without the dispatch access list, Novak is cleared only by her notebook (non-critical).
    drop_assertions(case_01, "C11_DISPATCH_ACL", "klara_novak")
    report: SolverReport = solve(case_01)
    assert report.valid_solutions == ["elena_rostova"]
    assert report.unsafe_noncritical_props == ["klara_notebook"]
    assert any("partial clue safety" in e for e in report.errors)


def test_detects_uncontradicted_forgery(case_01: dict[str, Any]) -> None:
    del clue(case_01, "C07_EXT302_CALL")["refuted_by_props"]
    assert any("not contradicted by any prop" in e for e in solve(case_01).errors)


def test_detects_forged_record_missing_from_matrix(case_01: dict[str, Any]) -> None:
    drop_clue(case_01, "C18_GUARD_WAND")
    assert any("SW-LOG-1114-E" in e for e in solve(case_01).errors)


def test_detects_lying_genuine_source(case_01: dict[str, Any]) -> None:
    clue(case_01, "C12_NIGHT_SEAL")["asserts"][0]["suspect_id"] = "elena_rostova"
    assert any("false EXCLUDE" in e for e in solve(case_01).errors)


def test_detects_unestablished_axis(case_01: dict[str, Any]) -> None:
    drop_clue(case_01, "C01_PAGER")
    assert any("TIME is never established" in e for e in solve(case_01).errors)


def test_detects_solution_disagreeing_with_truth(case_01: dict[str, Any]) -> None:
    case_01["solution_locks"]["time_window_id"] = "22:40_22:45"
    assert any("disagrees with clue_matrix.truth.TIME" in e for e in solve(case_01).errors)


def test_detects_dangling_references(case_01: dict[str, Any]) -> None:
    case_01["echo_props"][0]["room_id"] = "room_999"
    case_01["clue_matrix"]["critical_props"].append("ghost_prop")
    errors: list[str] = solve(case_01).errors
    assert any("unknown room room_999" in e for e in errors)
    assert any("ghost_prop" in e for e in errors)


def test_detects_lock_wired_to_shorted_switch(case_01: dict[str, Any]) -> None:
    next(l for l in case_01["locks"] if l["lock_id"] == "DOOR_302_MAG")["powered_by_switch"] = "SW-B"
    assert any("unopenable" in e for e in solve(case_01).errors)


def test_detects_underivable_pin(case_01: dict[str, Any]) -> None:
    next(l for l in case_01["locks"] if l["type"] == "PIN")["expected_pin"] = "9999"
    assert any("not derivable" in e for e in solve(case_01).errors)


# --- Procedural daily seeds -----------------------------------------------------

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
