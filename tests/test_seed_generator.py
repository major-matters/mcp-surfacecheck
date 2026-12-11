"""Procedural seeds: deterministic, schema-valid, and uniquely solvable across 1,000 days."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from tools.solver.constraint_solver import solve
from tools.solver.seed_generator import generate_manifest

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
