"""The solver must pass every handcrafted case and catch each class of broken case."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.conftest import CASE_MANIFESTS, load_json
from tools.solver.constraint_solver import SolverReport, candidates, solve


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
    report: SolverReport = solve(case_01)
    assert len(report.valid_solutions) == 2
    assert any("valid_solutions" in e for e in report.errors)


def test_detects_partial_clue_safety_violation(case_01: dict[str, Any]) -> None:
    # Klara is now cleared only by her locker, a non-critical prop.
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
