<!-- SPDX-License-Identifier: Apache-2.0 -->

# Carry original eye makeup through motion

Use the [approved neutral views](../SKILL.md#preserve-the-approved-eyes) as the design reference. A forked inner line, a gap between wing tips or uneven lower lash spacing can identify the character. Mark such details per eye before changing surfaces. Compare the whole expression as well as the close-ups.

## Decide what needs to move

On a copy, inspect the face with hair in place, then isolate skin, lashes, folds, lids and eyeball parts in turn. Compare unlit base color with the shaded view. A single apparent stroke may cross painted skin and independent geometry.

- Separate the fixed socket line from a moving lid fold before transferring any stroke. Hide the brows to identify marks painted on skin. If a fixed mark stretches, check the underlying skin motion even when its UVs and texture are unchanged.
- If the existing surface can follow the lid, animate it with its original UVs and material. Retain a working independent liner even when another part needs repair.
- If a painted segment stays behind or stretches, transfer only the affected detail. When several surfaces form one stroke, capture them together to preserve the join.
- If the liner disappears only at certain weights or angles, check [contact with the moving lid](eye-eyelid-polish.md#eyelid-and-eyeliner-contact) before editing any texture.

## Transfer painted or split strokes

1. **Sample each eye.** Capture an orthographic unlit base-color pass with the relevant surfaces visible. Record the camera transform, projection bounds and image size. Use enough resolution to distinguish the finest tips. Exclude hair, sclera, iris, pupils and highlights. For a wing hidden or foreshortened in front, recover its missing span from the source UVs or a calibrated oblique view.
2. **Separate the strokes.** Trace the actual lid margins as guides. Combine position and local color to mask the upper liner, any crease and lower lashes. Follow the stroke junctions at the corners. Preserve soft opacity, split tips and negative space. Sample left and right independently. Inspect the isolated result for stray skin, blush and iris pixels.
3. **Fit the surfaces in neutral.** For each vertex of a fitted lash strip, project its rest position through the capture camera into image coordinates and normalize to UVs, accounting for image origin. Use separate upper and lower strips where their motions differ. Keep those UVs fixed as the strips move. Attach each crease to the surface that follows its original motion. Keep the lid that covers the eye opaque.
4. **Match the material.** One working setup used straight alpha, sRGB color, the same sampled image for MToon base and shade, and alpha blending without transparent depth writes on the lash strips. Check the actual export for darkened edges, skin halos, sorting against hair and changes under side light. Avoid applying the color conversion twice.
5. **Check the replacement.** Toggle old and new strokes separately. Remove or mask only the confirmed duplicate on the working copy. Protect neighboring blush, eyebrows, lash roots and shared UVs. Recheck neutral with hair restored before proceeding. A generic curve or a row of evenly spaced triangles can close correctly while losing the original strokes.

## Fit the motion

Move the stroke center with the posed lid margin. Control the distance of each edge from that center separately from lid travel. This preserves the thickness profile when the opening narrows. Tune the ordinary blink and smile arcs independently. If the tips flatten into the line, reduce compression locally. Fit the lower lashes to the lower lid and keep the iris and highlights on their own gaze motion.

For a clipped wing, compare the liner alone, liner with the posed lid, then the full face at the same weight and camera. If adding the lid cuts a notch, adjust depth locally in the affected key and taper the offset to zero. Check the other eye and both profiles for a floating tip or a speck over the hair. Preserve the rest of the key, including the smile mouth in `happy`.

## Verify the export in motion

In Studio Tab 6, use the full model for acceptance. For first builds and rebuilds check the following cases. For a local edit repeat the affected cases and any linked expressions.

Check ordinary blinks and smiles separately. With the camera and zoom fixed, compare the liner's thickness, tapered tips and wing shape at neutral, half weight and full weight. Check the neutral wing against the approved source too. A notch present at every weight can disappear from a change map.

For a visible change in [lash weight](expression-style.md#lash-weight), sample the same section of each eye's main stroke in the exported views. Measure across the stroke, perpendicular to the curve, at a few points away from tips, forks and highlights. Compare typical widths in pixels when the edges are clear. If obscured, use matching close-ups and describe what is visible. A large change calls for a design check. No fixed ratio determines acceptance.

With physics off, toggle between neutral and each wink at the same camera. Check both temples. A hair tip that shortens only on the closing side can reveal skin moving in front of it. Isolate the lid and surrounding skin on a diagnostic copy before changing the hair. If hair or accessories obscure either corner, temporarily hide them to inspect both corners through blinks and smiles. Restore the full styling at the same poses to verify overlap and depth.

| View or action | What to compare |
| --- | --- |
| Neutral and return to center | Match the reference on both sides. Look for lost forks, filled gaps, changes in lash spacing or eye opening, and shifted irises or highlights. |
| Blink, each wink and reopening | Pause halfway, just before closure and at full weight. Look for sudden thinning, double lines, stationary remnants and corner slits. The other eye stays at rest during a wink. |
| Smile, relaxed and other lid-changing emotions | Follow both corners through intermediate weights. Preserve the intended opening at each endpoint. At intended full closure, no sclera, iris or highlight should show. Check relevant blink combinations. |
| Front, both obliques and slightly below | Check contact, wing depth and sorting with hair restored. Repeat the [gaze checks](../SKILL.md#gaze) through different openings. |

Save paired frames with the source and candidate versions, view, expression weight and gaze. A source may only provide neutral. Judge new poses by continuity of the original details, lid contact and coverage. Identify any remaining discrepancy or unverified view explicitly.
