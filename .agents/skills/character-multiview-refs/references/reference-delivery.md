<!-- SPDX-License-Identifier: Apache-2.0 -->

# Reference cleanup and delivery

Use these optional local operations when the source images need alignment or minor repair. Run Blender as a separate process from the repository root. Set `BLENDER` to its executable, `src` to a directory of slot-named PNGs and `out` to a fresh working directory outside approved inputs.

## Alignment and overview

```sh
"$BLENDER" --background --factory-startup --python-exit-code 1 --python blender/align_views.py -- align \
  --view "head_front=$src/head_front.png" --view "head_left=$src/head_left.png" \
  --view "head_back=$src/head_back.png" --view "head_right=$src/head_right.png" \
  --view "body_front=$src/body_front.png" --view "body_left=$src/body_left.png" \
  --view "body_back=$src/body_back.png" --view "body_right=$src/body_right.png" \
  --out-dir "$out" --overview "$out/overview.png"
```

The default 900 × 1200 canvas is adjustable. The tool fits each image independently. A long tail or extended sleeve can change the fitted scale. Compare eye lines, chin, waist, ankles and framing before registering individual images. Blank overview cells can mean missing inputs.

## Mirroring and neck remnants

For a nearly symmetric pair, try `mirror` on a copy. For a residual jaw above the back collar, consider `transplant-neck` only if the front and back cuts line up. Verify collar details, skin color, hair and silhouette before keeping either result.

```sh
"$BLENDER" --background --factory-startup --python-exit-code 1 --python blender/align_views.py -- mirror \
  --input "$src/body_right.png" --output "$out/left-trial.png"
"$BLENDER" --background --factory-startup --python-exit-code 1 --python blender/align_views.py -- transplant-neck \
  --front "$src/body_front.png" --back "$src/body_back.png" --output "$out/back-trial.png"
```

## Interrupted generation

On interruption recover any submitted work first. Keep good views and continue with local corrections or other requested views that are still possible. Respect rate limits. If a view still needs generation, offer the missing view and a practical way to finish it. Check live channel and upload scope before switching providers, sending files or adding paid work. Ask only for missing permission.
