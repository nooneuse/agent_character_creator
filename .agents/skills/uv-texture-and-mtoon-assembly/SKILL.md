---
name: uv-texture-and-mtoon-assembly
description: Handle Stage 4 Smart UV, group texture references and 4K retexturing, MToon or PBR assembly, proportion changes, and visual review of the face, hair and neck before rigging.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 4 textures, assembly and proportions

Identify the requested scope and current project revision. **For inspection alone, report observations and stop.** For a local fix, preserve approved work and use the selected [rework files](../../../docs/rework.md). Do not restart earlier steps by default.

Use the latest `expected_revision` for project writes. Stop and reconcile conflicts. Before assembly, proportion saves or material updates, [preview the impact](../../../docs/stage-impact.md), show overwrites and downstream effects, then use the approved options and `impact_token`. Protect originals before manual edits.

## Texture only the required groups

Check the approved Stage 3 split, `parts/groups.json`, actual `parts/group_*.glb` files and existing UVs and textures. Verify that each belongs to this mesh revision. Reuse valid results. Check `texture_handoff` against the design and current mesh for details intentionally deferred to paint. Follow the [UV and texture handoff](references/texture-delivery.md) for guide alignment, web imports, Local Core jobs and recovery. Check orientation, part placement and neighboring colors before spending credits and again on the returned model.

Route external APIs and keys through Local Core. Preview with `confirmed=false`. Show provider, endpoint, input version, settings and task count. Submit only the approved request with `confirmed=true`. Verify the recorded `provider_task_id` and sync before retrying. Confirm site, files and costs before web uploads or generation.

## Check the assembled result

For assembly, verify `work/parts_classified.blend`, selected group files and material assignments. Use Studio or `POST /api/projects/<id>/assemble`. Compare `textured_groups` and `clay_fallback_groups` with the intended inventory. Review `assembly_params.warnings` for unresolved part recovery or MToon fallback. Flag missing, stale or untextured parts and verify transparency.

Compare front, side, back and total height with the approved design. After assembly and before accepting proportion changes, use [局部视觉检查](../../../docs/assembly-inspection.md). Check the revision, preview files, unsaved sliders and hidden parts in any supplied sheet. Restore occluders and compare gray and textured views at matching angles.

- For bleed, eye edges, mouth shadows or shader changes, see [surface review](references/surface-review.md).
- For silhouettes, gaps or visible cavities, see [hair and neck](references/hair-and-neck.md).
- For slider changes or making a repair survive the next save, see [proportions and rework](references/proportions.md).

Report evidence by view, uncertainties and proposed scope before editing. Verify the saved `work/character.blend` against the intended result, identify the baseline and remaining issues, and hand off approved work for rigging. Reserve final shading, expression and motion checks for the actual VRM.
