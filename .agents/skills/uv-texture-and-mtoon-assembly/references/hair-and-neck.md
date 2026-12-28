<!-- SPDX-License-Identifier: Apache-2.0 -->

# Hair silhouette and visible gaps

Use the Stage 4 hair and neck sheets. Compare the approved design or the user's annotated line with the same angle. Record the character's side, camera and visible layers. For a review-only request, report evidence, options and missing views. During production, use the same views to verify your fixes.

## The hairline looks high or the silhouette feels wrong

- Trace the root, main arc, fork and tip from front, profile, above and rear oblique. Check whether light or transparent texture makes a solid strand look absent. Restore outer locks before judging the final outline.
- If moving a root would disturb a good tip or accessory, try a localized curve adjustment on a copy. If the silhouette is right but the scalp shows through from the side, examine the existing inner layer. A small extension under the outer locks can cover the opening. Evaluate shell thickness, scalp clearance and the folded edge independently. Keep ear and horn cutouts and space for moving hair.
- For a white interior, inspect the actual UV sample, face orientation and inner surface. Check pale fur, highlights and shared pixels before any color correction. Verify from below and at normal distance.

## Neck contact and profile

Compare saved and proposed proportions on the same mesh. Inspect both ears, jaw, nape and collar with occluders restored, then isolate parts to locate the exposed edge. A hole visible only with outer hair hidden may be harmless in this pose. Recheck moving occluders later.

- **Contact.** Verify the selected neck rim and head surface. Vertical rays can hit across a gap. Inspect signed distances, misses and the view from below. If the opening tracks head offset or pitch, evaluate alignment first. If only the neck ends too soon, try extending its existing boundary into the head while preserving the silhouette.
- **Profile.** Before editing, switch off the rays and trace the intended skin contour on both profiles, from inside the collar through the nape to the base of the skull. Use the character's design and preserve intentional space behind the head. If the contour steps inward then flares abruptly, try blending the turn across several rows of vertices, tapering the edit toward the sides. Check UV continuity, normals, jaw and collar clearance.
- Compare both profiles at eye level and slightly from below (azimuth ±90°, elevation −10°), then rotate a little in either direction. Use the [illustrated cases](../../../../docs/assembly-inspection.md#头颈案例) to distinguish contact from shape. Report both, including any obscured areas.
- In the [Astra case](../../../../docs/astra-retrospective.md), a broad patch flattened wispy hair. Extending only the neck kept the tips distinct. For an actual missing back surface or exposed waist cavity, inspect the intended opening from underneath before considering a fitted inner surface. Do not apply character-specific mesh IDs or dimensions to another model.

For an authorized repair follow [proportions and rework](proportions.md). Preserve material assignments, `Tex_*` collections and `acc_texture_group` / `acc_physics_group` attributes. Compare before and after at matched framing with all parts visible. Recheck turns, nods, hair motion and high collars on the rigged result.
