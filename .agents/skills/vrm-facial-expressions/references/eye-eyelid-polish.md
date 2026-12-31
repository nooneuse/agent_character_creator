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

## 2. Smooth Quad Curtain Eyelids & MToon Shade Sync (`blender/fix_eyelid_curtain.py`)

### Symptoms
1. **Wavy / zig-zag upper eyelids on close**: Coarse diagonal Tripo upper-lid triangles drop unevenly during `blink` (`-11 mm` to `-27 mm` jumps across adjacent vertices), warping painted double-eyelid creases into zig-zag waves.
2. **Gray-brown smeared rim band above closed lashes**: Open-eye upper rims contain baked ~`1–2 mm` dark eyelash / socket ambient shadow that stretches into a `10–15 mm` muddy curtain when closed.
3. **Hidden shade-texture bleed**: Replacing `Mtoon1BaseColorTexture.Image` alone leaves `Mtoon1ShadeMultiplyTexture.Image` pointing to the uncleaned original `tripo_base_color_*` image, causing dark gray bleed in shadow areas.

### Solution & Architecture (`blender/fix_eyelid_curtain.py`)
Try a curtain on a copy if the existing lids cannot cover the eye cleanly. This script treats `happy` and `relaxed` as closed poses. If either expression keeps the eyes open, preserve its intended opening with a local edit. Use `--restore-backup` only after confirming the pre-eyelid backup belongs to this expression version.

```bash
BLENDER --background --python-exit-code 1 \
  --python blender/fix_eyelid_curtain.py -- \
  --blend projects/<id>/work/character_vrm_ready.blend \
  --backup-blend projects/<id>/work/character_vrm_pre_eyelid_fix.blend \
  --crease-style moving_crease \
  --out-vrm projects/<id>/exports/avatar_preview.vrm \
  --out-vrm-check-json projects/<id>/work/vrm_preview_check.json \
  --out-qa-before projects/<id>/work/qa_eyelid_before.png \
  --out-qa-after projects/<id>/work/qa_eyelid_after.png
```

Key engineering invariants inside `fix_eyelid_curtain.py`:
1. **Dual MToon Texture Sync (`_assign_mtoon_base_and_shade_image`)**:
   - Always update BOTH shader nodes (`Mtoon1BaseColorTexture.Image`, `Mtoon1ShadeMultiplyTexture.Image`) AND Blender VRM Add-on properties (`mat.vrm_addon_extension.mtoon1.pbr_metallic_roughness.base_color_texture.index.source` and `...mtoon.shade_multiply_texture.index.source`), clearing `NormalTexture` on flat/smooth curtain & crease addons (`clear_normal=True`).
2. **Calm Upper-Lid Skin (`_calm_skin_upper_eyelids`)**:
   - Replaces coarse Tripo upper-lid vertex drops on `skin_obj` (`blink`, `blinkLeft`, `blinkRight`, `happy`, `relaxed`) with a tiny smooth micro-settle (`-1.8 mm` / `-1.2 mm` / `-0.5 mm`), strictly leaving lower-eyelid and mouth/cheek vertices untouched.
3. **Smooth `28×16` Quad Curtain Eyelids (`head__eyelid_curtain_l`/`r`)**:
   - Samples clean forehead skin color above both eyes (`skin_rgb`) to generate a packed `256×256` `sRGB` image (`eyelid_curtain_skin_tex`) with pure sampled skin above `v >= 0.25` and subtle warm rosy shading near the bottom lash line (`v -> 0`), using `Alpha Mode = OPAQUE` (avoids Three.js transparent sorting artifacts with hair bangs).
   - **`Basis` (open eye)**: BVH-raycasts `skin_obj` and parks cleanly behind the skin rim (`+2.4–3.0 mm` in `+Y`, completely invisible when open).
   - **Closed poses (`blink`, `blinkLeft`/`Right`, `happy`, `relaxed`)**:
     - Tracks the original upper eyeliner's posed rim down to `z_lash - bot_margin` (`1.4 mm` for `blink`/`relaxed`, **`3.6 mm` for `happy`** so inner smile corners leave zero gap into the dark socket!).
     - Clamps depth behind the closed lash ribbon (`y >= y_lash + 0.50 mm` smoothly blended over `dz_above_lash <= 4.0 mm`) so black closed lashes always render crisply in front.
     - Tucks identified secondary eye geometry where it would poke through the lid in closed poses. Keep the primary eyeliner in front of the lid through the whole motion.

