# Dead Drop Bureau — Design & Case 01 Reference Specification

## 1. Core Design Pillars
- **1994 Analog Friction:** Set November 14, 1994, inside the Bureau of Unresolved Signals. No glowing objective markers; deductions happen over voice chat between Player 1 (**ECHO**, 3D Field Agent) and Player 2 (**DESK**, 2D CRT `BUREAU-OS v4.2`).
- **Three-Lock Indictment Rule:** Winning requires locking all 5 fields in `INDICTMENT.EXE`:
  1. `culprit`: `elena_rostova`
  2. `accomplice_or_frame`: `acted_alone_framed_marcus_vance`
  3. `time_window`: `22:10_22:18`
  4. `method_vector`: `cyanide_tea_via_room_304_dumbwaiter`
  5. `motive`: `conceal_1.2m_dm_vistula_export_embezzlement`

## 2. Case 01 Puzzle Chain ("The Embassy Blackout")
1. **Act I — Panel E-31 (`vestibule_e31`):**
   - Max load `30A`. `SW-A` (15A, Corridor Mag-Locks) + `SW-C` (10A, Comms & Remote Override) = `25A <= 30A` (Optimal).
   - `SW-B` (20A) is shorted; flipping `SW-B` or exceeding `30A` trips silent alarm (`-300s` Sweep Timer penalty).
2. **Act II — Pneumatic Dumbwaiter & True Time of Death (`room_304` -> `room_305`):**
   - Sticky note in 304: *"Dumbwaiter PIN = day Warsaw Pact trade tariff expired (DDMM)."*
   - Desk searches `QUERY.EXE` -> `CIRC-19` -> July 01 -> **`0107`**.
   - Inside Vault 305: Haldane dead from cyanide tea. Shattered wall clock reads `22:45`, *but* cord is unplugged and UV light reveals a `Tipp-Ex` fingerprint on the minute hand. Belt pacemaker telemetry pager reads **`22:18 CET`**.
3. **Act III — Eliminating Innocents & Cracking Forged Logs:**
   - **Dr. Tomas Lindqvist (`VIS-09`):** Turnstile exit slip jammed at `22:04 EXIT SIDE`; `SEC-NIGHT` proves outer glass seals mechanically from both sides at `22:05`. Cleared.
   - **Klara Novak (`101`):** RF Sniffer on Hallway Checkpoint #2 finds a 15-min kitchen timer spoofing guard rounds while her notebook proves she watched live football in Booth 301 (`22:00–22:40`). Cleared.
   - **Marcus Vance (`104`):** Found sedated inside padlocked Acoustic Booth in `room_303`, missing Badge `#104`. RF Sniffer on Basement Reader finds a ribbon-cable replay box spoofing his `22:10` swipe. Framed victim.
   - **Elena Rostova (`102`):** Desk triggers `remote_override_302` (powered by `SW-C`). Inside `room_302`: Dual-reel Dictaphone clipped to phone playing a loop to `+44-171-555-0192` (`DIR-INTL` reveals it is the non-terminating London Speaking Clock/Weather line). UV lamp reveals `Tipp-Ex` smear on blouse cuff; hollow dictionary hides `Sodium Cyanide #CN-09`; Polaroid Fax of shredded microfiche (`FAX_VISTULA_1200000_DM`) matches `AUDIT-884` (1.2M DM export-license embezzlement).

## 3. Implementation Notes (how the manifest encodes this spec)
- `cases/case_01/manifest.json` follows `cases/schema/case_manifest.schema.json`. Indictment draft
  fields on the wire are `culprit`, `accomplice`, `window`, `vector`, `motive`; the
  `accomplice_or_frame` answer above is the `accomplice` field.
- `SW-LOG-1114` is split into seven `TIMELINE` records (`SW-LOG-1114-A` … `-G`) so each line can be
  flagged individually. Four are spoofed (`is_forged`): the Ext. 302 call, both Badge #104 swipes,
  and the guard wand rounds. The `[SPOOFED]` tag is not shown to DESK.
- `DISP-ACL` (Pneumatic Dispatch Access List) was added. Without a record limiting the dumbwaiter
  PIN to Tier 2 Admin, Novak is cleared only by her notebook, and the solver flags the case as
  unsafe if ECHO misses that one prop.
- `checkpoint_2_sensor` sits in `corridor_main`, since it is described as outside Room 305.
- `FLOOR-3-CAD` and `E-31-CAD` are the `CAD-VIEW` records.
