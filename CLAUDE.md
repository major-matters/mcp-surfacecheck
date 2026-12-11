# CLAUDE.md — Dead Drop Bureau Engineering Contract & Sprint 1 Brief

> Sections marked **[inferred]** were blank in the original brief (the folder tree in §3 and the
> wire envelope in §4 were lost in transit) and were filled in during Sprint 1. Correct them here
> if they differ from the intended design.

## 1. Project Overview & Target Stack

- **Game concept:** Two players solve 1994 intelligence mysteries over voice chat without ever
  seeing each other's screens.
- **Player 1 (`Echo` — The Field Agent):** First-person lo-fi 3D investigator exploring dark,
  locked crime scenes (Steam PC: Windows/macOS/Linux/Steam Deck).
- **Player 2 (`Desk` — The Archivist):** 2D retro 1994 CRT workstation operator
  (`BUREAU-OS v4.2`) searching records, blueprints, switchboard logs, and filing the final
  indictment (Steam PC Friend Pass + iOS/Android/Web companion client).
- **Primary engine:** Godot 4.3+ (Forward+ / Compatibility renderer for mobile & web exports,
  typed GDScript 2.0).
- **Networking relay:** Lightweight WebSocket JSON state-sync server (Cloudflare Workers +
  Durable Objects in `/relay/`, plus a local localhost WebSocket server for offline/LAN dev).
- **Verification & tooling:** Python 3.11+ (`pytest`) for offline case JSON schema validation and
  Procedural Clue Matrix constraint solving.

## 2. Non-Negotiable Architectural Rules

1. **Strict client isolation (`Echo` vs. `Desk`).**
   `/client_echo/` (3D nodes, shaders, FPS controller, diegetic tools) and `/client_desk/`
   (2D `Control` CRT OS, window manager, query parser) MUST NEVER import, reference, or
   instantiate scenes or scripts from one another. All cross-player state changes travel
   exclusively through `/shared/protocol/` using validated JSON event payloads.
2. **100% data-driven mysteries (zero hardcoded case logic).**
   Never hardcode suspect names, PIN codes, breaker amperages, room names, or dialogue strings
   inside `.gd` scripts. Both clients load all case facts from `/cases/<case_id>/manifest.json`,
   filtered by role permissions via `RoleView`: `Desk` cannot inspect raw 3D coordinates, and
   `Echo` never receives database records in memory if avoidable. `clue_matrix` and
   `solution_locks` answers are solver/verdict data and ship to neither client view.
3. **Plain-text & CLI testability.**
   Keep `.tscn` and `.tres` files clean and modular (one component per scene) to avoid merge
   conflicts across `git worktree` branches. Every modification to `/cases/` or `/tools/solver/`
   must pass `pytest tests/` before completion. Every modification to GDScript must pass the
   headless check `godot --headless --check-only` (if `godot` is in `PATH`).
4. **Strict static typing.**
   Write all GDScript with explicit static types (`var pin_code: String = ""`,
   `func toggle_switch(id: String) -> bool:`). `debug/gdscript/warnings/untyped_declaration`
   is set to error in `project.godot`.

## 3. Target Repository Directory Structure **[inferred]**

```
project.godot
client_echo/                  # ECHO only: 3D scenes, FPS controller, tools, shaders
client_desk/                  # DESK only: BUREAU-OS Control scenes, apps, CRT shader
shared/protocol/              # EventTypes.gd, ProtocolEvents.gd, NetworkRelayClient.gd,
                              # CaseStateStore.gd, RoleView.gd — the only shared code
cases/
  schema/case_manifest.schema.json
  case_01_embassy_blackout/manifest.json
  generator/pools.json        # flavour pools for procedural seeds
relay/
  local_dev_relay.py          # localhost relay (Python websockets)
  (worker/)                   # Cloudflare Workers + Durable Objects relay — later sprint
tools/solver/
  constraint_solver.py
  seed_generator.py
tests/                        # pytest
scripts/                      # launch_dual_test.sh / .bat
```

## 4. Shared Network Event Protocol (`/shared/protocol/`)

Keep networking dead-simple and deterministic. There is no real-time 3D transform replication:
Desk never sees Echo's avatar moving — only discrete electrical/alarm/fax telemetry.

### Core wire packet envelope **[inferred]**

```json
{
  "v": 1,
  "type": "BREAKER_STATE_CHANGED",
  "room": "TEST01",
  "sender": "ECHO",
  "seq": 12,
  "ts_ms": 784851480000,
  "payload": {}
}
```

- Clients send `{ "type", "payload" }`. The relay stamps `v`, `room`, `sender`
  (`ECHO` | `DESK` | `RELAY`), a per-room monotonic `seq`, and `ts_ms`; client-supplied values
  for those fields are overwritten.