---

## 3. Static Crease Erasure & Cheek-Blush / Eyebrow Red-Line Protection

The `moving_crease` pass softens a band of face texture. Before using it, [isolate the defect](#isolate-the-defect-before-editing) and compare the original open eye. Only erase a confirmed duplicate of a moving fold. Protect the fixed socket line (眼窝线) and other intentional makeup, even inside the band. If the strokes overlap, use a targeted repair.

### Pitfall Avoided: Lower-Lid / Cheek Blush Sawtooth Cutoff
- Checking only eye bounding-box `z_min` catches ~120 lower-eyelid / upper-cheek triangles, painting flat forehead skin across the upper cheek blush and carving an abrupt sawtooth line right beneath both eyes!

### Mandatory Guardrails (`_erase_static_skin_crease_texture`)
1. **Strict Polygon Lower Bound**: After assigning `side_idx` (`left` / `right`), skip any polygon with `poly_z_max < z_upper(poly_x) - 0.0035` (`3.5 mm` below the eye's actual upper rim curve at that X).
2. **Per-Pixel Lower Smooth Gate (`wz_lo`)**:
   - Compute `z_above = wz_px - z_upper(wx_px)`.
   - Fade out downward via `tz_lo = clip((z_above + 0.0030) / 0.0020, 0, 1)` -> `wz = wz * wz_lo`. Verify the actual edited pixels against the original blush and lower lashes.
3. **Upper Eyebrow Guard**: Fade out upward across `z_above ∈ [7.2 mm, 10.2 mm]` and hard-clamp `wz = 0` at `wz_px >= z_brow_min - 4.5 mm`.
4. **Column-Wise Forehead Tone Preservation**: Sample clean skin RGB per X column right above `z_upper(x) + 9.5 mm` and horizontally smooth before blending over UV triangle pixel boxes (with `+2 px` seam padding).

---

## 4. Crease Modes (`moving_crease` vs `clean`) & Anti-Whisker Open-Eye Arch

### Mode A: `--crease-style moving_crease` (example for a visible fold)

Use this example only when the source fold matches the proposed shape. Preserve a working original crease. If it spans painted skin and geometry, consider [transferring its strokes](eye-makeup-transfer.md#transfer-painted-or-split-strokes). Leave eyes without a crease that way.

1. **Park Static 3D Crease Fragments (`_find_upper_crease_meshes`, `_park_upper_crease_meshes_permanently`)**:
   - Auto-detect small `Tex_head` meshes sitting between mid-eye and `z_brow_min - 4 mm` that do **not** have a `blink` key (e.g., `head__tripo_part_108/109/133/135/136/137`; verify solid `skin_obj` exists behind them) and shift them `+8.0 mm` in `+Y` across `Basis` and all shape keys.
   - Do **not** include iris (`part_96/97`) or highlight/lower-lash (`part_112/125/126/127/129/130`) meshes (they carry `blink` keys and sit lower).
2. **Build Smooth Moving Double-Eyelid Crease Ribbons (`head__eyelid_crease_{l,r}`)**:
   - `28×4` quad grid with dedicated `eyelid_crease_mtoon` material (`256×64` packed `sRGB` Gaussian crease line centered at `v = 0.5`, `(r0*0.80, g0*0.61, b0*0.63)` tapering smoothly to exact `skin_rgb` at all 4 UV edges, `Alpha Mode = OPAQUE`).
   - Clamp `np.maximum(0.0, np.sin(...))` before fractional powers to prevent `NaN` border pixels.
   - **Gentle Anti-"Catfish-Whisker" Open-Eye Arch**:
     - Inset horizontally from the lash span (`11%` inner, `9%` outer) so tails never droop outward past the eye.
     - Never follow jagged Tripo boundary peaks (`v715`-style local spikes create sharp outer kinks). Fit a broad, gentle quadratic arch centered over the iris (`peak_u = 0.48`, `z_peak = percentile(z_up_c, 92) + 2.4 mm`, drops `6.8 mm` inner / `5.6 mm` outer), enforce floor `z_up_c + 1.8 mm`, and smooth 3 passes.
   - **Full Expression Tracking**:
     - Closed keys (`blink`, `blinkLeft`/`Right`, `happy`, `relaxed`): BVH-raycast `curtain_obj` in that closed shape key along `z_lash + 2.4 mm * (0.45 + 0.55 * sin^0.5)`, hovering `0.12–0.35 mm` cleanly in front of the curtain.
     - Open emotion keys (`surprised`, `angry`, `sad`): track brow/lid tilts over `bvh_basis`.
     - Register all shape keys onto `AvatarArmature`'s `vrm1.expressions.preset`.

### Mode B: `--crease-style clean` (Optional Minimal Pure-Skin Closed Lids)
- Leaves open-eye 3D crease fragments and face texture untouched in `Basis`; extends the BVH-raycasted curtain up to `min(z_upper + 9.8 mm, z_brow_min - 4.5 mm)` in closed poses and tucks 3D crease fragments (`_tuck_upper_crease_meshes`) behind the curtain only when closed (`--crease-style soft_crease` adds a faint static closed-lid fold onto that curtain).

---

## 5. Eyelid Troubleshooting

### Isolate the defect before editing

Reproduce the first bad frame in a diagnostic copy. Lock the camera, lighting and expression weight. Hide the lid patch, crease, lashes and eye surfaces one at a time. Compare the same view with a uniform material. Choose the smallest repair supported by the result.

- **Skin crosses the iris partway through a smile.** If neutral and ordinary blink are clean, compare `happy` around 0.30–0.65 with `blink` at a similar opening. Inspect a section through the evaluated iris, sclera, socket and lids. When the eye retreats behind socket skin too early, tune the affected key so the iris and white contract toward the smile rim while retaining depth through the transition. Recheck full coverage. Leave the accepted neutral seam alone.
- **A dark edge near the nose survives hiding the lid and crease.** If uniform shading removes it, inspect the corresponding face UVs for baked shadow. Sample the adjacent skin in the affected pose, preserve the natural socket gradient and retouch only the confirmed area. Compare base and shade under identical lighting on both sides. For a geometric ridge, use [the contact checks](#hard-edge-where-the-eyelid-meets-the-face).
- **A painted lower lash looks right open but leaves a ghost when closed.** Compare both neutral obliques before erasing anything. A single stroke can span independent geometry and painted skin. Preserve useful detail. If the skin cannot carry it under the lid, try isolating just that stroke on a small local layer that follows the face. Remove the duplicate only where needed. Bind the layer to blink, the corresponding wink, relaxed and happy as applicable. Check the exported transition for doubling, flicker, traces at closure and missing strokes when reopened.

### Continuous upper eyeliner through the blink

- Start from the original upper eyeliner in neutral. Keep its mesh, UVs, thickness profile and recognizable outer wing through bilateral blink, both winks, relaxed and happy. Compare the front projection in the same framing. Briefly isolate the original liner if needed to distinguish it from the lighter fold above it.
- Translate the original liner the full distance to the lid rim, then compress its local height around that rim. Use the lid's flatter closing arc for regular blink and relaxed. Keep the smile arc for happy. Tune compression against the original silhouette and keep the horizontal span where the corners already seat cleanly.
- Check the inner third as the eye closes. Preserve its natural taper and enough thickness for an unbroken liner. Correct excessive thinning on the original liner locally, with a smooth falloff into the corner. Verify that skin at the upper and lower lid joins still blends into the face.
- Scrub continuously from open to closed, pausing at half-blink and near closure under matched framing. Check that the outer wing and thickness taper transform continuously with no sudden silhouette change. Check front, both 45° angles and slightly low for full closure, crisp contact, no open corner slit, no sclera or iris poking through, no skin intersections and no floating line. Repeat with single-eye blink, relaxed and happy. Accept the exported VRM after both visual checks pass.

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

---

## 6. Example views for eyelid review

Inspect `work/qa_eyelid_after.png` if generated for this pass. Pick relevant examples for the [Studio review](../SKILL.md#verify-the-exported-result).
1. **`Basis` (`blink=0.00`, `正面特写`)**. Compare each eye against its own neutral reference. Preserve the original contour, any folds and asymmetry. Check for added ghost lines or a jagged edge in the cheek blush.
2. **Half blink** (`blink=0.50`, front close-up). Check intended crease movement against the target. A moving lid fold follows the descending lid without leaving a second copy. Compare with neutral before removing any mark.
3. **Full blink** (`blink=1.00`, front and oblique). Check the socket line, brows and hair tips against neutral. Inspect the closed lash line for smears, exposed iris or side gaps. Keep the character’s original design if there is no lid fold.
4. **Happy**. Check the smile arc and both corners from the front and sides. For a closed smile, verify full coverage.
5. **Relaxed**. Verify that the lids settle smoothly at the intended height. Check for slits if the eyes close.

---

## Legacy eyeliner migration (optional appendix)

1. Start from a copy of the **current authored** Blend and export to a separate QA path. Capture neutral, half-blink, near closure and full-close before changing anything. If the current eyelids already close cleanly, preserve the existing face keys, lid coverage and shaders. Rebuilding expressions from the pre-expression backup is a separate operation that can discard earlier repairs.
2. Inspect the face shell, original eyeliner, new lids, crease and iris/sclera in separate visibility or color-ID passes. Hide hair and clothing in turn. If their color disappears and the background shows through the lid, inspect the opening in the face or lid in cross-section. If broken lines remain with the primary liner hidden, locate the crease, face texture, or intersecting patch that causes them. Compare with the source render before editing.
3. Pick the migration approach from what those passes show.
   - **Independent liner and sound lids**. Run `fix_eyelid_curtain.py --migrate-legacy-eyeliner --eyeliner-left LEFT_MESH --eyeliner-right RIGHT_MESH` on the working copy with the usual `--blend` and QA paths. Use the script for a first pass. A width or alignment failure calls for a local fit, with the temple end seated against the actual skin where it extends beyond the lid.
   - **Eye white and liner share a mesh, or the line is baked into the face**. Select or mask the actual liner geometry using the original UVs and visible neutral silhouette. Preserve the parked closed poses of sclera, iris, skin and unrelated fragments. If there is no separable surface, [transfer the original strokes](eye-makeup-transfer.md#transfer-painted-or-split-strokes) to a moving layer. Compare neutral against the source before continuing.
   - **Holes, folds or fragments upstream of the line**. Resolve coverage before adjusting the liner depth. Keep the top of the skin patch on the surrounding face contour in every key. Taper the shape change toward the attachment so the shell stays closed. Seat or rebuild the affected rim locally where pieces intersect. Hide the lash and check the whole lid again. Keep any solid area that covers the eye opaque.
4. Fit the original liner to the **evaluated** moving lid. Preserve enough original width to recognize the same eyes. Compress the vertical profile around a smoother closing arc and ease the offset through the tip. Raycast or project to the local skin and lid surfaces, then check sections with a low camera to catch a raised lip or clipped triangles. A fine pale stripe inside an otherwise continuous dark liner can be baked skin texels. Compare a uniform dark material in a diagnostic copy, then clean only affected liner UVs in a dedicated material if the defect is color.
5. Validate the working copy and exported VRM through the full blink, both winks, relaxed and happy. Compare the **width, thickness taper and wing** with neutral. In front, both 45° views and slightly below, look for complete lid coverage, correct contact, a smooth continuous edge, and no stray triangles, floating strips or intersections. Binary binds and a successful script run verify export, while the pose sweep verifies the migration. Keep a failed candidate in QA and preserve the original until a corrected version passes and its use is authorized.
