---
name: vrm-facial-expressions
description: >-
  Make or redo 13 VRM 1.0 expressions from the six creator-approved drawings.
  Refine existing expressions on a copy and check the exported VRM in Studio.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 6 facial expressions

These steps are local. A [character-wide channel permission](../../../docs/stage-approval.md) never approves adoption, authorship, licensing or publication. For requested upstream paid rework, use that operation's stage and live project allowance. Ask interactively only for missing decisions and continue independent work.

Start after Stage 5 rigging, weights and physics have passed review. Use the current request and the confirmed art as the design. Use character notes to locate parts and risks only. Work inside `projects/<id>/`. In a Studio rework workspace, follow the task's file list, scratch directory and handoff rules throughout. Never register assets or replace the original from that workspace.

When a [Stage 3 topology handoff](../mesh-segmentation-and-grouping/references/face-topology.md) is present, verify the actual assembled version and identify the loops after UV seams, renaming and triangulation. Resolve stale sources before reusing old correspondences. Compare rest, quarter, half, three-quarter, peak and return on both sides. Test blink with emotional eye shapes, iris motion and the crease placement specified in the art. Check each vowel, smile and low-angle lip shading. Tune keys and bindings on the current expression copy. If base loops need rebuilding, report the affected upstream pieces and downstream work separately.

## Start from this character's targets

Use [expression-art status and compare](../../../docs/expression-art.md). For first builds and full rebuilds require six current creator-confirmed images. When missing or stale, return to Stage 1 for the affected items and refresh the task after confirmation. Do not treat a draft as a target. For existing local work use the relevant targets and explicit changes only. Older projects need no backfill for a specific correction.

Follow the current request, then the approved per-character images and their notes. Compare neutral first. Inspect both sclerae, duplicated brows, makeup and resting seam with layers isolated, then restore the full face. Build blink and its unilateral variants, happy, other emotions, vowels and gaze. Work from the measured shapes on this face. Do not run a template generator or take another character's expression as the target.

