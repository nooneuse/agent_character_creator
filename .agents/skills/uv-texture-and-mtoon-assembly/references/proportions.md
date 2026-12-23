<!-- SPDX-License-Identifier: Apache-2.0 -->

# Proportions and durable local repairs

## Compare before saving

Read `work/proportion_state.json` and check the baseline, saved state and unsaved sliders separately. Compare the skull, chin, shoulders and torso against the design from front, profile and back. Hair volume and horns can distort perceived height. Use the character's landmarks to judge the intended proportions.

Use [局部视觉检查](../../../../docs/assembly-inspection.md) to compare saved → current and baseline → current. Each pair transforms the same preview mesh. For different revisions, capture each separately and match the framing. Check jaw clearance, neck contact and the silhouette after a tentative change.

## Save a proportion change

The `proportion` operation rebuilds `work/character.blend` from `work/character_assembly_base.blend`. A manual edit made only to the current scene can disappear. Resolve any such differences first.

Start with **all 12 saved fields** in `params`, change only the intended values and pass them as top-level fields. Missing scales default to one, offsets and pitch to zero. Scale factors multiply by axis. Offsets are in metres, pitch in degrees. Check the actual direction in the viewport. Follow [impact preview and confirmation](../../../../docs/stage-impact.md) with the exact options before saving. Verify the returned parameters and `current_metrics`, then reload and check the saved appearance.

## Keep local geometry and texture fixes through future saves

Use [局部返工](../../../../docs/rework.md) with stage `proportion`. Include the existing base and current scene, `proportion_state.json`, `assembly_params.json` and `preview_head.glb` / `preview_body.glb` from `work/` when regenerating the set. Work only on selected copies and keep QA images in `scratch/`. Stop if required files or permissions are missing.

1. Check for edits unique to the current scene. Preserve them before regenerating it. For a fix in baseline coordinates, edit the copied base. Use the separate Blender process with [apply_proportion.py](../../../../blender/apply_proportion.py) and its subcommand help for the paths and flags.
2. Run `export-preview` with the existing repaired base and copied state, retaining the saved parameters. This computes a new pivot and split previews. Run `apply` from that base with all saved values and the copied assembly JSON. Check for changed seating even if the numbers match.
3. Only if the user explicitly chooses to bake the current shape as a new baseline, explain the slider reset. In this case `export-preview --overwrite-base --reset-params` copies the already proportioned scene to the base. Use identity values thereafter to avoid double scaling.
4. Compare the saved scene, preview and a repeat application on a copy. Check the file diff and any downstream work needing review. Leave acceptance to the user. Reassembly from group GLBs can replace this repair.
