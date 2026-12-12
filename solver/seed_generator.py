"""Backward Constraint Graph Generation for procedural daily cases.

``generate_manifest("YYYY-MM-DD")`` is deterministic: the same seed always yields the
same manifest.  Generation runs *backward* from the answer:

1. Fix the solution (culprit + true value on every axis).
2. Give every innocent two primary axes on which they provably differ.
3. Emit the clues that expose those differences: one from a DESK record (cannot be
   missed) and one from a non-critical ECHO prop (can be missed safely).
4. Layer forgeries on top: a false alibi for the culprit (void once a critical prop
   is found) and a frame against one innocent (void once a non-critical prop is
   found, and harmless if it is not, because the record-backed exclusion stands).

All flavour strings come from ``cases/generator/pools.json``.
"""

from __future__ import annotations

import json
import random
import sys
from datetime import date
from pathlib import Path
from typing import Any

from solver.clue_matrix_solver import AXES, TRAIT_FOR_AXIS

Manifest = dict[str, Any]
POOLS_PATH: Path = Path(__file__).resolve().parents[1] / "cases" / "generator" / "pools.json"
PRIMARY_AXES: tuple[str, ...] = AXES[:3]
POOL_FOR_AXIS: dict[str, str] = {
    "ACCESS_VECTOR": "vectors",
    "PHYSICAL_TRACE": "traces",
    "MOTIVE": "motives",
}
SUSPECT_COUNT: int = 4
OPTION_COUNT: int = 4


def load_pools() -> Manifest:
    with open(POOLS_PATH, encoding="utf-8") as handle:
        pools: Manifest = json.load(handle)
    return pools


def _window(start_min: int, duration_min: int) -> str:
    end_min: int = start_min + duration_min
    return f"{start_min // 60:02d}:{start_min % 60:02d}-{end_min // 60:02d}:{end_min % 60:02d}"


