<!-- SPDX-License-Identifier: Apache-2.0 -->

# Rebuild hair on a Stage 3 copy

Use this guide for a requested hair rebuild. Normal segmentation, grouping and Stage 4 strand painting can proceed independently. A Studio hair task already has a split. Follow its allowed files, revision, goal, protected features and feedback. Work locally. Do not submit another split, upload, register, adopt or discard.

## Choose evidence before opening a preview

Read the goal, feedback, target boundaries and protections. Keep the original face, accessories, coordinate system, scale, existing repairs and untouched regions. A named geometry lock requires the original vertices, triangle order and node transforms. Preserve UVs and shading separately. If the necessary change reaches a locked or unselected part, identify the conflict for the creator. Leave that part untouched.

Choose the task's route. Older tasks default to pieces.

- **Pieces** · Review the complete head, notes and drawings. Use the [split comparison](../../../../docs/segment-comparison.md) to distinguish design from damage where available. Selection alone cannot prove the origin of an imported split. Isolate pieces on a temporary copy. Section connected meshes for observation only. Reuse good parts, repair small defects and rebuild where control or clarity would improve.
- **Independent** · The copy may contain the original style. Before any preview, isolate the old target in a temporary scene using the inventory for identification only. Retain the head, features, accessory anchors and out-of-scope parts. Document boundaries on connected meshes. If isolation would cut protected surfaces or reveal the design, explain the limitation. Use drawings and registered views. Check attachments before asking for missing references. Defer previews, notes and comparisons that could reveal the original. Compare your own drafts freely. No tracing, projection or reuse of the old target. Save a self-reviewed independent draft and its assessment before looking at the original. Preserve this draft on subsequent edits.
- **Hybrid** · For each requested region choose the source evidence and follow its specified form. Use closed locks for precise face framing and open curved sheets for flowing masses when appropriate. Keep requested original pieces. For automatic regions explain your choice. Omit absent features unless requested. Coordinate thickness and root flow at every transition.

## Write a testable plan in scratch

Before changing geometry, ask which relationship would change the entire style if removed while keeping every tip in place. [Record the structure plan](../../../../docs/hair-structure.md) in order of impact. Mark observed boundaries and inferred paths separately on copies of permitted references. Account for origins, parting, overlap, negative space, supports and asymmetry. For a local edit, include adjacent structures as evidence while keeping them protected. For bangs and temples, consult the relevant [illustrated cases](front-hair-cases.md). Use a few lines or a marked sketch. Keep these notes with the version they describe.

- **Intent and protection.** What should change? Which strengths and neighboring junctions have to survive? Specify which region can actually move.
- **Evidence and uncertainty.** Trace each important tip back to its root. Follow both edges, the widest point, the turn, who covers whom and where the gap beside it opens. Look at each side separately. Distinguish observed contours from painted lines, hidden roots and inferred depth.
- **Alternative and test.** Name a plausible competing construction and predict how to tell them apart. Reserve an angle outside the fitting views that could expose the cost. When projections disagree, respect explicit constraints, then protect identity, expression and flow. Try the trade-off in context.

If you have a satisfactory draft available under this route, [start a blind review](../../../../docs/hair-review.md) in scratch **before** trying the change. Preserve its editable scene too. Until the independent draft and assessment are saved, compare only your own internal versions. Never show the old target to the reviewer early.

For example, write “Open the cheek gap earlier while keeping the outer sweep and the gaze. The side drawing shows two tips. A fork and a tucked lock could both explain them. From above, the second should pass behind the first if it is separate. Reject a crease across the lit face of the main lock.” Re-evaluate this choice for the actual style.

## Decide what to revise before adding detail

Test the highest-impact uncertainty first. Compare two coarse constructions at the same scale if the drawings support both. For example, check whether a dark wedge below a parting is a painted change on a continuous sheet or the underside of an overhang. Select an angle that distinguishes them. A smooth sheet may be the right answer.

