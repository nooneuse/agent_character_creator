<!-- SPDX-License-Identifier: Apache-2.0 -->

# Rig inputs, recovery and handoff

Use Studio Stage 5 or Local Core POST routes under `/api/projects/<id>/`. This workflow covers new builds and authorized rebuilds. Existing VRM motion review needs no FBX or paid work.

Studio can display a release, a working preview or its registered copy. Check which file was selected and verify the hash before comparing. For [local rework](../../../../docs/rework.md) select the existing ready scene and working preview together, along with affected reports. Keep trials and evidence in `scratch/`. The read-only comparison uses the working pair. Recheck both versions with `rework inspect`, `rework diff` and matching poses. Leave unrelated changes and missing comparisons visible in the handoff.

## Establish the input version

- Check the approved proportions, Stage 4 repairs and `work/assembly_params.json` warnings. Confirm `parts/groups.json`, `work/parts_classified.blend` and the assembled scene still describe the intended parts.
- A local skeleton check and build need `work/character.blend`, `work/rig_input_meta.json` and the registered `rig_tripo_vrm` FBX (fallback `work/rig_tripo_vrm.fbx`). Verify their common origin. A new export can overwrite the alignment metadata while leaving an older FBX present. Recover a matching set from [history](../../../../docs/stage-history.md) if needed.
- For new input follow [impact preview](../../../../docs/stage-impact.md) for `rig/export-input`. Check `work/rig_input_hairless.glb`, its metadata and `work/rig_input_hairless_4view.png`. The exporter selects `Tex_head`, `Tex_upper_body` and `Tex_lower_body`. Check retained geometry for obstructive ornaments and verify that hands and feet remain visible.

## Choose a route

1. Check existing jobs first. For a matching submission use `jobs/sync` with its local `job_id` and `auto_download=true`. Verify the downloaded slot and refresh the revision.
2. For manual import use Studio's FBX upload or `rig/upload-fbx` with `filename`, `content_base64` and `expected_revision`. The current importer uses the FBX mesh bounds for alignment and reads `J_Bip_*` bone positions. Check the mapping against the local body. Keep all local meshes and materials.
3. For new API work use `rig/run-api` with `tripo_cn` or `tripo_global` as `provider`, current `expected_revision` and `confirmed=false`. Verify `resolved_input`, model, biped VRM settings, FBX output, warnings and one task per submission. Apply the Skill's payment rules before submitting. A missing result calls for ledger reconciliation before another order.

## Build and hand off

After skeleton review, use the protected `rig/build-vrm` operation. This performs transfer, builds springs, exports the preview and registers the pair. No additional manual registration is needed. After failure check which files changed and which reports belong to this attempt. Use the protected version if recovery is needed.

Stages 5 and 6 share the editable scene and preview. A rebuild can replace manual weights, physics, expressions and gaze while leaving `work/character_vrm_pre_expressions.blend` in place. The expression generator prefers that backup when present. Compare the accepted skeleton, geometry and materials before using it. If stale, preserve both versions and resolve the baseline before proceeding. Recheck existing releases separately.
