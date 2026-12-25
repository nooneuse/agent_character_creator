<!-- SPDX-License-Identifier: Apache-2.0 -->

# Rebuild hair on a Stage 3 copy

Use this guide for a requested hair rebuild. Normal segmentation, grouping and Stage 4 strand painting can proceed independently. A Studio hair task already has a split. Follow its allowed files, revision, goal, protected features and feedback. Work locally. Do not submit another split, upload, register, adopt or discard.

## Read the design before modeling

- Check the actual split, selected head, character notes, drawing and views. If present, use the task's [split comparison](../../../../docs/segment-comparison.md) to distinguish intended shapes from damage. A current selection alone cannot prove the origin of an imported split. Flag missing or conflicting evidence.
- Think like a character modeler. Name the features that carry the design, including parting, forehead height, space over the eyes, ear and jewelry overlap, the main silhouette and the direction of movement. Keep alignment with the face. Preserve the existing fixes. A local request stays local.
- Inspect the whole head, then isolate representative pieces on a temporary copy. For connected meshes, section a region for observation and discard the cut surfaces. Trace each piece back to its root, neighboring locks and occlusion order. A painted shadow can suggest a boundary. Confirm it in other views. Reuse good pieces, repair small defects and rebuild where a cleaner form or better control matters.

For a hard-to-judge opening, use [model observation](../../../../docs/model-observation.md) locally. Match two landmarks, check a third, and record the left and right edges separately. Reuse the view on the draft, inspect the side view, then restore accessories. A projected gap can help locate a change. Verify clearance and motion separately.

## Fit a small region, then coordinate the volume

1. Try a difficult feature in context. For example, a temple may have one main lock, shorter tips beneath, a longer branch and a tiny lock in front of the ear. Check both sides at three-quarter and profile views. Preserve intentional asymmetry. Vary thickness and twist to keep a profile without making the front heavy.
2. When rebuilding the whole style, use a thin close scalp cover where needed. Connect the parting, crown and long locks with continuous flow. Stagger splits and tuck roots under neighbors. Keep the cap hidden. Check beneath braids, behind the ears and under the hat with accessories both visible and hidden.
3. Lay out the bulk in depth around the skull. Check front, back, both profiles and below. Follow large inward and outward turns before adding curls. Compare several height slices in the same head coordinates, excluding ornaments, braids and flyaways when checking the main mass. Adjust neighboring layers together. A contour error can locate drift. Never grade appeal by a distance threshold.
4. Sweep individual locks with variable width, thickness, twist and taper. A curl can broaden before its tip. Try a shallow rounded ridge on a visible lock, an offset ridge along its flow or a softer arc in a quiet area. Choose spacing and cross sections for this character. Place a few deliberate flyaways after the silhouette works.
5. Inspect silhouette, seams, intersections, normals, clipping and floaters with matched materials and grazing light. Distinguish deliberate overlaps from visible penetration. Spend geometry on turns, branches and tips. Sample straight spans more sparsely. Retain the editable high-detail version. Report costs before proposing any separate reduction pass.

## Deliver a reviewable replacement

- Write the complete static head to the allowed GLB in the workspace. Include the face, eyes, other protected pieces and accessories in the original coordinate system. Use embedded resources, uncompressed triangles, stable unique mesh node names and independently editable locks. Prefer one primitive per node and short names safe in Blender and Studio. Preserve unchanged object names, transforms, vertex order, UVs, shading and materials. Keep a packed editable scene at `scratch/hair.blend` and reopen both outputs.
- Run the task's `rework inspect` command. Share the [static comparison](../../../../docs/static-compare.md) with whole-head and local views. Review the complete model independently and against the baseline. Check eye and face clearance, parting, outer contour, hidden gaps and unaffected regions. Report the old-to-new mapping, reused and changed parts, triangle counts for the whole head and identified hair separately, and any unverified items. Explain mixed meshes. The changed set can include accessories.
- Leave useful notes via [rework handoff](../../../../docs/character-notebook.md). Suggest texture, material and motion assignments, fixed roots, shared motion, UV direction and later movement checks. One editable lock need not have a separate texture or bone. Wait for the creator's decision. After adoption, [recheck grouping](group-draft.md), offsets and exports before later stages. Static approval alone leaves texturing, binding and motion unverified.

See the [four experiments](../../../../docs/agent-remodeling-experiments.md) for examples from one character.
