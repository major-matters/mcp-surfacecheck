# CLAUDE.md — Dead Drop Bureau Master Engineering & Art Contract

You are the Lead Build Engineer for **Dead Drop Bureau**, a 1994 2-player asymmetric co-op
deduction game built in **Godot 4.3+** with cross-play WebSocket support
(`Steam PC <-> Mobile/Web`). `Echo` is a first-person lo-fi 3D field agent; `Desk` runs the 2D
CRT workstation `BUREAU-OS v4.2`. They never see each other's screens.

## 1. Non-Negotiable Architecture Rules

1. **Strict client isolation.** `client_echo/` and `client_desk/` MUST NEVER import or reference
   each other's scenes or nodes. All cross-role state flows through `shared/protocol_events.gd`
   (`BureauProtocol`) and `shared/relay_client.gd` (`RelayClient`). State is applied when an event
   comes back from the relay, not when it is sent.
2. **100% data-driven mysteries.** Never hardcode suspect names, PIN codes, phone numbers, or
   breaker amperage in `.gd` scripts. Load all mystery content through `CaseLoader`
   (`shared/case_loader.gd`) from `cases/<case_id>/manifest.json`. `CaseLoader` keeps the raw
   manifest private and hands out role views: DESK never gets trait tokens or `is_forged`, ECHO
   never gets records or switch labels, and nobody gets `clue_matrix` or the indictment answers.
3. **Mandatory verification gate.** Whenever you modify `cases/` or `solver/`, immediately run
   `python3 solver/clue_matrix_solver.py`. With no arguments it checks every campaign manifest and
   1,000 procedural seeds. All must resolve to exactly one culprit with zero dead-ends.
4. **Headless Godot validation.** Whenever you create or edit `.gd`, `.tscn`, or `.gdshader`
   files, run `make godot-smoke` (or `godot --headless --path . --quit`) if `godot` is on `PATH`.
5. **Strict static typing.** Every GDScript declaration carries an explicit type;
   `untyped_declaration` is an error in `project.godot`.

Conventions: `BUREAU-OS` hit targets at least 44x44 px; post-processing shaders single-pass;
malformed or unknown packets never crash a client (`push_warning()` and ignore); `pytest` runs
with warnings as errors.

## 2. Repository Map

- `project.godot` — Godot 4 project (`CaseLoader` and `RelayClient` autoloads, nearest-neighbour
  filtering). `[dead_drop_bureau]` holds `default_case` and `relay_url`.
- `cases/schema/case_manifest.schema.json` — JSON Schema (2020-12) every manifest must satisfy.
- `cases/case_01/manifest.json` — Case 1, "The Embassy Blackout". Spec: `docs/GDD_CASE_01_SPEC.md`.
- `cases/generator/pools.json` — flavour pools for procedural daily seeds.
- `solver/clue_matrix_solver.py` — deduction solver (see its docstring for the model).
  `solver/seed_generator.py` — Backward Constraint Graph generator (`SEED: YYYY-MM-DD`).
- `shared/` — `protocol_events.gd`, `case_loader.gd`, `relay_client.gd`, `boot_launcher.tscn`.
- `client_echo/scripts/echo_toolkit.gd` — flashlight/UV, RF sniffer, fax-scanner, breaker
  toggles, keypad.
- `client_desk/scripts/desk_os_controller.gd` — `QUERY.EXE` search, timeline, remote override,
  fax inbox, sweep timer, `INDICTMENT.EXE` dual confirmation and grading.
- `shaders/` — `psx_uv_evidence.gdshader`, `crt_phosphor.gdshader`.
- `art_pipeline/` — `asset_manifest.json` (13 seed-locked prompts) and
  `generate_ideogram_assets.py`. Raw downloads go to `art_pipeline/raw_cache/` (git-ignored);
  game-ready art is committed under `assets/generated/`.
- `relay/` — `local_dev_relay.py` (localhost) and `cloudflare_room_relay.js` + `wrangler.toml`
  (Cloudflare Worker + Durable Object). Both implement the same protocol.
- `tests/` — `test_cases.py`, `test_local_dev_relay.py`, `test_art_pipeline.py`,
  `godot/smoke_test.tscn`. `relay/cloudflare_room_relay.test.js` runs under `node --test`.
- `scripts/launch_dual_test.sh` — relay plus two Godot windows (ECHO and DESK) in one room.
- `.claude/commands/` — `/project:build-mvp`, `/project:generate-art`, `/project:new-case`.

## 3. Wire Protocol

Envelope: `{"v":1,"type":"...","room":"TEST01","sender":"ECHO|DESK|RELAY","seq":12,"ts_ms":0,"payload":{}}`.
Clients send `{type, payload}`; the relay stamps the rest and broadcasts to both peers, sender
included. Join with `?room=<6 chars A-Z0-9>&role=ECHO|DESK`; one seat per role.

