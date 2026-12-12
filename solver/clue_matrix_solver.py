"""Offline constraint solver for Dead Drop Bureau case manifests.

Model
-----
A crime has one true value on each of four orthogonal axes (TIME, ACCESS_VECTOR,
PHYSICAL_TRACE, MOTIVE), stored in ``clue_matrix.truth``.  Each suspect carries one
trait token per axis; a suspect *fits* an axis when the token equals the truth.

Clues assert things about (suspect, axis) cells:

* ``EXCLUDE``   - the suspect cannot fit this axis (an alibi, no access, ...).
* ``IMPLICATE`` - the suspect fits this axis; it also contests any EXCLUDE on the
  same cell, so the player cannot eliminate on conflicting paper.
* ``ESTABLISH`` - the clue reveals the true value of the axis itself.

Clues come from DESK records (always available) or ECHO props (may be missed).
Records flagged ``is_forged`` may assert anything; they stand until ECHO finds any
prop listed in ``refuted_by_props``.  Genuine sources must be truthful.

A suspect is a *candidate* on a set of axes when no cell on those axes is excluded.

Checks
------
1. Referential integrity of every id in the manifest.
2. Exactly one suspect fits all four axes in ground truth, and it is the culprit
   named in ``solution_locks`` (whose answers must equal the truth).
3. With every prop found, the candidates are exactly the culprit
   (``valid_solutions == 1``) and every axis is established by a genuine clue.
4. Partial clue safety: for each single missed non-critical prop, the culprit is
   still a candidate on the three primary axes and no innocent is.
5. Robustness: across single misses of *any* prop, at least 70% of scenarios still
   resolve to the culprit alone.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

AXES: tuple[str, ...] = ("TIME", "ACCESS_VECTOR", "PHYSICAL_TRACE", "MOTIVE")
TRAIT_FOR_AXIS: dict[str, str] = {
    "TIME": "time_anchor",
    "ACCESS_VECTOR": "clearance",
    "PHYSICAL_TRACE": "physical_trace",
    "MOTIVE": "financial_hook",
}
SOLUTION_KEY_FOR_AXIS: dict[str, str] = {
    "TIME": "time_window_id",
    "ACCESS_VECTOR": "method_vector_id",
    "MOTIVE": "motive_id",
}
OPTION_LIST_FOR_SOLUTION_KEY: dict[str, str] = {
    "culprit_id": "culprit",
    "accomplice_id": "accomplice",
    "time_window_id": "time_window",
    "method_vector_id": "method_vector",
    "motive_id": "motive",
}
SAFETY_THRESHOLD: float = 0.70
GATE_SEED_COUNT: int = 1000
REPO_ROOT: Path = Path(__file__).resolve().parents[1]

Manifest = dict[str, Any]


@dataclass
class SolverReport:
    case_id: str
    errors: list[str] = field(default_factory=list)
    ground_truth_solutions: list[str] = field(default_factory=list)
    valid_solutions: list[str] = field(default_factory=list)
    unsafe_noncritical_props: list[str] = field(default_factory=list)
    safety_ratio: float = 0.0

    @property
    def ok(self) -> bool:
        return not self.errors


def load_manifest(path: str | Path) -> Manifest:
    with open(path, encoding="utf-8") as handle:
        data: Manifest = json.load(handle)
    return data


def _duplicates(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    dupes: list[str] = []
    for value in values:
        if value in seen and value not in dupes:
            dupes.append(value)
        seen.add(value)
    return dupes


def _digits(text: str) -> str:
    """Drop date/phone separators so a PIN written as 01/07 still counts as derivable."""
    return "".join(ch for ch in text if ch not in "/.- ")


def fits_axis(suspect: Manifest, axis: str, truth: dict[str, str]) -> bool:
    value: str = suspect["traits"][TRAIT_FOR_AXIS[axis]]["value"]
    return value == truth[axis]


def standing_clues(manifest: Manifest, missed_props: frozenset[str]) -> list[Manifest]:
    """Clues the players can rely on when ``missed_props`` were never found."""
    forged: set[str] = {r["doc_id"] for r in manifest["desk_records"] if r["is_forged"]}
    result: list[Manifest] = []
    for clue in manifest["clue_matrix"]["clues"]:
        source: str = clue["source_id"]
        if clue["source_type"] == "PROP":
            if source not in missed_props:
                result.append(clue)
        elif source in forged:
            refuters: list[str] = clue.get("refuted_by_props", [])
            if all(prop in missed_props for prop in refuters):
                result.append(clue)
        else:
            result.append(clue)
    return result


def candidates(
    manifest: Manifest,
    missed_props: frozenset[str] = frozenset(),
    axes: Iterable[str] = AXES,
) -> list[str]:
    """Suspects not eliminated on any of ``axes`` given the standing clues."""
    excluded: set[tuple[str, str]] = set()
    implicated: set[tuple[str, str]] = set()
    for clue in standing_clues(manifest, missed_props):
        for assertion in clue["asserts"]:
            if assertion["kind"] == "ESTABLISH":
                continue
            cell: tuple[str, str] = (assertion["suspect_id"], assertion["axis"])
            (excluded if assertion["kind"] == "EXCLUDE" else implicated).add(cell)
    eliminated: set[tuple[str, str]] = excluded - implicated
    axis_list: list[str] = list(axes)
    return [
        s["id"]
        for s in manifest["suspects"]
        if not any((s["id"], axis) in eliminated for axis in axis_list)
    ]


def _check_references(manifest: Manifest, errors: list[str]) -> None:
    rooms: set[str] = {r["room_id"] for r in manifest["rooms"]}
    suspects: list[str] = [s["id"] for s in manifest["suspects"]]
    props: list[str] = [p["prop_id"] for p in manifest["echo_props"]]
    docs: list[str] = [r["doc_id"] for r in manifest["desk_records"]]
    forged: set[str] = {r["doc_id"] for r in manifest["desk_records"] if r["is_forged"]}
    switches: dict[str, Manifest] = {}
    panels: dict[str, Manifest] = {}
    switch_ids: list[str] = []
    for panel in manifest["electrical_panels"]:
        for switch in panel["switches"]:
            switch_ids.append(switch["id"])
            switches[switch["id"]] = switch
            panels[switch["id"]] = panel
    locks: list[str] = [lock["lock_id"] for lock in manifest["locks"]]
    clue_ids: list[str] = [c["clue_id"] for c in manifest["clue_matrix"]["clues"]]

    for label, ids in (
        ("room", [r["room_id"] for r in manifest["rooms"]]),
        ("suspect", suspects),
        ("prop", props),
        ("record", docs),
        ("switch", switch_ids),
        ("lock", locks),
        ("clue", clue_ids),
        ("panel", [p["panel_id"] for p in manifest["electrical_panels"]]),
    ):
        for dupe in _duplicates(ids):
            errors.append(f"duplicate {label} id: {dupe}")

    victim: Manifest | None = manifest.get("victim")
    if victim is not None and victim["found_room_id"] not in rooms:
        errors.append(f"victim.found_room_id unknown room: {victim['found_room_id']}")
    for prop in manifest["echo_props"]:
        if prop["room_id"] not in rooms:
            errors.append(f"prop {prop['prop_id']} in unknown room {prop['room_id']}")
    for panel in manifest["electrical_panels"]:
        if "room_id" in panel and panel["room_id"] not in rooms:
            errors.append(f"panel {panel['panel_id']} in unknown room {panel['room_id']}")
        if all(s["shorted"] or s["amps"] > panel["max_amps"] for s in panel["switches"]):
            errors.append(f"panel {panel['panel_id']} has no switch that can be safely energised")

    for lock in manifest["locks"]:
        lock_id: str = lock["lock_id"]
        if "room_id" in lock and lock["room_id"] not in rooms:
            errors.append(f"lock {lock_id} in unknown room {lock['room_id']}")
        if lock["powered_by_switch"] is not None:
            switch_id: str = lock["powered_by_switch"]
            if switch_id not in switches:
                errors.append(f"lock {lock_id} powered by unknown switch {switch_id}")
                continue
            switch = switches[switch_id]
            if switch["shorted"]:
                errors.append(f"lock {lock_id} is unopenable: switch {switch_id} is shorted")
            if switch["amps"] > panels[switch_id]["max_amps"]:
                errors.append(f"lock {lock_id} is unopenable: switch {switch_id} exceeds panel limit")
            if lock_id not in switch["powers_targets"]:
                errors.append(f"switch {switch_id} does not list lock {lock_id} in powers_targets")
        if lock["type"] == "PIN" and "pin_source_doc_id" in lock:
            source_doc: str = lock["pin_source_doc_id"]
            record = next((r for r in manifest["desk_records"] if r["doc_id"] == source_doc), None)
            if record is None:
                errors.append(f"lock {lock_id} pin_source_doc_id unknown: {source_doc}")
            elif record["is_forged"]:
                errors.append(f"lock {lock_id} PIN source {source_doc} is a forged record")
            elif lock["expected_pin"] not in _digits(record["body_markdown"]) and lock["expected_pin"] not in record["keywords"]:
                errors.append(f"lock {lock_id} PIN is not derivable from {source_doc}")

    matrix: Manifest = manifest["clue_matrix"]
    for prop_id in matrix["critical_props"]:
        if prop_id not in props:
            errors.append(f"critical_props references unknown prop {prop_id}")
    for clue in matrix["clues"]:
        clue_id: str = clue["clue_id"]
        source_pool: list[str] = props if clue["source_type"] == "PROP" else docs
        if clue["source_id"] not in source_pool:
            errors.append(f"clue {clue_id} references unknown {clue['source_type']} {clue['source_id']}")
        is_forged_source: bool = clue["source_type"] == "RECORD" and clue["source_id"] in forged
        refuters: list[str] = clue.get("refuted_by_props", [])
        if is_forged_source and not refuters:
            errors.append(f"clue {clue_id}: forged record {clue['source_id']} is not contradicted by any prop")
        if refuters and not is_forged_source:
            errors.append(f"clue {clue_id}: refuted_by_props is only valid on forged records")
        for prop_id in refuters:
            if prop_id not in props:
                errors.append(f"clue {clue_id} refuted by unknown prop {prop_id}")
        for assertion in clue["asserts"]:
            if "suspect_id" in assertion and assertion["suspect_id"] not in suspects:
                errors.append(f"clue {clue_id} references unknown suspect {assertion['suspect_id']}")
    clued_forged: set[str] = {
        c["source_id"] for c in matrix["clues"] if c["source_type"] == "RECORD"
    }
    for doc_id in sorted(forged - clued_forged):
        errors.append(f"forged record {doc_id} has no clue entry naming the prop that contradicts it")

    solution: Manifest = manifest["solution_locks"]
    for key, list_name in OPTION_LIST_FOR_SOLUTION_KEY.items():
        option_ids: list[str] = [o["id"] for o in solution["options"][list_name]]
        for dupe in _duplicates(option_ids):
            errors.append(f"duplicate option id in {list_name}: {dupe}")
        if solution[key] not in option_ids:
            errors.append(f"solution_locks.{key} '{solution[key]}' is not among its dropdown options")
    if solution["culprit_id"] not in suspects:
        errors.append(f"solution_locks.culprit_id unknown suspect {solution['culprit_id']}")
    if solution["accomplice_id"] == solution["culprit_id"]:
        errors.append("solution_locks.accomplice_id equals culprit_id")
    for axis, key in SOLUTION_KEY_FOR_AXIS.items():
        if solution[key] != matrix["truth"][axis]:
            errors.append(f"solution_locks.{key} disagrees with clue_matrix.truth.{axis}")


def solve(manifest: Manifest) -> SolverReport:
    report = SolverReport(case_id=manifest["meta"]["case_id"])
    errors: list[str] = report.errors
    _check_references(manifest, errors)
    if errors:
        return report

    matrix: Manifest = manifest["clue_matrix"]
    truth: dict[str, str] = matrix["truth"]
    culprit: str = manifest["solution_locks"]["culprit_id"]
    suspects: dict[str, Manifest] = {s["id"]: s for s in manifest["suspects"]}
    forged: set[str] = {r["doc_id"] for r in manifest["desk_records"] if r["is_forged"]}
    primary: list[str] = matrix["primary_axes"]

    # 2. Ground truth: exactly one suspect fits every axis.
    report.ground_truth_solutions = [
        sid for sid, s in suspects.items() if all(fits_axis(s, axis, truth) for axis in AXES)
    ]
    if report.ground_truth_solutions != [culprit]:
        errors.append(
            f"ground truth must fit exactly the culprit '{culprit}', got {report.ground_truth_solutions}"
        )

    # Genuine sources never lie.
    for clue in matrix["clues"]:
        if clue["source_type"] == "RECORD" and clue["source_id"] in forged:
            continue
        for assertion in clue["asserts"]:
            if assertion["kind"] == "ESTABLISH":
                continue
            fits: bool = fits_axis(suspects[assertion["suspect_id"]], assertion["axis"], truth)
            if fits == (assertion["kind"] == "EXCLUDE"):
                errors.append(
                    f"clue {clue['clue_id']}: genuine source makes a false {assertion['kind']} "
                    f"on {assertion['suspect_id']}/{assertion['axis']}"
                )

    # 3. Full evidence resolves to exactly one suspect, and each answer is deducible.
    report.valid_solutions = candidates(manifest)
    if report.valid_solutions != [culprit]:
        errors.append(f"valid_solutions must be exactly ['{culprit}'], got {report.valid_solutions}")
    established: set[str] = {
        a["axis"]
        for clue in standing_clues(manifest, frozenset())
        if not (clue["source_type"] == "RECORD" and clue["source_id"] in forged)
        for a in clue["asserts"]
        if a["kind"] == "ESTABLISH"
    }
    for axis in AXES:
        if axis not in established:
            errors.append(f"axis {axis} is never established by a genuine clue")

    # 4 + 5. Single-miss scenarios.
    critical: set[str] = set(matrix["critical_props"])
    all_props: list[str] = [p["prop_id"] for p in manifest["echo_props"]]
    resolved: int = 0
    for prop_id in all_props:
        missed: frozenset[str] = frozenset({prop_id})
        if candidates(manifest, missed) == [culprit]:
            resolved += 1
        if prop_id in critical:
            continue
        if candidates(manifest, missed, primary) != [culprit]:
            report.unsafe_noncritical_props.append(prop_id)
    report.safety_ratio = resolved / len(all_props)
    for prop_id in report.unsafe_noncritical_props:
        errors.append(
            f"partial clue safety violated: missing non-critical prop {prop_id} leaves "
            f"primary-lock candidates {candidates(manifest, frozenset({prop_id}), primary)}"
        )
    if report.safety_ratio < SAFETY_THRESHOLD:
        errors.append(
            f"safety ratio {report.safety_ratio:.2f} is below the {SAFETY_THRESHOLD:.2f} threshold"
        )
    return report


def main(argv: list[str]) -> int:
    exit_code: int = 0
    if not argv:
        # Verification gate: every campaign case plus 1,000 procedural daily seeds.
        from datetime import date, timedelta

        sys.path.insert(0, str(REPO_ROOT))
        from solver.seed_generator import generate_manifest

        argv = [str(p) for p in sorted((REPO_ROOT / "cases").glob("case_*/manifest.json"))]
        failed: list[str] = []
        for offset in range(GATE_SEED_COUNT):
            seed: str = (date(1994, 1, 1) + timedelta(days=offset)).isoformat()
            if not solve(generate_manifest(seed)).ok:
                failed.append(seed)
        print(f"[{'FAIL' if failed else 'OK'}] {GATE_SEED_COUNT - len(failed)}/{GATE_SEED_COUNT} procedural seeds resolve to exactly one culprit")
        for seed in failed[:10]:
            print(f"    - seed {seed} failed")
            exit_code = 1
    for path in argv:
        report: SolverReport = solve(load_manifest(path))
        status: str = "OK" if report.ok else "FAIL"
        print(
            f"[{status}] {report.case_id}: valid_solutions={len(report.valid_solutions)} "
            f"safety_ratio={report.safety_ratio:.2f}"
        )
        for error in report.errors:
            print(f"    - {error}")
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
