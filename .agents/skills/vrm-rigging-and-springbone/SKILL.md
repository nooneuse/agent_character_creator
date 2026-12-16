---
name: vrm-rigging-and-springbone
description: Run Stage 5 VRM 1.0 rigging and SpringBone physics setup: export hairless rig input, fetch Tripo v3.0 VRM bone positions only, transfer CC0 donor weights with mesh-level isolation (hands/distal tips, sleeves, waist chains, continuous bare-shoulder deltoid blend, thigh-ring auto-reclassification), configure bone-local VRM 1.0 colliders and SpringBone chains (including optional wide-sleeve gravity droop), export and audit preview VRM 1.0, and verify motions/physics/hand-curls in the live Web Studio VRM preview tab.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 5: VRM 1.0 Rigging, Donor Weight Transfer, SpringBones & Live Physics Preview (`vrm-rigging-and-springbone`)

Use this skill after Stage 4 (`projects/<id>/work/character.blend` has finished MToon assembly, user proportion tuning, and mesh gap patching).

## 1. Hairless Rig Input & Bone-Only Tripo VRM Rigging (`blender/rig_and_weight.py`)

Never send long hair, tails, or wide waist ribbons into external auto-riggers—they confuse hip/spine/shoulder bone placement. Never replace local segmented MToon meshes with the rigger's output mesh:

1. **Export hairless rig input** (excludes `Tex_hair` & `Tex_accessories` while keeping `rig_input_meta.json` world bbox):
   ```bash
   /Applications/Blender.app/Contents/MacOS/Blender --background \
     --python blender/rig_and_weight.py -- export-rig-input \
     --character-blend projects/<id>/work/character.blend \
     --out-glb projects/<id>/work/rig_input_hairless.glb \
     --out-meta-json projects/<id>/work/rig_input_meta.json \
     --qa-4view <qa_dir>/rig_input_hairless_4view.png
   ```
2. **Submit bone-only VRM rig (`Tripo v3`)** after explicit user confirmation (`--confirmed`):
   - `POST /v3/animations/rig` with `model="v3.0-20260909"`, `rig_type="biped"`, `spec="vrm"`, `out_format="fbx"`.
   - Download `work/rig_tripo_vrm.fbx` and register it. Extract **only** the 52 normalized `J_Bip_*` bone coordinates and un-normalize them via `rig_input_meta.json` (`fbx_bbox` -> `target_bbox`) onto `AvatarArmature` (`vrm_addon_extension.spec_version = "1.0"`).

### Inspect the skeleton before weight transfer

Reuse a matching FBX and its `work/rig_input_meta.json` if present. Never order another rig for this check. From the repository root, refresh the project revision with `python3 -m server.cli project-get --id <id>`, then run

```bash
python3 -m server.cli inspect-rig --id <id> --expected-revision <revision>
```

1. Read `work/rig_diagnostics.json`. Inspect `rig_skeleton_4view.png` (front, character left, back, character right) and `rig_left_hand.png` / `rig_right_hand.png` (front and lateral) alongside the original references and local `character.blend`. The `raw` records use the same FBX normalization and minimum tail length as transfer. Each record gives parent, head, tail, length, flags and severity. Green means no rule fired. Orange calls for checking segment length, symmetry or joint gaps. Red flags clustered distal origins or large distances to the nearest labelled hand vertex. Missing hand labels skip distance checks. Check `mesh_issues` independently. Transfer still blocks distant islands.
2. Confirm errors from multiple angles. Check the hand labels and scale first. Measure the actual wrist and finger cross sections in Blender world meters. Use a temporary Blender script if useful. Preserve natural asymmetry, intentional branch offsets, the source FBX and local meshes. Leave a healthy skeleton alone.
3. For a confirmed defect, create a **separate candidate JSON**. Copy `version`, `coordinate_space`, `source_fbx_sha256` and `source_geometry_sha256` from the fresh report. Add `bones` keyed by standard names. Only include changed `head` and/or `tail` arrays of three finite numbers. For a wrist adjustment, use the same measured point for `leftLowerArm.tail` and `leftHand.head`. Match adjacent finger joints too. Carry forward still-needed entries from `work/rig_corrections.json` because saving replaces the full set. Never copy coordinates from a different rig or bypass a fingerprint mismatch.
4. Append `--corrections <candidate.json>` to the inspection command. It validates, renders and registers the patch, advancing the revision. Compare `corrected` to `raw` and the matching `*_corrected.png` sheets. Report the evidence and any remaining issues. Use `--disable` to retain the patch and return to raw coordinates, or `--enable` to revalidate and restore it. Refresh the revision after each change. When the task covers only inspection, stop here.
5. The next `transfer` applies the enabled patch before armature creation. Check `rig_weight_report.json` → `rig_corrections` and repeat pose QA. Existing previews stay unchanged until rebuilt. A mismatch blocks transfer. Inspect the new inputs before deriving new coordinates.

