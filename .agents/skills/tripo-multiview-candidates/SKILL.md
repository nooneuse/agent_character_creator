---
name: tripo-multiview-candidates
description: Generate head and body 3D candidate meshes via Tripo/TokenHub APIs using registered 8 orthographic views, guard against duplicate billing and 5-minute URL expiry, inspect in Blender Eevee, and record user-selected winners.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 2: Multiview 3D Candidate Generation (`tripo-multiview-candidates`)

Use this skill after all 8 orthographic views (`head_{front,left,back,right}`, `body_{front,left,back,right}`) are registered and confirmed in `projects/<id>/project.json`.

## 1. Prerequisites & Secrets Hygiene

1. Run `python3 -m server.cli project-get --id <id>` and verify all 8 image slots exist in `assets` and record the current `revision`.
2. **All external HTTP calls and API key reads MUST go through `server.cli`**. Never invoke `curl` against paid endpoints in the terminal, and never print, log, or copy API keys into the repository or chat.

## 2. Default Model & Provider Rules

- **Recommended character topology preset (P-Series Quad)**:
  - Model: `P2-20260801` (P-series game/real-time topology; note `v3.1-*` belongs to H-series).
  - Parameters: `quad: true` (outputs native quad FBX for cleaner rigging & expression loops), `face_limit: 25000`, `texture: true`, `pbr: true`.
- **Provider selection**:
  - `tripo_cn` / `tripo_global` (Tripo Official API v3): Supports zero-cost direct file uploads via `POST /v3/files` (`server.cli file-upload`)—**no COS pre-signed URLs needed**. Payload for `POST /v3/generation/multiview-to-model` uses `"model"` and `"inputs": [{"front": token}, {"left": token}, {"back": token}, {"right": token}]` (side/back views are optional when omitting an angle, e.g., 3-view body).
  - `tokenhub`: Requires public/COS pre-signed image URLs and lacks standalone `mesh/segment` for P2 quad meshes.

## 3. Billing Safety, Dry-Run Gate & On-Demand Extra Draws

1. **Upload assets first (zero credit cost)** on `tripo_cn` / `tripo_global`:
   ```bash
   python3 -m server.cli file-upload --provider tripo_cn --file projects/<id>/images/<slot>.png
   ```
   If `file-upload` fails (auth, network, endpoint), STOP immediately and report the error—zero credits spent.
2. **Start lean**: Default to **1 Head + 1 Body** (`2` tasks total), or fewer if the user requests a single part (`candidate_head_02` gacha redraw). Never force 4+4 candidates by default.
3. **Mandatory user confirmation before `--confirmed`**:
   - Show the user the exact provider, model (`P2-20260801`), key flags (`quad=true`, `face_limit=25000`, `texture=true`, `pbr=true`), and exact task count.
   - Wait for explicit confirmation before running `server.cli job-submit ... --confirmed`.
4. **Sequential safety on first schema/batch**: When submitting head + body, submit head first and verify it returns `provider_task_id` cleanly before submitting body. Never auto-retry failed paid requests—inspect `raw_response` and report to the user.

## 4. 5-Minute Signed URL Expiry Protection

Tripo signed download URLs expire ~5 minutes after completion. Immediately after `job-submit --confirmed` records `job_id` and `provider_task_id` in `project.json`, launch `job-wait-download` (pass `--target JOB_ID:SLOT` repeatedly to avoid concurrent manifest write races):

```bash
python3 -m server.cli job-wait-download --id <id> \
  --target <head_job_id>:candidate_head_01 \
  --target <body_job_id>:candidate_body_01 \
  --poll-seconds 8 --timeout-seconds 420
```

- Always use slots starting with `candidate_` (e.g., `candidate_head_01`, `candidate_head_02`, `candidate_body_01`) so `ProjectStore` stores models under `candidates/` and verifies magic bytes (`Kaydara FBX Binary` → `.fbx`, `glTF` → `.glb`).
- If interrupted, inspect `project.json` first and resume with `job-wait-download` or `job-sync`—never resubmit a job whose `provider_task_id` is already recorded.

## 5. Blender Topology Check, 4-View QA & User Selection

1. Render neutral studio-lit 4-view (`front / left / back / right`) QA sheets and print topology metrics (`vertices`, `polygons`, `quad_ratio`, `uv_layers`, `textures`, `dimensions`) via Blender headless:
   ```bash
   /Applications/Blender.app/Contents/MacOS/Blender --background --factory-startup \
     --python blender/render_preview.py -- render \
     --model projects/<id>/candidates/candidate_head_01.fbx \
     --output <preview_dir>/head_cand_01_4view.png
   ```
2. If generating a second candidate for comparison (e.g., `candidate_head_02`), stack them vertically for side-by-side user inspection:
   ```bash
   /Applications/Blender.app/Contents/MacOS/Blender --background --factory-startup \
     --python blender/render_preview.py -- compare \
     --inputs <preview_dir>/head_cand_01_4view.png <preview_dir>/head_cand_02_4view.png \
     --output <preview_dir>/head_cand_01_vs_02.png
   ```
3. Visually inspect every rendered 4-view sheet + Tripo preview via `read_file`. Report honest observations:
   - Geometry (arm/skirt separation, hair penetration behind chin, detached bows/accessories nudgable later, thin ribbon tips).
   - Note clearly that glossy default PBR lighting will be replaced (or tuned per-part) with MToon during Blender assembly.
   - For thin surfaces, attachments or unclear seams, optionally run `python3 -m server.cli inspect-candidate --id <id> --slot <slot> --expected-revision <revision>`. Compare double-sided and culled rows, oblique views and marked single-vertex contacts against the design. Treat counts as inspection clues. See [local checks](../../../docs/candidate-preflight.md).
4. **Never choose winners on behalf of the user.** Present the renders + stats and let the user select which head and body to adopt, then persist their decision:
   ```bash
   python3 -m server.cli candidate-select --id <id> \
     --head <chosen_head_slot> --body <chosen_body_slot> --expected-revision <revision>
   ```
