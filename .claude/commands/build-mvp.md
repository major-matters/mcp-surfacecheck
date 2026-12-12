Read `CLAUDE.md` and `docs/GDD_CASE_01_SPEC.md` completely.
1. Run `python3 solver/clue_matrix_solver.py` (and `pytest` if installed) to confirm Milestone 1 mathematical verification passes.
2. Inspect `project.godot`, `shared/`, `client_echo/`, `client_desk/`, and `shaders/` to audit existing scaffolding.
3. Build the full interactive Godot 4 scenes for `client_desk/scenes/bureau_os.tscn` (implementing QUERY.EXE, CAD-VIEW electrical & floorplan viewer, TIMELINE.LOG, FAX-INBOX, and INDICTMENT.EXE wired to `DeskOSController`) and `client_echo/scenes/embassy_case_01.tscn` (greybox 3D rooms 301-305 + Vestibule E-31 + Reception Turnstile wired to `EchoToolkit` and `psx_uv_evidence.gdshader`).
4. Run `godot --headless --quit` (if Godot CLI is installed on PATH) after every scene/script edit to ensure zero parse or resource errors.