1. Open the neutral and each confirmed target **before** moving vertices. Mark inner and outer corners, brows, folds, mouth edges and areas hidden by hair. Record what changes for each side relative to neutral.
2. Fit the two lid rims to the approved blink. Derive the two winks from the corresponding side, preserving the other eye. For each emotion use its own drawing to set eye opening, crease movement, lip arc and jaw travel. The drawing determines whether `relaxed` has open, partially open or closed eyes. Preserve the designed motion when combining keys. Set VRM overrides from the intended interaction and verify the exported result.
3. Shape the five vowels from the resting seam and phonetic opening. Do not commission additional art for them. Fit the gaze to the visible iris and highlight surfaces. Inspect covered edges in oblique motion.
4. Keep the Blend and exported preview together. [Capture and measure](../../../docs/expression-art.md#导出后核对) the actual preview before considering a pass.

For each in-scope drawing compare an actual exported full-weight frame against its target. Use neutral pupil distance and the nose tip when stable. If the landmark shifts, check framing and annotations first. A drawing may move its nose highlight with the expression. Preserve the raw drift, compare local features directly with the confirmed drawing and notes, and document the [manual evidence](../../../docs/expression-art.md#review). Keep the character’s identity and avoid moving the face to fit a measurement. Inspect inner, middle and outer columns of each lash, thickness, folds, brows, exposure of the iris and sclera, both lip contours, corners, teeth, tongue and cheeks. Inspect raw frames where measurements are ambiguous. Correct visible discrepancies, export again and retest. Use both near-profiles for lip projection and obliques from below for joins. Save accepted side-view corrections with the resulting outline, so a relative edit is not applied twice. Check 0/25/50/75/100% and return, including half-smile with blink.

## Optional facial reduction

When requested, use [Stage 6 face trials](../../../docs/avatar-reduction.md#第六页面部试减) after generating the unreduced preview and checking its bindings. For existing expressions, start from the approved registered pair and skip regeneration. Use the trial as a read-only candidate. Check the paired diff and inspect the exported result against the unreduced version in Studio. Use sampled error peaks to locate poses for the checks below. Review the complete delivery once, including gaze and expression combinations. Leave adoption to the creator in Studio.

## What counts as finished

- **Structure comes first.** A single confirmed structural defect in scope fails review, even if present in the input. Fix it on the copy, re-export and repeat the failing pose and affected transitions. Protect approved features. Report unrelated pre-existing issues separately without widening a local edit.
- **Check natural motion.** At normal viewing size, watch the transition from neutral to full weight and back. Refine abrupt changes, unintended tension or an emotion that only reads at partial weight.
- **Match the approved art.** Record per-pose fidelity separately from structure and motion. If matching a drawing would break the model, show the conflict and get the creator's decision.

## Review before handoff

Follow the [task review mode](../../../docs/agent-review.md) for production and polish. Always perform all applicable technical checks. In self-check mode record the maker’s results only and skip delegation. In independent mode follow the process below. For unbound legacy workspaces use Continue to refresh the plan. Use [the same independent checks](../../../docs/expression-review.md) for new characters and rebuilds. The maker checks the export and prepares unmarked full-face views. Delegate the first look to one new reviewer without inherited conversation. Share only the numbered images and neutral brief. Seal their first impression before sharing scope, approved design, references and the matching VRM. Never forward the maker’s prompt, repair history or verdict. If isolated delegation is unavailable, prepare the same packet for a separate session and report independent review as pending.

The reviewer uses **Gaze** and **Verify the exported result** below, scoped to the actual work. Blind review covers structure only. Once sealed, use the confirmed images and notes to check fidelity. Use technical findings for structure and motion. Use `kind: "art"` with the matching `preset` for drawing discrepancies. Read `expressionReview` for structural findings, per-target evidence, differences and pending checks. Do not give taste advice. Include any unverified critical checks. A reviewer checks only, never edits, registers, accepts or delegates again.

Send fixes back to the same reviewer for targeted retests. Check the final VRM against the latest review with `status` before registration or rework handoff. Resolve in-scope defects and critical unknowns first. Present meaningful design choices together. Leave minor observations in the report.

## Choose the starting version

Back up the current scene, matching preview and any textures, reports or QA images at risk under a unique project work directory. Edit a copy, preserving relative texture paths. Check the contents of backups before restoring them.

- **Local polish**. Start from the latest accepted `work/character_vrm_ready.blend` and matching `exports/avatar_preview.vrm`. Work only on the requested changes. Preserve unrelated Shape Keys, UVs, weights and VRM binds. A shared key can carry multiple features. When changing the smile of the eyes in `happy`, preserve the accepted mouth movement.
- **First build or explicitly requested rebuild**. Verify the pre-expression scene and keep it as `work/character_vrm_pre_expressions.blend` before authoring. Save recoverable versions before changing eye surfaces, authoring expressions or polishing lids, as applicable. Keep the accepted version available throughout a rebuild.

## Preserve the approved eyes

Keep the approved shape, expression at rest, makeup and left/right differences unless the user requests a design change. Do not invent missing details or standardize the eyes to a preferred style.

1. **Capture the reference before editing.** For a first build or rebuild, use the approved face before eye corrections. For local polish, compare against the accepted Blend and matching VRM. Save centered neutral views of the full face and both eyes from the front and both obliques. Reuse the original [frames.json camera](../../../docs/expression-art.md#camera) with `--camera-from`. Check bone warnings, framing, gaze, lighting and playback state before comparing.
2. **Identify each stroke's role.** Compare each eye socket line (眼窝线) and lid fold with the neutral and target images. Preserve stable strokes and reproduce intended movement, curvature and depth. Check brow motion against the blink target. Check what carries each mark, even when several share a texture. Reuse working meshes, UVs and textures. For moving strokes that stretch or split, see [original makeup transfer](references/eye-makeup-transfer.md).
3. **Compare neutral before refining motion.** Check the eye opening, inner tips, wing gaps, lash spacing, taper, color, folds, iris and highlights on each side. Correct unintended differences before continuing. If a feature is hidden or the reference is missing, state what could not be verified.

Apply these checks to first builds, rebuilds and edits affecting the eyes. Keep unrelated local edits scoped to the requested change.

## Choose a method

Inspect the face at its current scale. Eyes, lips and makeup may share a mesh or span several objects. If the optional read-only [face and mouth check](references/expression-generator.md#inspect-a-copy) misses the intended surface, inspect it directly.

For eye work, treat detected parts as candidates. Toggle visibility on a copy and check base color and depth to identify the visible sclera, iris, pupil, highlights and liner on each side. If detection fails or picks the wrong surface, work from the verified geometry and UVs, using a custom Blender script when useful.

Consult only the references relevant to the task.

- [Eye and eyelid troubleshooting](references/eye-eyelid-polish.md) for iris depth, lash contact, crease artifacts and legacy eyeliner.
- [Mouth troubleshooting](references/mouth-polish.md) for lip seams, stretching, vowel contours and oral cavity shading.

## Gaze

For a first build or requested gaze work, choose VRM 1.0 LookAt based on the actual eye surfaces. Use mapped left and right eye bones or bind the four directional presets (`lookLeft`, `lookRight`, `lookUp`, `lookDown`) with suitable range maps. Preserve existing gaze during unrelated polish. Keep gaze separate from the 13 base presets.

Use the exported `gaze` report to check references. Verify visible motion in Studio Tab 6. Arrows follow the front view, so the character's left points to screen right.

- Start centered, test all four cardinal limits and all four corners with both axes at their limits, then return to center. Verify the eyes move together in the intended direction and return to the original pose.
- Check the corners with fully open eyes and expressions that change the lid opening, including a partial blink or smile. Inspect both eyes from the front and oblique angles. The lids should hide the covered portions of the iris and highlights. Watch for details poking through the lids or disappearing behind the sclera while the eye is open.
- Report missing directions, unsupported controls and unverified combinations. For visible defects, record the direction, expression and viewing angle.

## Verify the exported result

Check the raw default weights with `node server/expression_defaults.mjs MODEL.vrm` before a player resets them. Resolve unintended nonzero initial values.

Keep `work/vrm_preview_check.json` and `work/expressions_13_grid.png` in sync with the preview, including for custom scripts. In a rework task, keep extra outputs in scratch. Confirm Studio Tab 6 or the rework viewer loaded the candidate VRM. Restore playback settings after review.

- **First build or rebuild**. Inspect each of the 13 presets in isolation, then auto-blink, the five-vowel loop and relevant combinations.
- **Local polish**. Compare the changed motion with the accepted preview under matching framing. Check adjacent features and expressions sharing the edited geometry, texture or keys. Expand the review if a change has wider effects.

For the affected features, compare neutral, intermediate and full weights at a fixed camera with physics, auto-blink and auto-talk off. First inspect the entire face with hair and accessories restored. Check the chin, lip line and cheek shading for apparent shifts through motion, including both obliques. Before attributing a shift to geometry, compare base color, gray, material regions and relighting at the same pose. Preserve intentional asymmetry. Then inspect close-ups.

Open **表情结构检查** in the expression panel. Match the SHA to the candidate. Use the change map to locate motion at fixed strokes and hair tips. In 五元音, inspect the front mouth view at 1× with 分件着色 for detached patches, then check the same points in 原材质. Review 情绪 + 眨眼 and relevant speech combinations. For lid or lip work, check the skin transition even when the first look raised no concern. Use [肤色连续性](../../../docs/expression-inspection.md#肤色连续性). Treat markers and unchanged pixels as leads only. Restore all parts and verify the actual transition before judging the result.

- **Eyes.** Use 眼线测量 primarily for blinks and clearly closed smiles. With open eyes, iris shading, lower lashes and creases can contaminate samples. Check the unmarked front, obliques and layers directly. Leave ambiguous columns unmeasured. Separate placement in 面部参照 from arc and crease in 眼线走势. Verify marks against the unmarked images. Zoom in on each lash tip in 原件对照, alternate originals and previews, then use 同位分层 to check occlusion. Follow the [motion checks](references/eye-makeup-transfer.md#verify-the-export-in-motion). Reject unintended displacement of socket lines, hair tips clipped by moving skin, lashes cut off by a lid or exposed iris at intended closure. Deliver paired neutral views and representative transition frames.
- **Face contour.** After reshaping lids or skin, check both face selections in 原貌轮廓 and review highlighted changes in the full design. Without a reference use 侧脸轮廓. Turn slowly both ways in neutral and affected poses, watching the far lower lid meet the cheek. A sharp step or spike from a bad join is a structural defect even if it appears only briefly. Recheck the offending angle after repair.
- **Interactions.** Use [闭眼与眼角](../../../docs/expression-inspection.md#闭眼与眼角) for eye work. Check layers and open controls, review peaks on the full model and check unverified cases manually. Hold each open-eyed emotion while blinking and reopening. If the eyes stay open, inspect `overrideBlink` and the combined shapes. Preserve intentional closures and explicitly designed overrides. Check speech with an emotion too.
- **Mouth.** Use 原件对照 with the approved face when available. Compare the resting seam’s position, width and curve at the same camera. Check the opening against the resting seam in 面部参照 and both corners in oblique views through speech and emotions. Require a continuous opening when parted and a continuous seam when meant to be closed. Resolve unintended side openings, duplicate lines, exposed old cavity pieces and tears. A zero `mouth_aa` stretch count covers only one measurement. See [mouth checks](references/mouth-polish.md#example-checks-by-affected-motion).

Verify all 13 exported preset bindings (`aa`, `ih`, `ou`, `ee`, `oh`, `blink`, `blinkLeft`, `blinkRight`, `happy`, `relaxed`, `surprised`, `angry`, `sad`) and preservation of humanoid mapping, springs, colliders and unrelated materials. In regular production, restore any replaced files together from the accepted version on failure.

Report changes and evidence for neutral fidelity, motion and binding coverage separately. If a structural issue persists or a critical check is unverified, keep the candidate separate and report the pose, evidence and blocker. Do not declare completion or register it.

After passing review, hand a rework copy back for user acceptance. For regular production, register the verified Blend and VRM as `work_character_vrm_ready` and `export_avatar_preview` using the latest `--expected-revision` for each write. Stop on conflict and reconcile with current project state.
