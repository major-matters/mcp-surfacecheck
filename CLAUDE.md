# CLAUDE.md — Dead Drop Bureau Engineering & Art Pipeline Contract

Two players solve 1994 intelligence mysteries over voice chat without seeing each other's
screens. `Echo` is a first-person lo-fi 3D field agent; `Desk` runs the 2D CRT workstation
`BUREAU-OS v4.2`. Godot 4.3+ with typed GDScript; Python 3.11+ for verification and art tooling.

## 1. Golden Architecture Rules

1. **Strict client asymmetry.** `/client_echo/` (3D first-person field agent) and
   `/client_desk/` (2D CRT `BUREAU-OS v4.2`) MUST NOT share scene node references. They
   communicate solely via `shared/protocol_events.gd` JSON packets.
2. **Data-driven mysteries.** Zero hardcoded suspect names, PINs, or breaker wattage in `.gd`
   files. Read everything from `cases/<case_id>/manifest.json`. `clue_matrix` and the
   `solution_locks` answers are solver/verdict data and ship to neither client.
3. **Mandatory deduction verification gate.** Run `python3 solver/clue_matrix_solver.py
   cases/*/manifest.json` (or `pytest tests/test_cases.py`) after any edit to `cases/` or
   `solver/`. Every case must guarantee exactly 1 logical culprit.

Conventions: all GDScript statically typed (`untyped_declaration` is an error in
`project.godot`); `BUREAU-OS` hit targets at least 44x44 px; post-processing shaders single-pass;
malformed WebSocket packets never crash a client (`push_warning()` and ignore unknown types);
`pytest` runs with warnings as errors.

## 2. Ideogram Artwork Pipeline (MCP + Direct API v2)

Claude Code owns local execution of all game artwork using Ideogram.

### Channel A — interactive iteration via the official Ideogram MCP server

- Register once in a terminal: `claude mcp add --transport http ideogram https://mcp.ideogram.ai/mcp`
- Authenticate in the browser on the first `/mcp` prompt. Use MCP for interactive iteration on
  hero art, remixing suspect portraits, removing backgrounds, or generating vector crests.

### Channel B — automated batch pipeline (`art_pipeline/generate_ideogram_assets.py`)

Driven by `art_pipeline/asset_manifest.json` (13 assets for `case_01`).

1. **Quote first:** always run `python3 art_pipeline/generate_ideogram_assets.py --dry-run`
   before a batch run (`?dry_run=true` validates and quotes credits without billing).
2. **Execute & post-process:** `python3 art_pipeline/generate_ideogram_assets.py` (needs
   `IDEOGRAM_API_KEY` and `pip install Pillow`).
3. **Mandatory Ideogram API v2 guardrails (DO NOT VIOLATE):**
   - **v2 endpoints only**, model in the URL path:
     `POST https://api.ideogram.ai/v2/image/generate/ideogram-4-5` for raster
     props/portraits/capsules and `POST https://api.ideogram.ai/v2/svg/generate/ideogram-vector-1`
     for BUREAU-OS SVG seals. Never use legacy `/v1/` endpoints or the legacy `text_prompt` field.
   - **Auth** via the `Api-Key` header read strictly from `os.environ["IDEOGRAM_API_KEY"]`.
     Never hardcode keys.
   - **Download immediately:** result URLs expire after 24 hours. Raw files are cached in
     `art_pipeline/raw_cache/` (git-ignored); processed game-ready textures are committed in
     `assets/generated/`.
   - **No blind timeout retries:** there is no idempotency key, so re-POSTing a timed-out
     request bills twice. Async jobs are polled with `GET /v2/generations/{generation_id}`. The
     script's ledger blocks any asset whose POST outcome is unknown until a human runs
     `--force-repost <id>`.
   - **Keep `magic_prompt: "off"` on typographic props.** Prompts wrap exact diegetic clue text
     in quotes (`"PANEL E-31"`, `"PASS VIS-09 // 22:04 EXIT SIDE"`, `"VISTULA HOLDINGS LTD"`).
     `exact_text` in the asset manifest is checked against the prompt and the case manifest.

Other modes: `--validate-only` (offline guardrail checks), `--postprocess-only` (rebuild
`assets/generated/` from the raw cache), `--only <id>`.

**Unverified against Ideogram's docs** (they were unreachable when this was written): request
body field names and values (`aspect_ratio` format, `magic_prompt`), the response shape, the
`dry_run` response, and the poll path. Request bodies live in `asset_manifest.json`, so
corrections after the first `--dry-run` need no code changes.

## 3. Execution Milestones

- **Milestone 1 — done.** `cases/case_01/manifest.json` + `solver/clue_matrix_solver.py` +
  `tests/test_cases.py` (1,000 seeds verified via `solver/seed_generator.py`).
- **Milestone 2 — art pack execution.** Script, manifest and offline tests are done. Still to
  run: `generate_ideogram_assets.py` to populate `assets/generated/` (Steam capsules, 4 halftone
  suspect mugshots, Panel E-31 metal placard, pass stub, 1-bit Vistula microfiche fax, seamless
  Embassy PSX wall/carpet tiles, `bureau_seal.svg`).
- **Milestone 3.** `project.godot` exists. Write `shared/protocol_events.gd`, wire it to
  `relay/cloudflare_room_relay.js`, and bind `assets/generated/dossiers/` and `faxes/` into
  `BUREAU-OS v4.2`.
- **Milestone 4.** Greybox 3D Embassy floor in TrenchBroom/Godot using
  `shaders/psx_uv_evidence.gdshader` and `assets/generated/textures/`.

## 4. Layout

```
project.godot
client_echo/  client_desk/  shared/        # Godot clients + protocol_events.gd (Milestone 3)
cases/schema/case_manifest.schema.json     # JSON Schema 2020-12
cases/case_01/manifest.json                # The Embassy Blackout
cases/generator/pools.json                 # flavour pools for procedural seeds
solver/clue_matrix_solver.py  solver/seed_generator.py
art_pipeline/generate_ideogram_assets.py  art_pipeline/asset_manifest.json  art_pipeline/raw_cache/
assets/generated/                          # committed game-ready art
relay/local_dev_relay.py                   # localhost relay; cloudflare_room_relay.js in Milestone 3
tests/                                     # test_cases.py, test_local_dev_relay.py, test_art_pipeline.py
```

## 5. Wire Protocol

Envelope: `{"v":1,"type":"...","room":"TEST01","sender":"ECHO|DESK|RELAY","seq":12,"ts_ms":0,"payload":{}}`.
Clients send `{type, payload}`; the relay stamps the rest and broadcasts to both peers (sender
included) so both apply events in `seq` order. Join with `?room=<6 chars A-Z0-9>&role=ECHO|DESK`.

Event types: `SESSION_READY`, `TIMER_PENALTY`, `BREAKER_STATE_CHANGED`,
`REMOTE_OVERRIDE_TRIGGERED`, `FAX_TRANSMITTED`, `INDICTMENT_DRAFT_UPDATED`, `CASE_COMPLETED`,
plus relay-only `PEER_DISCONNECTED` and `PACKET_REJECTED`. There is no real-time transform
replication: Desk only ever receives discrete electrical/alarm/fax telemetry.

## 6. Commands

```bash
pip install -r requirements-dev.txt
pytest tests/
python3 solver/clue_matrix_solver.py cases/*/manifest.json
python3 -m solver.seed_generator 1994-11-14
python3 relay/local_dev_relay.py --port 8765
python3 art_pipeline/generate_ideogram_assets.py --validate-only
```
