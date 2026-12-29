<!-- SPDX-License-Identifier: Apache-2.0 -->

# Weight reports and pose checks

Use the matching `work/rig_weight_report.json` and `work/rig_pose_qa_4panel.png`. Check the transfer log on failure. A rejected fingertip audit can leave the last successful report in place. Review the final VRM separately because spring setup can change skinning after transfer.

## Read the transfer audit

- Compare `rig_corrections` to the inspected skeleton. Check `audit.rig_group_coverage.mesh_by_part` and `audit.rig_groups_by_mesh` against the [Stage 3 assignments](../../mesh-segmentation-and-grouping/references/group-draft.md). Projects use the current mapping by original part identity. Standalone scenes can carry embedded labels. Unlabelled upper-body meshes use fallback classification. Verify its actual hand, sleeve, torso and waist decisions.
- For `waist_chain_unresolved` in the coverage report, check the named parts for merges with adjacent panels before binding. Review `audit.waist_chain_deviations` after the plan runs. Confirm any departure from full `hips` weight matches the intended motion.
- Check `audit.unweighted` and `audit.zero_fixed` separately. Aim for zero in both. Investigate fallback weights even when all vertices now have influences. Verify normalization and at most four influences per vertex after editing.
- For a complete pair of hands check **each of the ten** `audit.distal_finger_dominant_counts` entries for a positive count. Report uncovered or missing bones by side and finger. A partial skeleton or missing upper body can skip automatic checks. Confirm that the dominant vertices actually belong to the right fingertips.
- Expect `audit.sleeve_non_arm_verts` and `audit.sleeve_hand_or_finger_verts` to be zero for arm-bound sleeves. Verify the intended pieces appear in `sleeve_meshes`. Empty selections can give reassuring zeros. Review [sleeve cap transitions](../../../../docs/agent-rigging.md#袖山与袖口) separately. For blocked trials, locate examples on the transfer Blend before export reorders vertices.

## Body shape in motion

1. Save a reference before changing weights. Compare the same action, frame and camera in the exported versions. For legs use a side view and an oblique view of both sides. Check entry, maximum flexion and recovery in `squat`, `crouch`, `run` and `pickup`.
2. Inspect the full silhouette with physics off. Identify the geometry that conveys the limb, regardless of its material or group. Fitted trousers can be the entire visible leg. Protect them when checking a skirt. Loose folds give weaker evidence of the limb shape.
3. If needed, use the [paired viewer](../../../../docs/rework.md#模型差异与同帧对照) to hide just the obstructing layer. Verify the selection on both versions. If the limb disappears, restore the part. Trace the joint path, nearby exposed segments, seams and contour through adjacent frames. Report which observations are direct, which are inferred and which regions remain unverified.
4. Look for a plausible cause. Soft tissue can compress at contact and bulge nearby. A broad dent away from contact warrants checking the hip pivot, side assignment and the hip-to-thigh weight transition. Where topology matches, distances between corresponding surface points can locate a change. A local distance is not a volume measurement or a universal pass threshold.
5. Restore all parts and compare physics off and on at the same frames. Preserve the body silhouette, including fitted clothing that supplies it, while adjusting outer layers and collision response. Recheck previous successful poses. Judge the current pose on its own before comparing versions. If both versions show the same collapsed thigh, fewer skirt intersections improve only the garment. Record inherited defects, regressions, residual clipping and unverified views separately.

### Hip and thigh pose priorities

Use the [pose checklist](../../../../docs/agent-rigging.md#姿态优先级) for both first builds and repairs. Reject implausible collapse or separation anywhere in the clip (P00). Protect standing, partial squat and full squat individually (P0), then the approach to and exit from those poses in both directions (P1). Only minor cosmetic compromises belong in the remaining transitions (P2). Keep a shot for each key pose in the [pose library](../../../../docs/pose-references.md), including neutral first builds. Compare each revision with relevant examples and known defects, then record the change, evidence and any regression separately for each side and pose.

Check seam continuity, expected contact and outer contour separately. See the [two worked examples](../../../../docs/agent-rigging.md#髋腿复查案例) for a regression during recovery and a dent despite contact. If the thigh loses support too early, check how rapidly its influence shifts to the pelvis. Try a gradual local adjustment on a copy and keep shared seam points synchronized. Verify the exported result through contact and separation. An overlap count alone cannot establish a natural silhouette.

## Reproduce the symptom

Use [cross-character cases](../../../../docs/rig-first-pass.md) to select additional checks. A waist edit can reach the shoulder seam on the same garment. A clean seam can still hide a dent. Check both sides, the actual vertex selection and the motion source before changing weights. Keep character-specific distances and vertex identities out of shared rules.

Use the [motion library](../../../../docs/motion-library.md) to replay the failing frame and a related pose on both versions. Record the motion ID, frame, camera and crop. Start with physics off. Compare rest, T-pose, stride and both hand close-ups. Repeat with physics on. Identify the first pose and affected vertices before choosing a repair.

| Symptom | Evidence and possible response |
| --- | --- |
| Motion exposes an unexpected color band | Use [材质检查](../../../../docs/motion-library.md#动态材质检查) to compare unlit base color, clay and parts at the same frame. Verify scan hints against the design. Recheck untouched colors on shared atlases after repairs. |
| A spike appears along one palm despite all ten counts passing | Watch both hands open and close from the palm and edge. Trace the spike to its influences. A little finger tip may legitimately lead its own vertices while pulling the palm. Recheck individual finger motion after a local correction. |
| A bodice creases or a clasp stretches mid-stride | Follow the fold across adjacent frames. Compare weights a short distance apart on the cloth and check the clasp against its mount. A sharp transition can survive normalization. Check the actual selection on both shoulders after editing the waist of a shared mesh. |
| Fingertips stretch or fingers move together | Compare joint alignment, hand boundaries, palm transition and neighboring finger influences. For correct bones and a stray weight, localize the blend to the intended chain and recheck thumb opposition. |
| A cuff twists with the fist or sticks to the torso | Check whether a shared mesh or wrong label assigned wrist, finger, spine or leg influence. Separate fitted fabric from a loose hem. Compare the forearm and cuff through rotation before tuning any spring. |
| Raising the arm pulls the chest or leaves a shoulder ridge | Track paired rest points through lowering, raising and one-sided reach. For a sewn edge, compare both bindings and blend away from the seam. Check the collar, underarm and cuff. A remaining dark line may be the inner sleeve texture. Compare base color and clay before editing again. |
| A shoe follows the opposite leg or a band follows the skirt | Check both leg chains during opposite strides. Compare `thigh_fixed_meshes` with the design. A belt detail, a thigh strap and a sewn ornament have different mounts. |

In the [Astra review](../../../../docs/astra-retrospective.md), a static skeleton check missed opposite-leg influence and chest movement. After a local repair compare untouched regions, weights, materials and expressions as well as the original failing pose.
