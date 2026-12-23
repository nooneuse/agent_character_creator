<!-- SPDX-License-Identifier: Apache-2.0 -->

# Optional painted texture detail

Use the requested section on a [Stage 4 rework copy](../../../../docs/rework.md). Keep the creator's chosen style and scope. For a diagnosis, explain the cause and stop before editing.

## Start from the saved look

- Compare unlit base color, shaded model and approved design at close and ordinary viewing distances. Check [shading](surface-review.md) for washed-out detail or [UV allocation](../../../../docs/texture-check.md) for insufficient texels. Preserve intentional flat shapes. Handle gaps separately.
- Start with the assembly's current packed images, including earlier edits. Check the saved baseline for differences. For source-only edits use the selected GLB and [single-part masks](../../../../docs/texture-batches.md) where supported.
- Identify target and protected faces by piece, material and actual image across batches. A hair atlas can include a hat. Rasterize both masks in the original UVs. Exclude shared texels. Limit padding to safe margins. Preserve alpha, color space and other channels.
- Use only the host's built-in image tool with permitted references. Keep working images and scripts in scratch. If unavailable, report the limitation. The shortcut grants no permission to upload elsewhere or pay for generation.

## Project painted views onto the model

Render isolated unlit orthographic views from the existing texture. Pick complementary angles and give small details their own close-up. Keep camera transforms, crops, masks, depth and piece IDs. Check the generated views against landmarks and register any drift before baking.

For each target texel, interpolate the surface position and project it into the views. Reject background, hidden surfaces, mismatched pieces and grazing samples. Favor clear, well-aligned views, feather inside safe coverage and keep the saved texture where coverage is uncertain. Inspect oblique angles for doubled details or shading baked across neighboring layers.

## Hair strands

Try a prominent lock and a curved area. Choose the least work that fits the goal. A full three-way comparison is optional.

1. **Full color from multiple views** is a good first trial for layered long hair, braids and curls. Include the parting and tips where relevant. Use the projection steps above. Let the paint describe volume, overlapping locks and highlights within the approved palette.
2. **Light and dark detail only** suits a valued base color and shadow pattern. Reuse the painted views. Extract local luminance variation relative to a softened copy inside the hair mask. Apply that variation to the saved color and keep broad lighting intact.
3. **Directional swatch** works for a local touch-up or when views disagree. Generate tapered interlocking strokes with broken glints on a seamless strip. Map along growth, fanning from the parting and following each crossing and curl. Guide ambiguous sections by hand or fade out.

Example multi-view brief:

> Keep each crop, silhouette, parting and braid crossing fixed. Follow each lock from root to tip with varied tapered strands, broken glints, soft crease shadows and quiet areas. Match the original palette. Leave gaps clear. Add no accessories.

Turn the model. Check temples, braids, back and tips for stripes across the flow, abrupt seams and highlights that jump between locks. Painted glints stay fixed on the surface.

## Clothing and ornaments

Use the same projection steps. Hide raised clasps and ribbons briefly to check for duplicate painted silhouettes. Treat cloth and raised pieces separately. A subtle woven swatch can carry tone around folds.

> Preserve framing, silhouette, palette, motif count and positions. Clarify stitches and trim. Add restrained same-tone weave and soft satin folds. Keep negative space clear. No new seams, symbols or accessories.

Allow variation in folds and weave. For badges, lettering and identity marks, compare the result with the approved design at matching angles. Check count, outlines, orientation, spacing and negative space. If uncertain, keep the existing mark or show a separate close-up for the creator to decide. Sharper edges alone do not establish a match.

## Verify and hand off

Reload and compare decoded pixels outside the mask, geometry, UVs, normals, groups and bindings. Check skin, face, shared ornaments and previous edits. Follow [proportions and rework](proportions.md) to preserve repairs through another proportion save. Inspect both previews with saved parameters.

Share a [same-camera comparison](../../../../docs/static-compare.md) with occluders restored at close and ordinary distances. Note redrawn motifs, remaining artifacts, file-size changes and untested runtime shading or motion. Reassembly from source GLBs can overwrite local edits. Leave acceptance to the creator.
