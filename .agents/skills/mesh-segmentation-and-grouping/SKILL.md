---
name: mesh-segmentation-and-grouping
description: Run Tripo mesh segmentation on adopted head/body candidates, inspect part color-ID renders, fix minor floating accessories (e.g., back bow), classify parts into independent Texture Groups, Material Groups (9 split cloth/skin/accessory categories), and Physics Groups, export grouped GLBs for UV/retexturing, and persist groups.json.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 3: Coarse Mesh Segmentation & Tri-Dimensional Grouping (`mesh-segmentation-and-grouping`)

Use this skill after the user has selected the winning head and body candidates (`stage: candidates_selected` in `projects/<id>/project.json`).

## 1. Coarse Segmentation via Tripo API v3 (`POST /v3/mesh/segment`)

1. **Check the actual input** in Studio or run `python3 -m server.cli segment-candidate --id <id> --expected-revision <revision> --role head --provider tripo_cn > preview.json`. Review `input_check`. Auto mode only reuses a same-provider task when download, registration and current file hashes agree. For local revisions and unverified originals, check the upload path and hash. Web tasks use the local file.
2. **Prepare a copy only if needed** for the target channel. Choose triangulation, joining, or both. Check the [FBX readback and any exclusions](../../../docs/candidate-preflight.md) and pass `--copy-id <id>` on both preview and submission. Keep the original for UVs and materials.
3. **Show the provider, endpoint, input version, parameters and task count** (defaults `v2.0-20260430`, `balanced`, split by connectivity). Only after explicit approval, repeat the preview command without redirection and with `--preflight preview.json --confirmed`. Verify the head task ID before previewing the body at the new revision. Download promptly with `job-wait-download` into `parts_head_segmented` and `parts_body_segmented`. Resume interrupted tasks with `job-sync`.
4. **What `mesh/segment` outputs (observed reality)**:
   - Returns `.glb` triangular meshes (quad topology from P2 is triangulated internally during segmentation), and may preserve existing UVs and PBR textures when present in the input.
   - With `split_by_connectivity: true`, ornate anime characters often yield ~100–220 individual parts (many `<100`-poly tiny charms/chain links/hair wisps). That is expected and easy to merge deterministically per group in Blender.

## 2. Visual Part Inspection (`blender/render_preview.py inspect-parts`)

Always inspect the raw split before grouping:

```bash
/Applications/Blender.app/Contents/MacOS/Blender --background --factory-startup \
  --python blender/render_preview.py -- inspect-parts \
  --model projects/<id>/parts/parts_body_segmented.glb \
  --color-output <qa_dir>/parts_body_colorid_4view.png \
  --textured-output <qa_dir>/parts_body_textured_4view.png \
  --inventory-json <qa_dir>/parts_body_inventory.json
```

Visually verify with `read_file`:
- **Head**: face + eyes + mouth separated cleanly from bangs and hair.
- **Body**: skirt cleanly separated from thighs/legs; floating accessories (such as back bows) separated so they can be nudged flush onto the torso; tail, sleeves, hands, and socks/shoes distinguishable.
- Flag any unintended fusion and consult the user if manual Blender splitting is needed.

## 3. Tri-Dimensional Grouping Rules (`blender/group_parts.py`)

Maintain **three completely independent groupings** (never permanently fuse swinging meshes like skirts into legs just for texturing, and never split `texture_groups` beyond 5 just to vary MToon vs PBR shaders!):

1. **Texture Groups (up to 5)** — exported as individual `parts/group_<name>.glb` meshes strictly under 80k triangles (compatible with Tripo `POST /v3/mesh/uv`):
   - `head`: face, eyes, lashes, brows, nose, mouth
   - `hair`: hair locks, bangs, buns, cat ears, ahoge
   - `upper_body`: neck, shoulders, upper back, bodice/top, straps, arms, sleeves, hands
   - `lower_body`: skirt, overskirt flaps, waist chains, thighs/legs, thigh garter, socks, shoes (**keep lower garments + legs + footwear together in one `lower_body` texture group**)
   - `accessories`: large body accessories (back bow, tail, trailing ribbons + star charms).
   - **Coordinate collision rule (CRITICAL)**: Before Stage 4 UV/retexturing, head parts and body parts live in their own separate local 1.0 m coordinate spaces! Never merge unaligned head and body meshes into the same `group_accessories.glb`. Either keep tiny head accessories (like a `<300`-tri hairpin) in `hair` (matching head color palette and saving a 4K call) or export `accessories_head` separately—and state this transparently to the user.
