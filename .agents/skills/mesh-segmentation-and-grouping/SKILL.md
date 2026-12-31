---
name: mesh-segmentation-and-grouping
description: Verify Stage 3 segmentation inputs, inspect segmented head or body meshes, optionally rebuild hair or reduce triangles on a copy, assign texture, material, physics and optional rig groups, and hand off grouped GLBs for texturing.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 3 segmentation and grouping

For user-facing work, follow the [director](../character-creation-director/SKILL.md) and the [handoff contract](../../../docs/conversation.md) for `segment / groups`. As the assigned worker, stay within the brief and workspace. Send decisions and permission gaps to the host. Leave delegation, independent review assignment and user questions to the host. Return versions, files, changes, checks, open issues and a recommendation. Keep inspection requests read-only.

Follow [conversation permissions](../../../docs/stage-approval.md). Check `approvals list` for this character and stage. Record explicit user instructions accompanying a brief or a yes to a concrete proposal. Honor them without asking twice. A channel without a count covers only definite work from the request. Respect route preferences. Ask an interactive yes/no question only for the shortfall and continue independent work. Use `approvals run` once per order. For web work reserve before upload and `settle` the receipt. Reconcile uncertain orders before repeating the same task.

For a [hair rebuild](references/hair-rebuild.md), read the route and protection levels first. Independent work defers original previews, `source_meta` and prior notes until the standalone draft and assessment are saved. Isolate the old target before opening a view. Before modeling, [rank the structural relationships](../../../docs/hair-structure.md) whose loss would change the silhouette or depth order. For bangs or temples, use the [front hair cases](references/front-hair-cases.md) to choose a construction and a view that could disprove it.

During hair reconstruction, use the [section lighting comparison](../../../docs/hair-sections.md) and [geometry budget](../../../docs/hair-budget.md) to choose a cross-section and sampling density for each distinct visual role. Estimate costs before lofting and check the matching selection in the export. Test the hardest lock with its neighbors. Follow [whole-group review](../../../docs/hair-form.md) twice, on the blockout before accents and on the reopened first export before showing it. Look for unplanned issues in unmarked views before diagnosing individual pieces. Record visibility and quality separately. Check for defects shared by both drafts. Revisit reported issues on the actual final export from the original angle and a neighboring view. Save the blockout and self-reviewed draft separately. Deliver the complete head for review and wait for adoption before updating groups.

Read the project revision and `selected` slot for each requested role. Match permitted repair, texture and rig notes to the actual inputs. For grouping only, reuse valid splits and flag any editing limits in the handoff. Protect approved outputs before replacement. Use the current `expected_revision` for writes. Pause writes and reconcile conflicts.

For [face retopology and expression loops](references/face-topology.md), work on the Stage 3 static head copy before UV. Respect the editable part list, protect resting features and contact loops, and hand off motion checks to Stage 6.

## Obtain the correct split

Match the selected version to the local file and its hash. Keep the original. A cloud generation ID alone cannot identify a local repair.

Keep movement boundaries. Even within one group, consider [independent edits](references/editable-parts.md) for texturing, rigging, expressions or replacement. Leave painted details to texturing.

If the same error recurs or local work looks costly, compare feasible routes before investing more time. A small test cut and a local API preview can inform the choice. Respect the user's constraints. See [web recovery and alternatives](references/web-segmentation.md) for evidence and trade-offs.

- **Agent local split**. Stay local even when a cloud grant exists. Check the selected slot, revision and file hash in the brief. Work on a copy in Blender or a local script. Inspect connected islands and material boundaries against the design. Test fused areas along existing edges. Preserve scale, axes, corner normals and UVs. Reopen the multi-object GLB and compare the original and split before registration. Protect existing results and resolve version conflicts before writing. Report uncertain boundaries and recheck groups and offsets after replacement.
- **Tripo website**. Check history first. If needed, ask once covering the site, selected version, uploads (including any equivalent copies), settings, one split and its price. After explicit format rejection with no split job and no charge, an authorized, verified equivalent can be used without asking again. If submission or billing is uncertain, reconcile before repeating this task.
- **API**. Keep calls and keys in Local Core. Follow [input preflight](../../../docs/candidate-preflight.md) with `confirmed=false`. If API use is uncovered, ask once. In that question show the suggested action and known cost (or state that it is unknown) first, with billing terms, provider, endpoint, parameters, exact input version and task count below. Submit only the approved preflight with `confirmed=true`. Recheck changed files and ask only if outside scope. Verify `provider_task_id`, sync interrupted jobs and use `job-wait-download` with the local job ID and `parts_<role>_segmented` slot.

Check silhouette, shading, motion boundaries and access to the intended parts in the resulting GLB before handoff as `parts/parts_<role>_segmented.glb`.

## Decide and verify assignments

Compare color-ID and textured views, inventory and design. Isolate unclear parts, inspect more angles and try reversible local fixes for gaps or floating details. Recheck [motion boundaries](references/motion-boundaries.md) against the intended movement. Show the user a close-up only when a consequential design choice remains.

Give every mesh one texture, one material and one physics assignment. Keep head and body in separate texture groups until aligned. For shader or motion differences alone, prefer separate material or physics assignments on a shared texture. Extra texture groups can add UV and texture jobs. Use optional `rig_groups` for confirmed upper-body roles. A fixed `waist_chain` can use either the `upper_body` or `lower_body` texture. Check the character's own left/right. Recheck old labels and offsets after a new split.

Use the [group draft format and export checks](references/group-draft.md) when writing or updating groups. Verify all three color views, coverage and unresolved parts. Saving `parts/groups.json` and exporting the classified scene and GLBs are separate actions. Report which completed. Hand off actual group files, face counts and warnings before Stage 4.

For a triangle budget or an oversized Smart UV input, use [local reduction](../../../docs/rework.md#智能减面) on saved groups before export. Confirm membership, count protected pieces in the target and budget the rest of the model separately. Review the suggested locks, especially eyes, hands, fringe and joint seams. For adaptive reduction use the current segmented GLB. Mark important editable parts as priority and verify motion groups. For a critical gap, use [observation](../../../docs/model-observation.md) to select both sides and place a probe inside. Pass the matching recipe as an object. Inspect both edge shifts, missed probes, silhouette changes and changes of visible part at each angle. Compare the full silhouette and close-ups with wireframe and shaded views. Keep independently moving layers separate even when static views hide the inside. Recheck in motion after binding. Report actual counts, visible losses and any overrun. Offer a split if the UV file remains too large. Keep the original until the user chooses adoption. Recheck labels and offsets, export again and mark affected downstream assets for revalidation.
