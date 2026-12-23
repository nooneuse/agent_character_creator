<!-- SPDX-License-Identifier: Apache-2.0 -->

# SpringBone and attachment review

Identify the intended motion first. Separate a fixed root, a free segment and any detail attached to it. Use the same VRM, action, camera and frame when toggling physics. Reset and replay before attributing a one-frame jump to the model.

## Verify the exported links

For a new build compare `work/springs.json` and `work/springbone_chains_4view.png` with the binary-derived `work/vrm_preview_check.json`. Check VRM 1.0, intended humanoid mapping and MToon/PBR mix. For older or edited models verify the actual exported file before using a saved report.

- Trace each spring's `collider_groups` indices to the exported group, collider members and actual bones. Compare with the intended configuration. In the [Astra snapshots](../../../../docs/astra-retrospective.md) nine colliders were present while one group referenced only the hips. A custom rig may legitimately use additional groups.
- Check parent, `center_node`, chain path, root weights and end points. Inspect collider position and radius in the rest pose and during motion. A misplaced sphere or capsule may use the wrong bone-local offset. Confirm that exported points land at the intended world positions.
- If diagnosing Blender generation, [the builder](../../../../blender/springs_and_vrm.py) converts positions to bone-local space and uses stable UUIDs after collections grow. Verify the exported references again after any change.

## Follow the visible symptom

- **Hair, tail, ribbons or sleeves**. Check that roots follow the head, hips, garment or forearm as designed. Look for cross-side influence and verify that only the intended tips are free. If motion is wrong with physics off, inspect skinning and the driving pose first. If only the simulated result fails, examine chain placement, contact and settling before trying a targeted parameter change.
- **A panel returns with the ankle**. In [skirt weights](../../../../docs/skirt-weights.md) isolate the panel, compare both legs, hips and skirt chains, and locate peak vertices. Use `inspect-skirt` with the project ID and current `--expected-revision`, adding `--node` for a missed mesh. Check file path, hash and selection. Custom chain names and merged meshes can limit automatic coverage.
- **A skirt stays rigid, clips or folds**. Verify `center = hips` and compare the waistband, interior and hem in [skirt dynamics](../../../../docs/skirt-dynamics.md). Look from the side and rear through walking, foot recovery, stationary horizontal drag in both directions and sudden stop. A negative solver gap signals contact. Judge penetration and recovery on the visible mesh, including when there are no recorded contacts.
- **Long skirt**. Check both leading legs, the trailing step and the rear in a squat. If legs already break through with physics off, compare thigh, knee and hem follow separately. Where the cut allows, try a local leg blend while retaining spring motion. Excess follow can pull the back into a point. Preserve stride and leg shape. Recheck the other step after each improvement.
- **An ornament drifts**. Use [attachment tracking](../../../../docs/attachment-tracking.md) to compare mount A with reference B on the correct garment layer or leg. Verify both picks visually. Check local weights, `gapMm` and `driftMm` around peaks with physics off and on. Thickness can create a designed gap. For a swinging part, add tip C against the same B. Compare both traces through motion and settling.

For a review bundle report the source hash, action, frame, camera, chain or anchors and any missing views. For an authorized fix use [same-frame rework review](../../../../docs/rework.md#模型差异与同帧对照). Check both versions and disclose anything the diff could not compare.