- The relay broadcasts each accepted packet to **both** peers, sender included. Clients apply
  state on receipt, in `seq` order, so both sides see one canonical event order.
- Join: `ws://<host>:8765/?room=<6 chars A-Z0-9>&role=ECHO|DESK`.
- Relay-only event types (clients must ignore unknown types, so these are additive):
  `PEER_DISCONNECTED { "role" }`, `PACKET_REJECTED { "reason" }`.

### Required event types (`EventTypes.gd`)

1. `SESSION_READY` — both `ECHO` and `DESK` connected; starts the synchronized
   `sweep_timer_sec` (default `2400` s = 40:00). Relay payload:
   `{ "sweep_timer_sec": 2400, "started_at_ms": 0, "resumed": false }`.
2. `TIMER_PENALTY` — triggered by `ECHO` tripping an overload/alarm
   (`{ "deduct_sec": 300, "reason": "PANEL_E31_OVERLOAD_35A" }`).
3. `BREAKER_STATE_CHANGED` — syncs electrical panels
   (`{ "panel_id": "E-31", "active_switches": ["SW-A", "SW-C"], "total_amps": 25, "tripped": false }`).
4. `REMOTE_OVERRIDE_TRIGGERED` — sent by `DESK` on a valid terminal override
   (`{ "target_lock_id": "DOOR_302_MAG", "unlocked": true }`).
5. `FAX_TRANSMITTED` — sent by `ECHO` using the Polaroid Fax-Scanner
   (`{ "charges_remaining": 2, "prop_id": "SHREDDED_FICHE_302", "image_b64_1bit": "<64x64_or_256x256_1bit_png>" }`).
6. `INDICTMENT_DRAFT_UPDATED` — live-syncs dropdown selections in `INDICTMENT.EXE`
   (`{ "culprit": "elena_rostova", "accomplice": "none", "window": "22:10-22:18", "vector": "dumbwaiter_cyanide", "motive": "vistula_export_fraud", "echo_confirmed": false, "desk_confirmed": true }`).
7. `CASE_COMPLETED` — fires when both `echo_confirmed` and `desk_confirmed` are `true`; returns
   verdict + milestone timestamps for the Declassified Replay screen.

## 5. Case Manifest Schema (`/cases/schema/case_manifest.schema.json`)

JSON Schema Draft 2020-12. Every `manifest.json` must contain:

- `meta`: `case_id`, `title`, `date_str` (`"1994-11-14"`), `sweep_timer_sec` (`2400`),
  `max_fax_charges` (`3`).
- `suspects[]`: `id`, `full_name`, `role`, `paper_alibi`, `traits` (`clearance`,
  `physical_trace`, `financial_hook`, `time_anchor`). Each trait is `{ "value", "note" }`:
  `value` is a machine token the solver compares to the truth, `note` is narrative.
- `electrical_panels[]`: `panel_id`, `max_amps`, `penalty_sec`, `switches[]` (`id`,
  `label_desk_only`, `amps`, `powers_targets[]`, `shorted: bool`).
- `locks[]`: `lock_id`, `type` (`PIN` | `MAG_BREAKER` | `DESK_OVERRIDE`), `expected_pin`,
  `powered_by_switch` (+ optional `room_id`, `pin_source_doc_id`).
- `echo_props[]`: `prop_id`, `room_id`, `display_name`, `surface_description`,
  `uv_hidden_text` (nullable), `rf_signal_freq` (nullable, MHz), `faxable_asset_id` (nullable),
  `milestone_tag` (nullable).
- `desk_records[]`: `doc_id`, `app_target` (`QUERY` | `CAD` | `TIMELINE`), `title`,
  `keywords[]`, `timestamp_sort` (nullable), `body_markdown`, `is_forged: bool`.
- `solution_locks`: exact ids for the 5-part indictment (`culprit_id`, `accomplice_id`,
  `time_window_id`, `method_vector_id`, `motive_id`) + `options` (distractors per dropdown).

Added in Sprint 1 (required by the solver): `rooms[]` (`room_id`, `display_name`), optional
`victim`, and `clue_matrix` (`truth` per axis, `primary_axes`, `critical_props`, `clues[]`).
See the docstring in `tools/solver/constraint_solver.py` for the deduction model.

## 6. Ordered Execution Plan (Sprint 1 Milestones)

Execute in order. **Pause and report test output after Milestone 2 and Milestone 4.**