Keep a low-density blockout using the [Blender guide](../../../../blender/README.md#hair_modelingpy) or local geometry tools. Fit in the full head. Use the structure plan to capture each junction in layers, including a full-look view at the same angle. Inspect a local cross-section when depth is ambiguous. If a check fails, revise the earliest affected layer and repeat the downstream checks. Rebuild locally if moving tips cannot recover the intended order.

| Inspect | Look for | First change to try |
|---|---|---|
| Whole head at face size, front, both sides and three-quarter | Parting, forehead volume, brow and eye openings, cheek sweep, intentional asymmetry | Adjust the bulk, main arc or width before moving individual tips. Keep the face fixed. |
| Inner layer, then main locks, then accents, using the same high oblique | Depth order and distinct silhouettes even with wisps hidden | Adjust overlap, section orientation or thickness. Compare by visual role when names, colors or mesh islands differ. |
| Root to tip in profile and from above | Sudden turns, dented highlights, clipped roots or a gap that opens too late | Check both boundaries and the ridge. Test whether a restraint, curl, intentional corner or change of occluder explains the turn. Otherwise relax the suspect span and recheck adjacent views. |
| Hairline, band, ear, lash and neighboring locks in context | Which surface creates a break or contact | Hide one contributor at a time, restore all, then change only the permitted contributor. For lash contact, try thinning the inside while holding the outer arc. |

For a disputed opening use [model observation](../../../../docs/model-observation.md) with two stable landmarks and a third check point. Compare both edges and their owners at several heights using separate views. A missing focus can mean the probe missed the opening. Check visually. Keep uncertain perspective or hidden boundaries qualitative.

Use the [hair flow checks](../../../../docs/hair-flow.md) on a suspicious lock, sheet or visible edge. Save cage rows at export. For a blind pair, wait until both votes are recorded before reading diagnostics. Check the projected location in the actual GLB and a neighboring view. If the visible edge changes owners, revisit the overlap. For an abrupt turn, cite the restraint, contact or style cue that warrants keeping it, or relax just that span on a copy. Never rank drafts by warning counts.

## Fit a small region, then coordinate the volume

1. Test the hardest junction cheaply. If several tips could come from one trunk or from nested locks, try both at the same scale. Change one factor at a time. Choose by the long surfaces, spaces and intended motion.
2. When rebuilding the whole style, use a thin close scalp cover where needed. Connect the parting, crown and long locks with continuous flow. Stagger splits and tuck roots under neighbors. Conceal filler geometry while preserving any designed band of visible hair. Check beneath braids, behind the ears and under the hat with accessories both visible and hidden.
3. Lay out the bulk in depth around the skull. Check front, back, both profiles and below. Follow large inward and outward turns before adding curls. Compare several height slices in the same head coordinates, excluding ornaments, braids and flyaways when checking the main mass. Adjust neighboring layers together. A contour error can locate drift. Never grade appeal by a distance threshold.
4. Sweep individual locks with variable width, thickness, twist and taper. A curl can broaden before its tip. On an open sheet shape the crosswise arch and ridge as well as the long edges. Check the reverse side. Add fine strands after the main silhouette works. Distinguish the root, the first visible point and the split. Leave color-only streaks for texture.
5. For a side braid first bend a single guide in front and profile. Check its departure from the root, the support on the shoulder and the tie position. Recheck with clothing where available. Fix projection, floaters or intersections by adjusting the route and local volume. Preserve the body.
6. Inspect silhouette, seams, intersections, normals, clipping and floaters with matched materials and grazing light. Distinguish deliberate overlaps from visible penetration. Spend geometry on turns, branches and tips. Sample straight spans more sparsely. Retain the editable high-detail version. Report costs before proposing any separate reduction pass.

For precise control see [paired edges and forks](../../../../blender/README.md#双边界与分叉). Use `strand_from_edges` when the two boundaries have distinct jobs. For lash clearance vary the inner height and remeasure the evaluated outside. Use `fork_from_edges` for a shared stem, or two separate sweeps if the second tip should emerge behind an uninterrupted surface. Inspect the split and roots in grazing light even if the individual paths have no warnings.

## Review the draft before delivery

- Restore the full look. First judge the unmarked head from the reserved angle. Then check front, both three-quarter views and profiles, back, top and underside. Reopen your plan and cite visible evidence for each goal and protected strength. Mark uncertain judgments.
- Compare the same framing and lighting with the last satisfactory version available under the route. For a blind review use only each round's `blind/` folder. Judge each version on its own merits, record your preference, then repeat with positions swapped. Inspect details before revealing identities. Record unstable choices, any recognition of familiar drafts and reasons for changing your mind. With no compatible pair, review the single draft and state the limitation.
- Include both `structures` and `qualityReview` from `review-fields.json` in the blind plan. Name a failure both drafts could share in `risk`. Judge visibility and quality separately. After both votes, check shared omissions, shared revisions and uncertain items even when the preference is stable. For each question, cite a full-look view and a diagnostic view, or flag it as unverified. If an important relationship is missing, distinguish interpretation, construction and review errors.
- What improved, what got worse, what would you keep if you could transfer just one change? If a local gain costs the expression or a major surface, return to the stronger base and try a different construction. If neither works, revisit the blockout. Fix in-scope problems before delivery. Record each regression or new finding on a separate line in `loss`.
- After refinements use [recheck and resolve](../../../../docs/hair-review.md#复查最终导出件) on the exported head. Inspect the original and neighboring views for each issue, including newly exposed roots and changes in occlusion. Record fixes, reasons for keeping a feature and unresolved concerns. For single drafts or unavailable tools, keep equivalent evidence in the assessment.
- In scratch keep the initial blockout, first self-reviewed draft, any post-comparison refinement and later creator edits distinct. Note the decisive views, rejected changes and remaining uncertainties. For an independent route, review the standalone export first. Only after saving that result may you compare with the old style and consult earlier handoffs. Keep any stricter reference limits in the task.
- Use the supplied commands for the final export of each round. Customize framing, landmarks, selections and scan lines after the first command. A changed GLB needs fresh hashes and verified part IDs. Preserve old shots. If batch rendering is unavailable, inspect manually and report the views actually checked.

## Deliver a reviewable replacement

- Write the complete static head to the allowed GLB in the workspace. Include the face, eyes, other protected pieces and accessories in the original coordinate system. Use embedded resources, uncompressed triangles, stable unique mesh node names and independently editable locks. Prefer one primitive per node and short names safe in Blender and Studio. Preserve unchanged object names, transforms, vertex order, UVs, shading and materials. Keep a packed editable scene at `scratch/hair.blend` and reopen both outputs.
- Run the task's `rework inspect` command. Share the [static comparison](../../../../docs/static-compare.md) with whole-head and local views. Review the complete model independently and against the baseline. Check eye and face clearance, parting, outer contour, hidden gaps and unaffected regions. Report the old-to-new mapping, reused and changed parts, triangle counts for the whole head and identified hair separately, and any unverified items. Explain mixed meshes. The changed set can include accessories.
- Leave useful notes via [rework handoff](../../../../docs/character-notebook.md). Suggest texture, material and motion assignments, fixed roots, shared motion, UV direction and later movement checks. One editable lock need not have a separate texture or bone. Wait for the creator's decision. After adoption, [recheck grouping](group-draft.md), offsets and exports before later stages. Static approval alone leaves texturing, binding and motion unverified.

See the [earlier experiments](../../../../docs/agent-remodeling-experiments.md) for a different character.