| Type | Sender | Payload |
|---|---|---|
| `SESSION_READY` | RELAY | `sweep_timer_sec`, `started_at_ms`, `resumed` |
| `TIMER_PENALTY` | ECHO | `deduct_sec`, `reason` (e.g. `PANEL_E31_OVERLOAD_40A`) |
| `BREAKER_STATE_CHANGED` | ECHO | `panel_id`, `active_switches[]`, `total_amps`, `tripped` |
| `REMOTE_OVERRIDE_TRIGGERED` | DESK | `target_lock_id`, `unlocked` |
| `FAX_TRANSMITTED` | ECHO | `charges_remaining`, `prop_id`, `image_b64_1bit` |
| `INDICTMENT_DRAFT_UPDATED` | either | `culprit`, `accomplice`, `window`, `vector`, `motive`, `echo_confirmed`, `desk_confirmed` |
| `CASE_COMPLETED` | DESK | `solved`, `correct_count`, `total`, `selection`, `seconds_remaining` |
| `PEER_DISCONNECTED` | RELAY | `role` |
| `PACKET_REJECTED` | RELAY | `reason` (sender only) |

There is no real-time transform replication: Desk only receives discrete telemetry.

## 4. Ideogram Artwork Pipeline Rules (MCP & API v2)

- **Interactive MCP:** `claude mcp add --transport http ideogram https://mcp.ideogram.ai/mcp`
  (browser sign-in on first use).
- **Automated batch CLI:**
  1. Offline check: `python3 art_pipeline/generate_ideogram_assets.py --validate-only`
  2. Quote first (zero cost): `python3 art_pipeline/generate_ideogram_assets.py --dry-run`
  3. Generate and quantize: `python3 art_pipeline/generate_ideogram_assets.py`
- **API v2 guardrails (DO NOT VIOLATE):**
  - Only call `POST /v2/image/generate/ideogram-4-5` and `POST /v2/svg/generate/ideogram-vector-1`
    on `https://api.ideogram.ai`. Never use `/v1/` endpoints or the legacy `text_prompt` field.
  - `Api-Key` comes strictly from `os.environ["IDEOGRAM_API_KEY"]`. Never hardcode keys.
  - Download raw outputs immediately (URLs expire in 24h).
  - Never blind-retry a timed-out POST: there is no idempotency key, so it bills twice. The
    script's ledger blocks any asset whose POST outcome is unknown until a human runs
    `--force-repost <id>`. Async jobs are polled with `GET /v2/generations/{generation_id}`.
  - Keep `magic_prompt: "off"` on typographic props so exact clue strings (`"PANEL E-31"`,
    `"PASS VIS-09 // 14 NOV 94 // 22:04 EXIT SIDE"`, `"VISTULA HOLDINGS LTD"`) stay intact.
    `exact_text` is checked against the prompt, and for `diegetic` assets against the case manifest.
- **Checked against developer.ideogram.ai/v2 on 2026-12-12:** JSON bodies are accepted; raster
  fields are `prompt`, `seed`, `size`, `magic_prompt` (`auto`/`on`/`off`), `quality`, `async`;
  there is no `negative_prompt`. `size` must be a model preset (see the note in
  `asset_manifest.json`). SVG generation is always asynchronous. Quotes return `usd_micros` and
  `credit_millis`. Raster requests are sent with `async: true` so the `generation_id` is in the
  ledger before any waiting; a job is re-POSTed only when its polled `status` is `failed`.
- **In a cloud session** the key is injected by the network proxy, so run with
  `IDEOGRAM_API_KEY=proxy-injected`.

## 5. Ordered Build Queue

1. **Verify core logic — done.** `make verify` is the green baseline.
2. **Generate art pack.** Run `/project:generate-art` once `IDEOGRAM_API_KEY` or the Ideogram MCP
   is active, to populate `assets/generated/`.
3. **Build `BUREAU-OS v4.2`** (`client_desk/scenes/bureau_os.tscn`): wire `DeskOSController` to
   tabbed retro windows (`QUERY.EXE`, `CAD-VIEW` with Panel E-31 and floorplan, `TIMELINE.LOG`,
   `FAX-INBOX`, `INDICTMENT.EXE`), apply `shaders/crt_phosphor.gdshader` (amber `#FFB000` / green
   `#33FF66` toggle), add the Sweep Timer HUD and the Declassified Replay screen.
4. **Build the 3D Embassy scene** (`client_echo/scenes/embassy_case_01.tscn`): greybox the
   vestibule, corridor, Rooms 301–305 and reception lobby from the manifest's rooms; wire
   `EchoToolkit` raycast inspection, UV spotlight uniforms (`uv_light_world_pos`,
   `uv_light_forward`, `uv_active`), the dumbwaiter keypad, and generated PSX textures.
5. **Connect boot launcher and cross-play loop:** finish `shared/boot_launcher.tscn` with a role
   picker, 6-character room code input, and loopback mode.

## 6. Commands

```bash
pip install -r requirements.txt
make verify          # solver gate + pytest
make relay-test      # node --test for the Cloudflare relay logic
make godot-smoke     # headless end-to-end check of shared/ + both controllers (GODOT=/path/to/godot)
make relay-dev       # local relay on :8765
make dual            # relay + ECHO and DESK windows
make art-validate    # offline art manifest guardrails
```
