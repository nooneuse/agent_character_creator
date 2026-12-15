---
name: vrm-facial-expressions
description: >-
  Author or refine 13 VRM 1.0 facial expressions in Stage 6. Preserve approved
  features during local edits and verify the exported preview in Studio.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 6 facial expressions

Start after Stage 5 rigging, weights and physics have passed review. Work inside `projects/<id>/`. Use the user's request, character profile and approved previews to identify what should change and what should stay.

## Choose the starting version

Back up the current scene, matching preview and any textures, reports or QA images at risk under a unique project work directory. Edit a copy, preserving relative texture paths. Check the contents of backups before restoring them.

- **Local polish**. Start from the latest accepted `work/character_vrm_ready.blend` and matching `exports/avatar_preview.vrm`. Skip the full generator and Studio's one-click rebuild. Preserve unrelated Shape Keys, UVs, weights and VRM binds. A shared key can carry multiple features. When changing the smile of the eyes in `happy`, preserve the accepted mouth movement.
- **First build or explicitly requested rebuild**. Verify the pre-expression scene and keep it as `work/character_vrm_pre_expressions.blend` before authoring. Save recoverable versions before changing eye surfaces, authoring expressions or polishing lids, as applicable. Keep the accepted version available throughout a rebuild.

## Choose a method

Inspect the actual face at its current scale. Check which surfaces carry the visible eyes, lips and makeup. Features may share one mesh or span several objects. Choose tools that suit the geometry, including project-specific Blender scripts when useful. For a read-only [face and mouth check](references/expression-generator.md#inspect-a-copy), use the existing eye inspector before or after authoring. If a measurement misses the intended surface, check that surface directly.

Consult only the references relevant to the task.

- [Optional generator and backup conventions](references/expression-generator.md) for compatible first builds and full rebuilds.
- [Eye and eyelid troubleshooting](references/eye-eyelid-polish.md) for iris depth, lash contact, crease artifacts and legacy eyeliner.
- [Mouth troubleshooting](references/mouth-polish.md) for lip seams, stretching, vowel contours and oral cavity shading.

## Gaze

For a first build or requested gaze work, choose VRM 1.0 LookAt based on the actual eye surfaces. Use mapped left and right eye bones or bind the four directional presets (`lookLeft`, `lookRight`, `lookUp`, `lookDown`) with suitable range maps. Preserve existing gaze during unrelated polish. Keep gaze separate from the 13 base presets.

Use the exported `gaze` report to check references. Verify visible motion in Studio Tab 6. Arrows follow the front view, so the character's left points to screen right.

- Start centered, test all four cardinal limits and all four corners with both axes at their limits, then return to center. Verify the eyes move together in the intended direction and return to the original pose.
- Check the corners with fully open eyes and expressions that change the lid opening, including a partial blink or smile. Inspect both eyes from the front and oblique angles. The lids should hide the covered portions of the iris and highlights. Watch for details poking through the lids or disappearing behind the sclera while the eye is open.
- Report missing directions, unsupported controls and unverified combinations. For visible defects, record the direction, expression and viewing angle.

## Verify the exported result

Keep `work/vrm_preview_check.json` and the expression sheet at `work/expressions_13_grid.png` in sync with the exported preview, including for custom scripts. Refresh Studio Tab 6 and confirm it loaded the candidate VRM. Choose angles and intermediate weights that reveal the affected motion. Isolate expressions as needed, then check relevant combinations. Restore any playback settings you changed.

- **First build or rebuild**. Check neutral, bilateral and single-eye blinks, emotions, auto-blink and the five-vowel loop. Look for smooth transitions, recognizable makeup, full lid coverage on closure and distinct speech shapes without tearing or exposed gaps.
- **Local polish**. Compare the changed motion with the accepted preview under matching framing. Check adjacent features and expressions sharing the edited geometry, texture or keys. Expand the review if a change has wider effects.

Verify all 13 exported preset bindings (`aa`, `ih`, `ou`, `ee`, `oh`, `blink`, `blinkLeft`, `blinkRight`, `happy`, `relaxed`, `surprised`, `angry`, `sad`) and preservation of humanoid mapping, springs, colliders and unrelated materials. If verification fails, restore any replaced files from the accepted version together.

Register the verified Blend and VRM as `work_character_vrm_ready` and `export_avatar_preview` using the latest `--expected-revision` for each write. Stop on conflict and reconcile with current project state. Report the changes, evidence and any checks still pending.
