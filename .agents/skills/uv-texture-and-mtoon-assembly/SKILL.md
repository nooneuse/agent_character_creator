---
name: uv-texture-and-mtoon-assembly
description: Handle Stage 4 Smart UV, group texture references and 4K retexturing, optional hair strand and clothing texture refinement, MToon or PBR assembly, proportion changes, and visual review of the face, hair and neck before rigging.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 4 textures, assembly and proportions

For user-facing work, follow the [director](../character-creation-director/SKILL.md) and the [handoff contract](../../../docs/conversation.md) for `texture / proportion`. As the assigned worker, stay within the brief and workspace. Send decisions and permission gaps to the host. Leave delegation, independent review assignment and user questions to the host. Return versions, files, changes, checks, open issues and a recommendation. Keep inspection requests read-only.

Follow [conversation permissions](../../../docs/stage-approval.md). Check `approvals list` for this character and stage. Record explicit user instructions accompanying a brief or a yes to a concrete proposal. Honor them without asking twice. A channel without a count covers only definite work from the request. Respect route preferences. Ask an interactive yes/no question only for the shortfall and continue independent work. Use `approvals run` once per order. For web work reserve before upload and `settle` the receipt. Reconcile uncertain orders before repeating the same task.

Identify the scope and current revision. For inspection alone, show observations and a recommendation. During production or a requested repair, try local changes on copies, verify the result and iterate. Use [rework files](../../../docs/rework.md) for accepted work. Leave acceptance to the user.

Use the latest `expected_revision` for writes. Pause writes and reconcile conflicts. [Preview impact](../../../docs/stage-impact.md) before assembly, proportion saves and material updates. Check that approval covers the affected work, then submit matching options and `impact_token`. Protect originals before manual edits.

## Texture only the required groups

Check the approved Stage 3 split and active `stage4_textures.groups` in Studio. Before guides or UV, weigh [map estimates](../../../docs/texture-batches.md) against visible detail and seams. Keep useful results. After a split refresh the bundle and use each active task’s model path and ID for guides, references, UV, texture and approval. Keep the parent for assembly and rigging. Verify that each belongs to this mesh revision. Reuse valid results. Check `texture_handoff` against the design and current mesh for details intentionally deferred to paint. Follow the [UV and texture handoff](references/texture-delivery.md) for guide alignment, web imports, Local Core jobs and recovery. Use the [reference check](../../../docs/texture-check.md) on groups to repaint. Check orientation, part placement and neighboring colors before spending credits and again on the returned model.

Keep external APIs and keys in Local Core. Preview each job with `confirmed=false`. When needed, group known requests for approval with provider, endpoint, settings, input versions, known costs and task counts. Submit only matching, approved jobs with `confirmed=true`. Record each `provider_task_id` and sync interrupted jobs. Confirm site, inputs and costs before web uploads or generation.

## Check the assembled result

For assembly, verify `work/parts_classified.blend`, selected group files and material assignments. Use Studio or `POST /api/projects/<id>/assemble`. Compare `textured_groups` and `clay_fallback_groups` with the intended inventory. Check [part recovery](../../../docs/texture-recovery.md) in `assembly_params.part_recovery` and review `assembly_params.warnings` for unresolved matches or MToon fallback. Flag missing, stale or untextured parts and verify transparency.

Compare front, side, back and total height with the approved design. After assembly and before accepting proportion changes, use [局部视觉检查](../../../docs/assembly-inspection.md). Check the revision, preview files, unsaved sliders and hidden parts in any supplied sheet. Start with **全身**. Restore occluders and compare gray and textured views at matching angles. Record resting contours from shoulders through wrists, trunk, hips, knees and feet. Hand off existing dents, seams and occlusions to [full-body motion review](../../../docs/body-motion.md) after rigging. Reserve dynamic conclusions for the exported VRM.

- Only when the creator requests painted detail on an existing texture, see [hair strands](references/texture-detail.md#hair-strands) or [clothing and ornaments](references/texture-detail.md#clothing-and-ornaments). Skip this during ordinary texturing, assembly and rigging.
- For bleed, eye edges, mouth shadows or shader changes, see [surface review](references/surface-review.md).
- For silhouettes, gaps or visible cavities, see [hair and neck](references/hair-and-neck.md). Check neck contact and the curve of the nape separately on the first pass.
- For slider changes or making a repair survive the next save, see [proportions and rework](references/proportions.md).

For visible changes, proactively share the [interactive static comparison](../../../docs/static-compare.md) from rework inspection or checkpoint comparison. Choose the relevant pair with `changed=true` and include useful close-up cameras. If previews are missing or identical, check the export and explain what can be verified. Provide matching views when a pair is unavailable.

Verify the saved `work/character.blend` against the intended result. Show matching views, what changed and any remaining issues. Hand off approved work for rigging. Reserve final shading, expression and motion checks for the actual VRM.
