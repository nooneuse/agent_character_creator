<!-- SPDX-License-Identifier: Apache-2.0 -->

# Eye Sclera Leveling, Smooth Curtain Eyelids & Moving Crease Polish

Choose a section that matches the observed symptom. Use the [approved eyes](../SKILL.md#preserve-the-approved-eyes) to judge the result. The dimensions, shapes and views below describe particular models. For an authored model, start with [local polish](../SKILL.md#choose-the-starting-version). Run any script on a working copy with separate outputs.

---

## 1. Pre-Expression Eye Sclera Step Fix (`blender/fix_eye_sclera.py`)

### Identify the visible surface
Inspect neutral from both 45° views with the same framing. In a diagnostic copy, isolate the iris, lash and face meshes to find which surface actually forms the eye white. Confirm the depth at several points along either side of the iris. The visible white can belong to a separate object or be part of the face mesh. Use the actual eye bounds and front direction. The script assumes the assembled model faces `−Y`.

### Diagnose and verify the automatic pass

```bash
BLENDER --background --python-exit-code 1 --python blender/fix_eye_sclera.py -- \
  --blend projects/<id>/work/character_vrm_ready.blend \
  --inspect-only --out-report-json projects/<id>/work/qa_eye_depth_before.json \
  --out-qa-before projects/<id>/work/qa_eye_before.png
```

For a confirmed separate sclera, run on a copy of the clean input, omit `--inspect-only`, and add `--backup-blend .../character_vrm_pre_eye_fix.blend --out-qa-after .../qa_eye_after.png`. Use a separate report path. If detection picked a highlight or lash, specify `--eye left IRIS_OBJECT SCLERA_OBJECT` and/or `--eye right IRIS_OBJECT SCLERA_OBJECT`. Use `auto` for the last argument to detect the sclera from a confirmed iris. The override still checks which mesh owns the sampled edge. Use `--restore-backup` only to retry from an existing clean baseline on a working copy.

- Review the iris and sclera names, edge sample counts, median and 90th-percentile depth gap, intersections and actual vertex movement. The default depth target is about `0.6 mm` behind the iris, with at least `1.2 mm` clearance around the sampled iris surface and a `1.5 mm` default P90 screening threshold for the curved perimeter. These are measurement guides. Use matching views to judge visible continuity on the current character.
- `within_target_range` means the starting samples meet the numerical checks. `auto_candidate` permits a trial. `manual_required` covers sparse or ambiguous samples, shared face geometry, existing keys, or attempted repair with zero movement, an unverified surface or an iris intersection. A safe displacement with a residual P90 gap is saved as `repaired_with_warning`. Inspect the before/after oblique views before adopting it. Write mode exits with code 2 and leaves the Blend and VRM intact when either side needs manual work. If the visible step persists, continue with the manual route even if the report passes.
- Check exported VRM neutral from front and both 45° views for a continuous eye-white surface and original iris outline and highlights. At `blink=0.50`, the iris opening should narrow cleanly. Require full coverage at `blink=1.00` and on the closing side of each full wink. For emotions, check the intended opening. Save paired before and after close-ups.

### Repair manually in Blender

1. If the existing sclera has enough topology, isolate its visible faces in Edit Mode and bring them toward the iris with proportional falloff. Anchor the ring at the lid and skin junction, keep coincident UV seams together, and keep the surrounding makeup and lashes out of the selection. Measure against the actual iris perimeter at several heights and keep the white just behind it. Check the center and both sides for occlusion.
2. For a coarse recessed eye well integrated into the face, use a small smooth quad patch that follows the iris curve. Extend it just behind the iris and tuck its edges behind the lash and skin rims. Taper depth around both corners to avoid a pale sliver. Match the original eye white with a dedicated MToon material whose base and shade colors agree.
   Limit how far the hidden edge can recede against the actual eye socket. Verify the exported head from both near-profile views with the temples, ears and back of the head in frame at neutral, half blink and full closure. Check that the patch stays inside the head silhouette throughout. If a thin point appears outside it, isolate the patch and bring the hidden edge back inside the eye socket across Basis and the affected keys. Recheck the iris clearance afterward.
3. Reuse the existing eye region's armature weights. On an authored model, preserve the existing keys and binds. For a patch, add keys that follow the bilateral and unilateral blink, happy and relaxed where applicable, and bind them as VRM morphs. Verify intermediate weights and surprised if it changes the eye opening. For an edit of an existing keyed surface, propagate the local correction across its affected keys.
4. Refresh the pre-expression backup from the verified fix only when working **before** expression authoring. When polishing an authored model, back up and edit a copy of that version. Verify the exported model and its 13 expression binds before registration.

---

## Lid coverage and creases

First compare the confirmed image with the neutral image to identify the intended opening. A fixed socket mark, moving lid fold and lash may share one texture. Isolate the relevant layers and preserve each mark's observed behavior. Do not erase textural lines indiscriminately.

If the existing lid cannot cover the eye, test a small surface under the upper rim on a copy. Match the surrounding skin, UVs, normals, bone weights and material response. Add per-pose deltas only for the intended motion on each side. A hidden patch in neutral must not cover an open expression. A closed pose must cover both eye corners from oblique views. Do not infer which poses close the eyes from their preset names.

## Eyelid troubleshooting

### Isolate the defect before editing

Reproduce the first bad frame in a diagnostic copy. Lock the camera, lighting and expression weight. Hide the lid patch, crease, lashes and eye surfaces one at a time. Compare the same view with a uniform material. Choose the smallest repair supported by the result.

- **Skin crosses the iris partway through a smile.** If neutral and ordinary blink are clean, compare `happy` around 0.30–0.65 with `blink` at a similar opening. Inspect a section through the evaluated iris, sclera, socket and lids. When the eye retreats behind socket skin too early, tune the affected key so the iris and white contract toward the smile rim while retaining depth through the transition. Recheck full coverage. Leave the accepted neutral seam alone.
- **A dark edge near the nose survives hiding the lid and crease.** If uniform shading removes it, inspect the corresponding face UVs for baked shadow. Sample the adjacent skin in the affected pose, preserve the natural socket gradient and retouch only the confirmed area. Compare base and shade under identical lighting on both sides. For a geometric ridge, use [the contact checks](#hard-edge-where-the-eyelid-meets-the-face).
- **A painted lower lash looks right open but leaves a ghost when closed.** Compare both neutral obliques before erasing anything. A single stroke can span independent geometry and painted skin. Preserve useful detail. If the skin cannot carry it under the lid, try isolating just that stroke on a small local layer that follows the face. Remove the duplicate only where needed. Bind the layer to blink, the corresponding wink, relaxed and happy as applicable. Check the exported transition for doubling, flicker, traces at closure and missing strokes when reopened.

### Continuous upper eyeliner through the blink

- Start from the original upper eyeliner in neutral. Preserve its mesh and UVs. Match each drawing’s stroke thickness and outer wing through the transition. Compare the front projection in the same framing. Briefly isolate the original liner if needed to distinguish it from the lighter fold above it.
- Fit the liner to the measured rim of each target. Inspect taper, thickness and curvature separately for each eye. Tune compression against the original silhouette and keep the horizontal span where the corners already seat cleanly.
- Check the inner third as the eye closes. Preserve its natural taper and enough thickness for an unbroken liner. Correct excessive thinning on the original liner locally, with a smooth falloff into the corner. Verify that skin at the upper and lower lid joins still blends into the face.
- Scrub continuously from open to closed, pausing at half-blink and near closure under matched framing. Check that the outer wing and thickness taper transform continuously with no sudden silhouette change. Check front, both 45° angles and slightly low for full closure, crisp contact, no open corner slit, no sclera or iris poking through, no skin intersections and no floating line. Repeat on the closing side of each wink. Check full closure for emotions only where the approved drawing shows it. For open eyes, verify the intended aperture first, then test the blink interaction separately.

### Eyelid and eyeliner contact

Inspect front, both 45° views and a slightly low camera at `blink=0.00/0.50/1.00`. Isolate the moving crease, lash and lid as needed. Measure along the local depth against the **evaluated** lid at several points, including both corners, for each key. A gap can be hidden head-on.

Project the liner or crease onto the moving surface in each affected key, including single-eye blink. For a thin overlay, try `0.12–0.35 mm` in front of the lid as a starting clearance, then tune locally and smooth along the curve. Measure this separately from the vertical gap between the crease and lash. Accept when the eyeliner sits flush from a low or oblique angle, tracks the lid and shows no flickering intersections.

### Old liner and lid surfaces cross at the corners

Scrub from half-blink to full closure (e.g. `0.50 / 0.75 / 0.90 / 1.00`) from front and both 45° views. Isolate the original eyeliner and each moving lid in turn. The transition can reveal a strip even when both endpoints look clean.

Increase lid overlap locally at the affected corner, tapering along the rim. Retract redundant fragments or an old crease behind the moving surface with a smooth corner falloff. Keep the original primary eyeliner attached to the moving rim. Keep the remaining iris visible during partial closure and protect the cheek blush.

If a mark survives with the lash meshes hidden, inspect the face texture at that point. Compare an unedited close-up at the same blink value to identify intentional eyeliner or lower lashes. Protect their mesh and painted UV regions and retouch only confirmed stray marks. Check the lower-lash silhouette and detail at each pose where it should stay visible. Accept when neither corner flashes old liner, a slit or crossed contours during the sweep. Cross-check both single-eye blinks and `happy=1.00`.

### Hard edge where the eyelid meets the face

Compare `blink=0.50` and `1.00` under identical framing. In a diagnostic copy give the skin and curtain the same diffuse color, then compare with both set to the same unlit color. A ridge that survives the diffuse test and disappears unlit points to a change in surface angle or normals. Also compare the skin and curtain colors where they overlap.

Anchor the upper edge close to the same facial contour through the blink. Project the upper rows onto the face and match the local tangent so the patch merges gradually above the lid. Match the surrounding MToon base and shade tones. For a residual edge, feather only the top strip where Web Studio composites it cleanly. Keep the eye-covering area opaque. Accept when front and oblique views show a gradual transition, and the exported VRM has no halo, hair sorting artifact or lost eye coverage.

If the lower lid bulges, bring the rows below the closing rim toward the posed cheek and ease them into its tangent. Keep the rim seated under the primary eyeliner. If the boundary is a color seam, match the local cheek and blush in the MToon base and shade textures. Evaluate shape and texture changes separately so the source of any improvement or regression remains visible.

For a local repair, work on a copy of the accepted Blend and save its paired VRM and QA images. Compare matching close-ups at half-blink, near closure and full closure, and scrub between them in the exported VRM. Keep the change only if the target edge visibly improves, coverage stays intact, no fragments appear and the intended lash details remain visible. If a failing change was registered, restore the accepted Blend, VRM and matching QA and re-register the assets against the current revision.