## 2. CC0 Donor Weight Transfer & Mesh Isolation (`blender/rig_and_weight.py transfer`)

Fit `assets/donor/donor-vrm.blend` onto `AvatarArmature`'s exact A-Pose bones before running `DATA_TRANSFER` (`POLYINTERP_NEAREST`, modifier moved to index `0` before apply). Apply these mandatory mesh-level guards:

1. **Thigh-ring / garter auto-reclassification (`_is_thigh_ring_mesh`)**:
   - Tight thigh bands/buckles inside `swing_skirt` (`z in [0.52, 0.75]`, XY distance `< 0.095 m` from `leftUpperLeg` / `rightUpperLeg`) must be reclassified to `acc_physics_group = "fixed"` and rigidly weighted `1.0` to `{side}UpperLeg` so they move with the leg stride instead of sticking to the skirt.
2. **Upper-body assignment**. Check `parts/groups.json` for Stage 3 `rig_groups`. A project uses the current mapping by original part identity. A standalone Blend uses its embedded `acc_rig_group` labels. Check `rig_group_coverage` in the inspection report. Only explicitly annotated parts count toward coverage. Resolve `missing` and `ambiguous` entries before transfer. Compare `audit.rig_group_coverage.mesh_by_part` and `audit.rig_groups_by_mesh` in the weight report with the intended parts and roles. Inspect any reported distant island by mesh and vertex index before retrying. Preserve legitimate detached details. If the skeleton misses the hand geometry, check bone alignment separately.
   Use `_classify_upper_body_mesh` only on unlabelled meshes. The following geometric criteria apply to this fallback.
   - **`hand`**: Single-sided mesh reaching actual fingertips (`proj > 0.055`, at least 20 hits or 80% of vertices). Weighted directly (`_assign_hand_weights`) along `LowerArm -> Hand (0..0.78 palm) -> single nearest finger chain`, ensuring crisp weights on **all 10 `*Distal` fingertip bones** (no cross-finger bleed).
   - **`waist_chain`**: `z_max < 0.85` and `max(|x|) < 0.27` -> rigid `hips = 1.0`.
   - **`sleeve`**: Single-sided arm meshes reaching outer cuffs/sleeves (`max(|x|) >= 0.21` or `z_min < 1.07`) -> weighted strictly onto `{side}Shoulder / UpperArm / LowerArm` (`_assign_sleeve_weights`). **Zero** `hips/spine/chest/Leg` contamination (fixes sleeve hems sticking during T-Pose/Walk) and **zero** `Hand`/finger weights (fixes wrist twists turning the ruffled cuff).
   - **`torso`**: Center bodice AND bare upper-shoulder/upper-bicep cap meshes (`max(|x|) < 0.21` and `z_min >= 1.07`) share continuous CC0 donor weights plus `_smooth_shoulder_zone` (continuous 3D smoothstep deltoid blend across torso & upper-arm seams so bare shoulders never form seam bulges).
3. **Hard audit gates (`work/rig_weight_report.json`) & 4-panel pose QA**:
   - Verify `unweighted == 0`, `zero_fixed == 0`, `sleeve_non_arm_verts == 0`, `sleeve_hand_or_finger_verts == 0`, and every one of the 10 `*Distal` fingertip counts `> 0`.
   - Inspect `stage5_qa/rig_pose_qa_4panel.png` (rest, raised T-pose, walk stride, finger curl close-up).

## 3. VRM 1.0 SpringBones, Bone-Local Colliders & Wide-Sleeve Droop (`blender/springs_and_vrm.py`)

Build SpringBone chains dynamically from evaluated vertex clouds (`use_deform = False` on every `*_end` tip bone, `<= 4` weights/vertex, sum `= 1.0`):

| Group | Parent Bone | `center` Bone | Chains & Params | Notes |
| --- | --- | --- | --- | --- |
| `swing_hair` | `head` | `None` | Up to 7 chains (`FrontL/R`, `SideL/R`, `BackL/C/R`), `stiffness=0.65, drag=0.45, gravity=0.15` | Lock scalp/ears/top buns above `head.z + 0.01` onto `head` |
| `swing_skirt` | `hips` | **`hips`** | 8 radial sectors (`F/FL/L/BL/B/BR/R/FR`), `stiffness=0.85, drag=0.50, gravity=0.10` | `center = hips` prevents world-drag lag; anchor waistband onto `hips` |
| `swing_tail` | `hips` | `None` | 1 curved 3D arc chain (`Tail_0..3/_end`), `stiffness=0.55, drag=0.40, gravity=0.12` | Include tip charms along tail curve |
| `swing_ribbons` | `spine` | `None` | 2 isolated chains (`Ribbon_L/R`), `stiffness=0.50, drag=0.45, gravity=0.20` | L/R side guard (`x >= 0` vs `x < 0`) prevents cross-bleed |
| `swing_sleeves` *(optional)* | `{side}LowerArm` | `None` | `Sleeve_L` & `Sleeve_R` (2 deform + `_end`), `stiffness=0.95, drag=0.60, gravity=0.22` | Activated for wide bell sleeves (`drop_z > 0.055`, `max >= 0.12`); keep forearm tube & wrist `drop_z <= 0.045` 100% locked to `LowerArm`, blend tip up to `90%` |