### Milestone 1 — Repo scaffolding, local relay & schema validation  ✅
1. Initialize the Godot 4 project structure (`project.godot`, folders, `.gitignore`).
2. Create `/cases/schema/case_manifest.schema.json`.
3. Encode Case 1 (`case_01_embassy_blackout/manifest.json`) with the complete Embassy Blackout
   puzzle chain: Panel `E-31` (30 A limit: `SW-A` 15 A corridor, `SW-B` 20 A shorted vault,
   `SW-C` 10 A comms/phones, `SW-D` 15 A chandelier); Copy Room 304 dumbwaiter PIN (`0107`,
   tied to Warsaw Tariff Circular #19 in `QUERY.EXE`); Haldane's 22:45 unplugged UV Tipp-Ex
   wall clock vs. 22:18 pacemaker pager telemetry; all 4 suspects (Elena Rostova, Marcus Vance,
   Dr. Tomas Lindqvist, Klara Novak), including Klara's RF-detectable motorized checkpoint
   timer, Marcus unconscious in the acoustic booth, and Elena's Dictaphone rigged to the London
   Automated Weather/Speaking Clock line (`+44-171-555-0192`) + Vistula Holdings shredded
   microfiche fax.
4. Write `/relay/local_dev_relay.py` (Python `websockets`) supporting 6-digit room codes and
   broadcast relay between 2 local clients, plus `tests/test_case_schema.py`.

### Milestone 2 — Python constraint solver & Procedural Clue Matrix  ✅
1. `/tools/solver/constraint_solver.py`: models suspect elimination across the 4 orthogonal
   trait axes (Time, Access Vector, Physical Trace, Motive), accounting for `is_forged` records
   contradicted by physical `echo_props`. Asserts `valid_solutions == 1` and verifies
   "70% Partial Clue Safety" (no innocent suspect matches all 3 primary locks if 1 non-critical
   prop is missed).
2. `/tools/solver/seed_generator.py`: Backward Constraint Graph Generation (`SEED: YYYY-MM-DD`).
3. `pytest tests/` across Case 1 and 1,000 generated seeds; 100% pass rate.

### Milestone 3 — Shared protocol & `BUREAU-OS v4.2` (`client_desk`)
1. Implement `NetworkRelayClient.gd`, `CaseStateStore.gd`, and `ProtocolEvents.gd`.
2. Build `client_desk` with Godot `Control` nodes that scale cleanly across 16:9 PC monitors and
   4:3 / 16:10 touch tablets:
   - Retro phosphor CRT aesthetic (amber `#FFB000` / green `#33FF66` toggle, subtle scanline
     shader, zero modern flat UI).
   - Working `QUERY.EXE` (case-insensitive substring & multi-keyword `AND` search across
     `desk_records`).
   - Working `CAD-VIEW` rendering the Room 301–305 schematic + Panel `E-31` live amperage
     readout synced via WebSocket.
   - Working `TIMELINE.LOG`, `FAX-INBOX`, and `INDICTMENT.EXE` (dual-confirmation lock-in +
     Declassified Replay summary screen).

### Milestone 4 — `Echo` graybox vertical slice (`client_echo`) & dual-window test
1. First-person graybox of the Consulate 3rd floor (Vestibule, Corridor, 301 Security,
   302 Elena, 303 Comms, 304 Copy Room, 305 Haldane Vault).
2. The 4 core Field Agent tools (`1`: Flashlight / `F`: toggle UV mode, `2`: RF Signal Sniffer
   with proximity audio pitch, `3`: Polaroid Fax-Scanner capturing a viewport render quantized
   to a 1-bit Bayer-dithered PNG, `E`: raycast interact / keypad UI).
3. Developer launch script (`scripts/launch_dual_test.sh` or `.bat`) that starts
   `local_dev_relay.py` and spawns two side-by-side Godot windows (`--role=ECHO --room=TEST01`
   and `--role=DESK --room=TEST01`) for single-developer end-to-end testing.

## 7. Coding Conventions & Quality Guardrails

- **UI responsiveness (`client_desk`):** every interactive button or window drag handle in
  `BUREAU-OS` has a minimum hit target of 44x44 px (touch and mouse).
- **Shader simplicity:** target stable 60 FPS on integrated laptops and mobile GPUs; keep
  post-processing single-pass (Bayer matrix dithering + phosphor tint).
- **Error handling:** malformed WebSocket packets must never crash either client — log via
  `push_warning()` and ignore unknown event types.
- **Definition of done per task:** code compiles cleanly in the headless Godot check, `pytest`
  passes with zero warnings, and no hardcoded case strings exist outside `/cases/`.

## Commands

```bash
pip install -r requirements-dev.txt
pytest tests/                                             # warnings are errors (pytest.ini)
python tools/solver/constraint_solver.py cases/*/manifest.json
python -m tools.solver.seed_generator 1994-11-14          # print a generated manifest
python relay/local_dev_relay.py --port 8765
```
