<!-- SPDX-License-Identifier: Apache-2.0 -->

# Rebuild hair on a Stage 3 copy

Use this guide for a requested hair rebuild. Normal segmentation, grouping and Stage 4 strand painting can proceed independently. A Studio hair task already has a split. Follow its allowed files, revision, goal, protected features and feedback. Work locally. Do not submit another split, upload, register, adopt or discard.

## Read the brief before modeling

Check the head, character notes, drawing and registered views. Resolve conflicts with the current request. Record a short plan in the workspace scratch folder before creating geometry. For each target identify visible evidence, uncertain areas, what must survive, what should look close and where invention is welcome. Protect the face and existing repairs. Local work stays local. A named geometry lock requires the original vertices, triangle order and node transforms. Preserve UVs and shading separately. If a lock spans the edited area, resolve the conflict with the creator.

Choose the task's route. Older tasks default to pieces.

- **Pieces** · Use the [split comparison](../../../../docs/segment-comparison.md) to distinguish design from damage where available. Selection alone cannot prove the origin of an imported split. Inspect the complete style, then isolate pieces on a temporary copy. Section connected meshes for observation only. Reuse good parts, repair small defects and rebuild where control or clarity would improve.
- **Independent** · Use the drawings for the hair design. In a temporary scene isolate the target old hair, keeping the bare head, facial features, accessory anchors and out-of-scope parts. Document cut boundaries on connected meshes. Avoid tracing, projecting or borrowing the old hair geometry. Wait until a first draft exists to compare it with the old hairstyle. Check attached references if project views are missing. Ask if no usable reference exists.
- **Hybrid** · For each requested region choose the source evidence and follow its specified form. Use closed locks for precise face framing and open curved sheets for flowing masses when appropriate. Keep requested original pieces. For automatic regions explain your choice. Omit absent features unless requested. Coordinate thickness and root flow at every transition.

## Observe the relationships that change the expression

1. Sketch the parting, lowest tips relative to each brow, exposed eye corners, gaps, ear coverage and which strand passes in front. Trace each tip upward to its branch and root. Separate confirmed edges from painted shadows. Record differences between the two sides.
2. For a difficult opening use [model observation](../../../../docs/model-observation.md) with two stable landmarks such as the pupils and a third check point. Record both edges on a named line. Equal widths can hide a sideways shift. Use qualitative notes for perspective, conflicting views or hidden edges. Measure only where the intended gap is actually visible.
3. Use a low-density draft to resolve the large mass, turns and spacing. Keep it separately in scratch. Color the pieces, hide occluders temporarily and inspect the layers. Use the [Blender guide](../../../../blender/README.md#hair_modelingpy) if useful. Work on local copies with the project's own tools. No external skill installation is required.

## Fit a small region, then coordinate the volume

1. Try a difficult feature in context. For example, a temple may have one main lock, shorter tips beneath, a longer branch and a tiny lock in front of the ear. Check both sides at three-quarter and profile views. Preserve intentional asymmetry. Vary thickness and twist to keep a profile without making the front heavy.
2. When rebuilding the whole style, use a thin close scalp cover where needed. Connect the parting, crown and long locks with continuous flow. Stagger splits and tuck roots under neighbors. Keep the cap hidden. Check beneath braids, behind the ears and under the hat with accessories both visible and hidden.
3. Lay out the bulk in depth around the skull. Check front, back, both profiles and below. Follow large inward and outward turns before adding curls. Compare several height slices in the same head coordinates, excluding ornaments, braids and flyaways when checking the main mass. Adjust neighboring layers together. A contour error can locate drift. Never grade appeal by a distance threshold.
4. Sweep individual locks with variable width, thickness, twist and taper. A curl can broaden before its tip. Try a shallow rounded ridge on a visible lock, an offset ridge along its flow or a softer arc in a quiet area. Choose spacing and cross sections for this character. Place a few deliberate flyaways after the silhouette works.
5. For a side braid first bend a single guide in front and profile. Check its departure from the root, the support on the shoulder and the tie position. Recheck with clothing where available. Fix projection, floaters or intersections by adjusting the route and local volume. Preserve the body.
6. Inspect silhouette, seams, intersections, normals, clipping and floaters with matched materials and grazing light. Distinguish deliberate overlaps from visible penetration. Spend geometry on turns, branches and tips. Sample straight spans more sparsely. Retain the editable high-detail version. Report costs before proposing any separate reduction pass.

## Review the draft before delivery

- Restore the complete look. Recheck the front, both three-quarter views and profiles, back, top and underside. Watch for flat temples, a stepped hairline, a visible scalp cover, overly regular width and sharp turns. Compare the same areas at close range and in the whole silhouette. Fix in-scope problems, then repeat.
- Keep the initial blockout, the self-reviewed draft and later requested edits distinct. Note what changed before the first delivery and what is still uncertain. The task provides two local commands for the final export of each round. Customize the observation plan after the first command. A changed GLB needs fresh source hashes and verified part IDs. Preserve old shots under a separate name. If batch rendering is unavailable, inspect manually and report the views actually checked.

## Deliver a reviewable replacement

- Write the complete static head to the allowed GLB in the workspace. Include the face, eyes, other protected pieces and accessories in the original coordinate system. Use embedded resources, uncompressed triangles, stable unique mesh node names and independently editable locks. Prefer one primitive per node and short names safe in Blender and Studio. Preserve unchanged object names, transforms, vertex order, UVs, shading and materials. Keep a packed editable scene at `scratch/hair.blend` and reopen both outputs.
- Run the task's `rework inspect` command. Share the [static comparison](../../../../docs/static-compare.md) with whole-head and local views. Review the complete model independently and against the baseline. Check eye and face clearance, parting, outer contour, hidden gaps and unaffected regions. Report the old-to-new mapping, reused and changed parts, triangle counts for the whole head and identified hair separately, and any unverified items. Explain mixed meshes. The changed set can include accessories.
- Leave useful notes via [rework handoff](../../../../docs/character-notebook.md). Suggest texture, material and motion assignments, fixed roots, shared motion, UV direction and later movement checks. One editable lock need not have a separate texture or bone. Wait for the creator's decision. After adoption, [recheck grouping](group-draft.md), offsets and exports before later stages. Static approval alone leaves texturing, binding and motion unverified.

See the [four experiments](../../../../docs/agent-remodeling-experiments.md) for examples from one character.
