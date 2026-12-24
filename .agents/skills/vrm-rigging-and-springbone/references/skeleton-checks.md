<!-- SPDX-License-Identifier: Apache-2.0 -->

# Skeleton checks and corrections

For inspection use the Stage 5 button or the current task bundle's `inspect-rig` command from the repository root. Check the actual project root, ID, revision, FBX, alignment metadata and local scene. For a skeleton-only task, report missing inputs. For a build, [recover the matching set](rig-delivery.md) and continue the check. A local inspection writes diagnostic files without rebuilding the preview or ordering a new rig.

## Read the evidence

- Read `work/rig_diagnostics.json` and its `raw` records with `work/rig_skeleton_4view.png` and the front and side panels in `work/rig_left_hand.png` and `work/rig_right_hand.png`. Compare the character's own sides, scale, parent relationships and joint positions against the mesh. A clear flag list only covers checks that ran.
- Check `hand_vertices`. An unlabelled side can skip the hand distance check. For `rig_group_coverage` compare requested parts against `mesh_by_part`. Investigate `missing` and `ambiguous` against original part identities and assembly warnings. Coverage counts only explicit Stage 3 labels. Inspect `mesh_issues` by mesh and vertex before treating a distant island as an error. Keep intentional detached details.
- For clustered fingers, unexpected lengths or asymmetry, measure wrist and finger cross sections in multiple views. Separate a misplaced joint from a bad label or scale mismatch. Preserve intentional offsets at the shoulder, hip and knuckle branches.
- Compare `work/rig_left_foot.png` and `work/rig_right_foot.png` with the actual design and [foot samples](../../../../docs/agent-rigging.md#足部骨架与鞋型) in `feet`. The violet span estimates nearby surfaces. Decorations, platforms and stilts can fool it. Locate the forefoot bend independently, check the toe tip against world Z=0 and read `limitations` even on green bones. Never move or accept a joint on measurements alone. Recheck heel lift and toe-off during walking.

## Apply a confirmed correction

When creating a rig or asked to correct one, protect the current rig and prepare a separate candidate JSON. Do not apply corrections for a review-only request. Keep the source FBX and local meshes unchanged.

1. Copy `version`, `coordinate_space`, `source_fbx_sha256` and `source_geometry_sha256` from the fresh report. Never transplant a patch by substituting new hashes. If inputs changed, remeasure.
2. In `bones` key edits by standard bone name. Include changed `head` or `tail` as three finite numbers in Blender world metres. Match both ends of continuous joints such as `leftLowerArm.tail` and `leftHand.head`. Carry forward any still-needed edits from the current matching patch.
3. Append `--corrections <candidate.json>` to the current inspection command. This validates and **replaces the full saved set** in `work/rig_corrections.json`. Refresh the revision. Compare `corrected` with `raw` and the corresponding `*_corrected.png` sheets. Check the current report before relying on older images.
4. To retain the set but use raw positions, run inspection with `--disable`. To revalidate and restore it use `--enable` separately. Both change the revision. An invalid enabled correction blocks transfer even when raw inspection succeeds.

Report evidence and remaining concerns. The next authorized build applies enabled corrections. Check `rig_corrections` in its weight report and repeat pose review.
