<!-- SPDX-License-Identifier: Apache-2.0 -->

# Optional expression generator

Only use this to seed an editable copy for a [first build or requested rebuild](../SKILL.md#choose-the-starting-version) when the input fits the generator. Do not publish the result before the character-specific art comparison and motion checks. It writes the input Blend and creates a new set of expressions. For local edits, stay on the approved authored version.

## Inspect a copy

Run this optional check independently of the generator, including on an Agent-authored scene. Give the report its own staging path.

```bash
BLENDER --background --python-exit-code 1 --python blender/fix_eye_sclera.py -- \
  --blend projects/<id>/work/character_vrm_ready.blend \
  --inspect-only --out-report-json projects/<id>/work/face_inspection.json
```

- Check `mouth_aa.mesh` against the visible face. The candidate uses frontal extent in world X/Z. Comparable shells require review. The assembled face should look toward −Y with +Z up.
- When a separate iris is missing, `eyes[].iris_candidates` may locate connected patches on the face by seed vertex and world bounds in metres. Verify them visually. They stay manual and have no automatic depth correction.
- For a relative `aa` key on the face, the inspector samples faces touching vertically moving vertices in the lower front region. Compare `motion_bounds_m` with the resting lip rims. Check `sampled_faces` and inspect `stretched_face_indices` on that Blend. Flags retain the existing vertical span thresholds of 6 mm and 2.5 times the resting span, both exceeded at full weight.
- `not_sampled` has a null stretch count, as expected before authoring. `inconclusive` means the strongest vertical motion falls outside the region, for example on the chin. Even a sampled zero needs a visual check of the opening. Inspect separate lip pieces, oral surfaces and custom key setups directly.

## Check suitability

The optional generator uses separate eye objects and a fixed mouth template. It stops before saving if it cannot locate the required features or confirm mouth sampling. For other layouts, author directly on a working copy. The generator also records the Blend-side measurement in `vrm_preview_check.json` as `mouth_aa`.

For a compatible model the generator uses the following techniques. Adapt them to the character if you need a custom pass.

- **Lids**. Iris bounds locate the opening more reliably than a long lash wing. The generator uses a smooth curve and a welded graph to avoid interpreting UV seams as lid edges. Inspect lash contact during closure and blink overrides when emotions already close the eyes.
- **Lips**. On a pre-cut oral pocket, tracing upper and lower walls along connected surfaces avoids cutting across overlapping rims with a height threshold. A joined seam may need new inner walls. Check the visible opening and the oral material from below.

## Run on a working copy

The conventional backups are `work/character_vrm_pre_eye_fix.blend` before eye work, `work/character_vrm_pre_expressions.blend` after any eye corrections, and `work/character_vrm_pre_eyelid_fix.blend` before a curtain pass. The generator leaves an existing expression backup in place. Verify its version before reuse. Keep older backups separately.

Replace `BLENDER` with the executable and `<id>` with the project ID. Set `--blend` to the verified working copy and direct outputs to staging paths if the example paths contain accepted artifacts.

```bash
BLENDER --background --python-exit-code 1 \
  --python blender/expressions_vrm.py -- \
  --blend projects/<id>/work/character_vrm_ready.blend \
  --backup-blend projects/<id>/work/character_vrm_pre_expressions.blend \
  --out-vrm projects/<id>/exports/avatar_preview.vrm \
  --out-vrm-check-json projects/<id>/work/vrm_preview_check.json \
  --out-qa-image projects/<id>/work/expressions_13_grid.png
```

Inspect the generated sheet and report, then [verify the exported result](../SKILL.md#verify-the-exported-result). Use [eye corrections](eye-eyelid-polish.md) only if the model needs them.
