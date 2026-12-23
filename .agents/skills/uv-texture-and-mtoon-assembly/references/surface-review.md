<!-- SPDX-License-Identifier: Apache-2.0 -->

# Surface review and material changes

## Identify the source of a mark

1. Compare the same framing with textures, gray shading and the original design. Restore hidden meshes. Gray mode omits texture alpha, so verify transparent edges in the textured view.
2. If a mark follows the silhouette or changes as another surface passes in front, inspect geometry, normals, overlap and depth. If it tracks a color boundary, inspect the image, UV islands and material assignment. Compare an isolated group with the assembly before repainting.
   - For dark streaks, use [同帧诊断](../../../../docs/assembly-inspection.md#表面法线与异常着色) to compare shaded, unlit and normal-deviation views. If the streak disappears unlit, check lighting and the marked mesh before touching the texture. Keep intentional shading. Verify any local fix on the same views.
3. Look up at both upper eye rims and inspect oblique views. Trace a bright band to the surface carrying it. Keep intended sclera, highlights and pale lashes. In the [Astra review](../../../../docs/astra-retrospective.md), a local geometry and UV adjustment preserved the catchlights. Check the opposite eye and ordinary viewing distance as well.
4. For a heavy lip line, compare mouth and nose shadows in close and half-body views. Separate painted shading from surface lighting and the mouth opening. If authorized, test the smallest relevant change and check lip definition, blush and nearby highlights again. Flag expression-dependent cases for Stage 6.

## Update the intended material

Check `parts/groups.json` assignments and `work/material_styles.json`, including part overrides. Texture sharing does not require the same shader. Compare matte or glossy MToon and glossy PBR under comparable lighting. Check for unintended changes to other parts sharing the material or image.

For a style-only update use the protected `materials/reapply` operation. Choose the target explicitly.

| Target | Files to check |
| --- | --- |
| `character` | `work/character.blend`, the assembly baseline and split previews when present |
| `vrm` | `work/character_vrm_ready.blend` and `exports/avatar_preview.vrm` |
| `auto` or `both` | Each available target. Confirm `updated_targets` and inspect each result. |

Saving styles alone does not reapply them. Verify custom shaders, weights, expressions, gaze and physics where present. Use the actual VRM for runtime appearance. On failure inspect which files changed before continuing. Check affected downstream work separately, including any existing release.