def generate_manifest(seed: str) -> Manifest:
    """Build a solvable case manifest for ``seed`` (strict ``YYYY-MM-DD``)."""
    day: date = date.fromisoformat(seed)
    if day.isoformat() != seed:
        raise ValueError(f"seed must be YYYY-MM-DD, got {seed!r}")
    rng = random.Random(f"dead-drop-bureau:{seed}")
    pools: Manifest = load_pools()
    text: dict[str, str] = pools["text"]
    axis_labels: dict[str, str] = pools["axis_labels"]

    # --- 1. The answer -------------------------------------------------------
    firsts: list[str] = rng.sample(pools["first_names"], SUSPECT_COUNT)
    lasts: list[str] = rng.sample(pools["surnames"], SUSPECT_COUNT)
    roles: list[str] = rng.sample(pools["roles"], SUSPECT_COUNT)
    names: dict[str, str] = {f"{f}_{l}".lower(): f"{f} {l}" for f, l in zip(firsts, lasts)}
    suspect_ids: list[str] = list(names)
    culprit: str = rng.choice(suspect_ids)

    options: dict[str, list[dict[str, str]]] = {}
    truth: dict[str, str] = {}
    slots: list[int] = rng.sample(range(21 * 60, 23 * 60 + 30, 20), OPTION_COUNT)
    windows: list[str] = [_window(slot, rng.randrange(6, 16)) for slot in slots]
    truth["TIME"] = windows[0]
    options["TIME"] = [{"id": w, "label": w.replace("-", " - ")} for w in sorted(windows)]
    for axis, pool_name in POOL_FOR_AXIS.items():
        picks: list[dict[str, str]] = rng.sample(pools[pool_name], OPTION_COUNT)
        truth[axis] = picks[0]["id"]
        options[axis] = sorted(picks, key=lambda option: option["id"])

    # --- 2. Traits, worked backward from the answer --------------------------
    def miss_value(axis: str, suspect_id: str) -> str:
        if axis == "TIME":
            return f"elsewhere_{suspect_id}"
        return rng.choice([o["id"] for o in options[axis] if o["id"] != truth[axis]])

    proof_axes: dict[str, tuple[str, str]] = {}
    suspects: list[Manifest] = []
    for index, suspect_id in enumerate(suspect_ids):
        traits: Manifest = {}
        if suspect_id != culprit:
            record_axis, prop_axis = rng.sample(PRIMARY_AXES, 2)
            proof_axes[suspect_id] = (record_axis, prop_axis)
        for axis in AXES:
            misses: bool = suspect_id != culprit and (
                axis in proof_axes[suspect_id] or rng.random() < 0.5
            )
            traits[TRAIT_FOR_AXIS[axis]] = {
                "value": miss_value(axis, suspect_id) if misses else truth[axis],
                "note": text["trait_miss" if misses else "trait_fit"].format(
                    axis_label=axis_labels[axis]
                ),
            }
        suspects.append(
            {
                "id": suspect_id,
                "full_name": names[suspect_id],
                "role": roles[index],
                "paper_alibi": text["paper_alibi"].format(name=names[suspect_id]),
                "traits": traits,
            }
        )

    # --- World dressing ------------------------------------------------------
    room_names: list[str] = rng.sample(pools["rooms"], 5)
    rooms: list[Manifest] = [
        {"room_id": f"ROOM_{i + 1}", "display_name": name} for i, name in enumerate(room_names)
    ]
    props: list[Manifest] = []
    records: list[Manifest] = []
    clues: list[Manifest] = []
    critical_props: list[str] = []
    nouns: list[str] = list(pools["prop_nouns"])
    rng.shuffle(nouns)

    def add_prop(axis: str, critical: bool) -> str:
        prop_id: str = f"PROP_{len(props) + 1:02d}"
        room: Manifest = rng.choice(rooms)
        noun: str = nouns[len(props) % len(nouns)]
        rf_freq: float | None = round(rng.uniform(26.0, 470.0), 3) if rng.random() < 0.2 else None
        props.append(
            {
                "prop_id": prop_id,
                "room_id": room["room_id"],
                "display_name": noun,
                "surface_description": text["prop_surface"].format(
                    noun=noun.lower(), room=room["display_name"]
                ),
                "uv_hidden_text": (
                    text["prop_uv"].format(axis_label=axis_labels[axis])
                    if rng.random() < 0.4
                    else None
                ),
                "rf_signal_freq": rf_freq,
                "rf_hidden_text": text["prop_rf"].format(axis_label=axis_labels[axis]) if rf_freq else None,
                "faxable_asset_id": f"FAX_{prop_id}" if critical else None,
                "milestone_tag": f"MILESTONE_{prop_id}" if critical else None,
            }
        )
        if critical:
            critical_props.append(prop_id)
        return prop_id

    def add_record(title: str, body: str, forged: bool, keywords: list[str]) -> str:
        doc_id: str = f"DOC_{len(records) + 1:02d}"
        minute: int = rng.randrange(18 * 60, 24 * 60)
        records.append(
            {
                "doc_id": doc_id,
                "app_target": rng.choice(["QUERY", "TIMELINE", "CAD"]),
                "title": title,
                "keywords": sorted({k.lower() for k in keywords}),
                "timestamp_sort": f"{seed}T{minute // 60:02d}:{minute % 60:02d}",
                "body_markdown": body,
                "is_forged": forged,
            }
        )
        return doc_id

    def add_clue(source_type: str, source_id: str, asserts: list[Manifest], refuted_by: list[str] | None = None) -> None:
        clue: Manifest = {
            "clue_id": f"CLUE_{len(clues) + 1:02d}",
            "source_type": source_type,
            "source_id": source_id,
            "asserts": asserts,
        }
        if refuted_by:
            clue["refuted_by_props"] = refuted_by
        clues.append(clue)

    def cell(kind: str, axis: str, suspect_id: str) -> Manifest:
        return {"kind": kind, "axis": axis, "suspect_id": suspect_id}

    # --- 3. Genuine clues ----------------------------------------------------
    for axis in AXES:
        fmt: dict[str, str] = {"axis": axis, "axis_label": axis_labels[axis]}
        doc_id: str = add_record(
            text["establish_title"].format(**fmt), text["establish_body"].format(**fmt), False, [axis, "finding"]
        )
        add_clue("RECORD", doc_id, [{"kind": "ESTABLISH", "axis": axis}])
    anchor_axis: str = rng.choice(AXES)
    add_clue(
        "PROP",
        add_prop(anchor_axis, critical=True),
        [{"kind": "ESTABLISH", "axis": anchor_axis}, cell("IMPLICATE", anchor_axis, culprit)],
    )
    for suspect_id, (record_axis, prop_axis) in proof_axes.items():
        fmt = {"name": names[suspect_id], "axis_label": axis_labels[record_axis]}
        doc_id = add_record(
            text["exclude_title"].format(**fmt),
            text["exclude_body"].format(**fmt),
            False,
            [names[suspect_id].split()[1], record_axis],
        )
        add_clue("RECORD", doc_id, [cell("EXCLUDE", record_axis, suspect_id)])
        add_clue("PROP", add_prop(prop_axis, critical=False), [cell("EXCLUDE", prop_axis, suspect_id)])

    # --- 4. Forgeries --------------------------------------------------------
    alibi_axis: str = rng.choice(PRIMARY_AXES)
    fmt = {"name": names[culprit], "axis_label": axis_labels[alibi_axis]}
    doc_id = add_record(
        text["forged_alibi_title"].format(**fmt),
        text["forged_alibi_body"].format(**fmt),
        True,
        [names[culprit].split()[1], "statement"],
    )
    alibi_breaker: str = add_prop(alibi_axis, critical=True)
    add_clue("PROP", alibi_breaker, [cell("IMPLICATE", alibi_axis, culprit)])
    add_clue("RECORD", doc_id, [cell("EXCLUDE", alibi_axis, culprit)], [alibi_breaker])

    framed: str = rng.choice(sorted(proof_axes))
    frame_axis: str = proof_axes[framed][1]
    fmt = {"name": names[framed], "axis_label": axis_labels[frame_axis]}
    doc_id = add_record(
        text["forged_frame_title"].format(**fmt),
        text["forged_frame_body"].format(**fmt),
        True,
        [names[framed].split()[1], "extract"],
    )
    frame_breaker: str = add_prop(frame_axis, critical=False)
    add_clue("PROP", frame_breaker, [cell("EXCLUDE", frame_axis, framed)])
    add_clue("RECORD", doc_id, [cell("IMPLICATE", frame_axis, framed)], [frame_breaker])

    # --- Locks and the breaker panel -----------------------------------------
    pin: str = f"{rng.randrange(10000):04d}"
    pin_doc: str = add_record(text["pin_title"], text["pin_body"].format(pin=pin), False, ["circular", "keypad"])
    amps: list[int] = [rng.choice([5, 10, 15, 20]) for _ in range(4)]
    shorted_index: int = rng.randrange(1, 4)
    switches: list[Manifest] = [
        {
            "id": f"SW-{chr(ord('A') + i)}",
            "label_desk_only": text[
                "switch_label_shorted" if i == shorted_index else "switch_label"
            ].format(index=i + 1),
            "amps": amp,
            "powers_targets": ["DOOR_MAG"] if i == 0 else [f"CIRCUIT_{i + 1}"],
            "shorted": i == shorted_index,
        }
        for i, amp in enumerate(amps)
    ]
    panel_id: str = f"P-{rng.randrange(10, 100)}"
    locks: list[Manifest] = [
        {"lock_id": "DOOR_MAG", "type": "MAG_BREAKER", "expected_pin": None, "powered_by_switch": "SW-A", "room_id": rooms[1]["room_id"]},
        {"lock_id": "CABINET_PIN", "type": "PIN", "expected_pin": pin, "powered_by_switch": None, "room_id": rooms[2]["room_id"], "pin_source_doc_id": pin_doc},
        {"lock_id": "DOOR_OVERRIDE", "type": "DESK_OVERRIDE", "expected_pin": None, "powered_by_switch": None, "room_id": rooms[3]["room_id"]},
    ]

    people: list[dict[str, str]] = [{"id": s, "label": names[s]} for s in suspect_ids]
    return {
        "meta": {
            "case_id": f"seed_{seed}",
            "title": text["title"].format(date=seed),
            "date_str": seed,
            "sweep_timer_sec": 2400,
            "max_fax_charges": 3,
        },
        "rooms": rooms,
        "suspects": suspects,
        "electrical_panels": [
            {
                "panel_id": panel_id,
                "room_id": rooms[0]["room_id"],
                "max_amps": max(amps) + min(amps),
                "penalty_sec": 300,
                "switches": switches,
            }
        ],
        "locks": locks,
        "echo_props": props,
        "desk_records": records,
        "clue_matrix": {
            "truth": truth,
            "primary_axes": list(PRIMARY_AXES),
            "critical_props": critical_props,
            "clues": clues,
        },
        "solution_locks": {
            "culprit_id": culprit,
            "accomplice_id": "none",
            "time_window_id": truth["TIME"],
            "method_vector_id": truth["ACCESS_VECTOR"],
            "motive_id": truth["MOTIVE"],
            "options": {
                "culprit": people,
                "accomplice": [{"id": "none", "label": text["none_label"]}] + people,
                "time_window": options["TIME"],
                "method_vector": options["ACCESS_VECTOR"],
                "motive": options["MOTIVE"],
            },
        },
    }


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python3 -m solver.seed_generator YYYY-MM-DD", file=sys.stderr)
        return 2
    json.dump(generate_manifest(argv[0]), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