2. **Material Groups (`material_groups`, 9 canonical shader categories)** — stored in `parts/groups.json` and baked as `obj["acc_material_group"]` (zero extra Tripo credits; parts inside the same 4K texture group clone material slots while sharing the packed 4K image):
   - `head`: face skin, eyes, brows, nose, mouth (defaults from `head`)
   - `hair`: hair locks, bangs, ears
   - `upper_clothes`: tops, sweaters, shirts, sleeves (`upper_body` default)
   - `upper_accessories`: neck bows, brooches, buttons, chest pins, head hairpins
   - `upper_skin`: exposed neck, clavicles, bare arms, hands (`SKIN_MATERIAL_GROUPS` -> soft matte skin MToon shading)
   - `lower_clothes`: skirts, shorts, socks, shoes (`lower_body` default)
   - `lower_accessories`: waist chains, thigh garters, shoe buckles
   - `lower_skin`: exposed thighs/legs (`SKIN_MATERIAL_GROUPS` -> soft matte skin MToon shading)
   - `accessories`: large body accessories (`accessories` default)
3. **Physics Groups (SpringBone vs Fixed)** — stored per object in `work/parts_classified.blend` and `parts/groups.json`:
   - Swing groups: `swing_hair` (long lower locks), `swing_skirt` (skirt + overskirt + waist chains; SpringBone `center = hips`), `swing_tail`, `swing_ribbons`.
   - `fixed`: face, upper hair/ears/buns/hairpin, upper body/arms/legs/shoes, and flush-nudged back bow.
4. **Geometric nudges (e.g., floating back bow)**: Apply clean small vertex offsets (`nudges` in `group_rules.json`) BEFORE saving `work/parts_classified.blend` and exporting group GLBs so accessories sit flush against the body.

## 4. Optional upper-body rig assignments

Use the color-ID views, textured views and part inventory to identify hands, detached fingertips and sleeves from the character's own left and right. Add a sparse `rig_groups` mapping to the same grouping draft. Use actual prefixed names from the inventory.

```json
{
  "rig_groups": {
    "left_hand": {"parts": ["body__palm_L", "body__nail_L"]},
    "right_sleeve": {"parts": ["body__cuff_R"]}
  }
}
```

Only `upper_body` parts qualify. Assign at most one of `left_hand`, `right_hand`, `left_sleeve`, `right_sleeve`, `torso` or `waist_chain` per part. Leave uncertain parts to the Stage 5 fallback. Inspect disconnected fragments before assigning an entire mesh. A garment containing both cuffs and chest needs separate regions before it can take a sleeve label.

Omitting the field preserves existing assignments for parts still in `upper_body`. An explicit mapping replaces all assignments and `{}` clears them. Recheck part identities after resegmentation. These labels do not add any texture jobs.

## 5. Visual QA & Manifest Persistence

1. Inspect both `qa_texture_groups_4view.png` and `qa_physics_groups_4view.png` via `read_file`.
2. Persist `groups.json` and register all 5 exported group GLBs:
   ```bash
   python3 -m server.cli groups-set --id <id> --file projects/<id>/work/groups_draft.json --expected-revision <revision>
   python3 -m server.cli asset-register --id <id> --slot part_group_<name> --file projects/<id>/parts/group_<name>.glb --expected-revision <latest_revision>
   ```
3. Present the Texture/Physics QA renders and polycounts to the user before proceeding to Stage 4 UV/texturing (`mesh/uv` + `models/texture`).
