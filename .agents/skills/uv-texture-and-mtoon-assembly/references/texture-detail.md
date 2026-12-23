<!-- SPDX-License-Identifier: Apache-2.0 -->

# Optional painted texture detail

Use the requested section on a [Stage 4 rework copy](../../../../docs/rework.md). Keep the creator's chosen style and scope. For a diagnosis, explain the cause and stop before editing.

## Start from the saved look

- Compare the existing unlit base color with the shaded model and design at close and ordinary viewing distances. If shading hides good detail, check [surface settings](surface-review.md). If the target lacks texels, inspect [UV allocation](../../../../docs/texture-check.md). Preserve intentional flat shapes. Handle gaps and intersections separately.
- For an assembled model, start from its current packed images, including prior local edits. Check the assembly baseline for differences. For a source-only request use the selected GLB and the [single-part mask workflow](../../../../docs/texture-batches.md) where supported. Keep source and assembly scopes distinct.
- Identify faces by piece, material and actual image, including split batches. A hair atlas may also hold a hat. Rasterize target and protected triangles in the existing UVs. Edit only exclusive target pixels. Exclude shared texels and limit edge padding to safe margins. Preserve alpha, color space and other channels.
- Use the host's built-in image tool when requested and available. Keep working images and scripts in the workspace scratch directory. Use only permitted references. If unavailable, report the limitation without switching providers, uploading assets elsewhere or spending credits. A Studio shortcut prepares a brief and grants no external permissions.

## Hair strands

Try a visible lock and a curved section first. Generate a directional swatch. An example prompt follows.

> Full-bleed sheet of nearly vertical painted hair, varied widths, interlocking tapered light and dark strokes, sparse broken glints at staggered heights. Even illumination, no silhouette, face, props or lettering.

Use the swatch's light and dark variation over the original hue and broad shadows. Define temporary surface coordinates with one axis along growth and one across it. Fan out from the actual parting on the crown. Follow individual braid crossings and curls. On curved locks estimate the direction of least normal variation, align signs across adjacent faces and blend short overlapping patches along the surface. Where the direction is ambiguous, supply guides or fade the strokes.

Bake through the original UVs. Vary glint spacing and strength to break up horizontal rings. If strokes turn into stripes, reduce contrast and vary their width. Check the temples, crown, rear curls and tips for crosswise marks, flicker and seams. Verify shared ornaments separately.

## Clothing and ornaments

Start with a representative embroidered area and an adjacent plain fold. Render isolated, unlit orthographic views from the existing texture. Keep camera transforms, crops, masks, depth and piece IDs for reprojection. Give small motifs their own frame. Hide raised clasps and ribbons briefly to check for duplicate painted silhouettes underneath.

> Restore detail inside the original shapes. Preserve framing, silhouette, palette, motif count and positions. Clarify the existing stitch pattern and trim. Add restrained same-tone woven texture and soft satin folds. Keep negative space clear. No new seams, symbols or accessories.

- Inspect the generated reference against the original. Register landmarks such as stitch endpoints, clasp centers and corners of the trim. Preserve exact lettering and identity marks from verified artwork if the generated shape drifts. For shared designs check both sides before mirroring.
- For each target UV sample, interpolate its surface position, project into the matching view and test visibility against the depth and piece IDs. Reject background, occluded and grazing samples. Feather transitions inside safe coverage. Use additional views or retain the original for unseen regions. Never stamp the displayed front across the back.
- Bake the cloth and raised ornaments separately. Check behind them from above and obliquely for ghost prints. Where needed, continue surrounding fabric under a confirmed duplicate. A separate low-contrast woven swatch can carry tone through folds and around sides. Keep highlights subordinate to the original embroidery.

## Verify and hand off

Reload the saved result. Compare decoded pixels outside the mask, UVs, geometry, normals, grouping and material bindings. Confirm protected skin, faces and earlier edits still match. For assembled work follow [proportions and rework](proportions.md) so a later proportion save retains the repair. Inspect both split previews with the saved parameters.

Share a [same-camera comparison](../../../../docs/static-compare.md) with all occluders restored, including side and rear views. Describe redrawn motifs, remaining artifacts and file-size changes. Painted glints stay fixed to the surface. Separate static evidence from untested runtime shading and movement. Leave acceptance to the creator. Reassembly from source GLBs can overwrite local assembly edits.