- **Blender 5.2 VRM Add-on API gotchas**:
  - Pass `(bpy.context, arm)` to `sb.add_collider` and `col.reset_bpy_object`, use string enums `"Sphere"` / `"Capsule"`, transform world collider positions into **bone-local space** via `(arm.matrix_world @ bone.matrix_local).inverted() @ world_pos` (and fit collider radii slightly inside fixed body geometry so rest-pose hair/skirt never pops on frame 1), call **`sb.fixup()` with 0 arguments**, and set `meta.authors.add().value`.
  - Keep `CG_HeadTorso` (`head`, `neck`, `upperChest`, `spine`, `hips` spheres) and `CG_Legs` (`left/rightUpperLeg` & `LowerLeg` capsules) accurately aligned (`target_world == eval_world`).
- **Binary GLB/VRM 1.0 Audit & Overlay Render**:
  - Parse `exports/avatar_preview.vrm` binary GLB JSON directly: confirm `VRMC_vrm.specVersion == "1.0"`, `52` humanoid bones, `VRMC_springBone` springs/colliders (`Skirt_*` `center_node == "hips"`), and all MToon materials preserved (`VRMC_materials_mtoon`).
  - Compare the Stage 5 `work/vrm_preview_check.json` → `collider_groups` with the intended groups in `work/springs.json`. Follow each spring's group indices to the actual collider bones. A correct collider count can hide missing links. For custom rigs, check the groups intended for that character.
  - Visually inspect `stage5_qa/springbone_chains_4view.png` and register `work_character_vrm_ready` + `export_avatar_preview`.

For skirts, inspect the **exported** VRM with Studio's [skirt weight views](../../../docs/skirt-weights.md) or `python3 -m server.cli inspect-skirt --id <id> --expected-revision <revision>`. Check the source file, hash and scope. Compare garment panels, trim and leg accessories separately, including direct leg peaks and their positions. Use `--node` to include a missed attachment. Judge weights against intended motion. Use Studio’s [skirt dynamics review](../../../docs/skirt-dynamics.md) to compare matching physics-off/on frames from the side and rear during walk, foot recovery, stationary horizontal drag and sudden stop. Check the actual mesh for clipping, folding and settling. Record the view, frame and chain. A solver contact alone cannot establish mesh penetration.

For attached details, use [attachment tracking](../../../docs/attachment-tracking.md). Identify the intended relationship (stitched, free to swing from a mount, or leg-bound). Pick the actual mount and its matching reference surface. Verify the points visually, then compare local weights, spacing and drift around peak frames with physics off/on. A free end can swing while its mount stays fixed. Record the source hash and anchors for review.

## 4. Web Studio VRM 1.0 Physics & Pose Verification (`server/web_server.py` + `web/vrm_preview.js`)

Before Stage 6 expressions and final release export, verify the live model in the browser at `http://127.0.0.1:8788/?project=<id>&tab=vrm` (`@pixiv/three-vrm@3`):

1. **`getNormalizedBoneNode` coordinate rules (`+X` character-left, `+Y` up, `+Z` forward)**:
   - Even when the model's rest mesh is A-Pose (`-48°`), `@pixiv/three-vrm` normalizes every humanoid bone to **`0°` horizontal T-Pose**! Always apply full lowering angles (`rz ≈ ∓0.94 ~ ∓1.04`) relative to `0°` T-Pose.
   - **Split bare-shoulder vs sleeve rotation**: Keep bare `UpperArm` yaw gentle (`ry ≈ ∓0.22`) and place any wide-sleeve backward sweep (`rx ≈ +0.72`) onto `LowerArm` (below the cuff) so bare shoulders never over-twist while bell sleeves still trail cleanly backward (`-Z`).
   - **Thumb opposition in fist check**: Positive `ry` on `leftThumb*` (+palmward `rx`, `-rz`) sweeps the left thumb across `+X` and `-Z` over curled index/middle fingers; never use negative `ry` on `leftThumbMetacarpal` or the thumb opens outward.
2. **Interactive verification checklist**:
   - Check `walk` (arms & sleeves outside skirt, right thigh ring tracks stride, shoulders smooth), `tpose` (zero sleeve downward stretch + smooth Plan B hem droop), `hand_check` + `left_hand`/`right_hand` close-ups (clean closed fist, zero cuff twist), and `idle`/paused **horizontal drag** + **SpringBone ON/OFF & Reset**.
