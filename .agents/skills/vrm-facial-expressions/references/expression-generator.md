<!-- SPDX-License-Identifier: Apache-2.0 -->

# Face and mouth diagnostics

## Inspect a copy

Run this optional check on the input copy or an authored scene. Give the report its own staging path.

```bash
BLENDER --background --python-exit-code 1 --python blender/fix_eye_sclera.py -- \
  --blend projects/<id>/work/character_vrm_ready.blend \
  --inspect-only --out-report-json projects/<id>/work/face_inspection.json
```

- Check `mouth_aa.mesh` against the visible face. The candidate uses frontal extent in world X/Z. Comparable shells require review. The assembled face should look toward −Y with +Z up.
- When a separate iris is missing, `eyes[].iris_candidates` may locate connected patches on the face by seed vertex and world bounds in metres. Verify them visually. They stay manual and have no automatic depth correction.
- For a relative `aa` key on the face, the inspector samples faces touching vertically moving vertices in the lower front region. Compare `motion_bounds_m` with the resting lip rims. Check `sampled_faces` and inspect `stretched_face_indices` on that Blend. Flags retain the existing vertical span thresholds of 6 mm and 2.5 times the resting span, both exceeded at full weight.
- `not_sampled` has a null stretch count, as expected before authoring. `inconclusive` means the strongest vertical motion falls outside the region, for example on the chin. Even a sampled zero needs a visual check of the opening. Inspect separate lip pieces, oral surfaces and custom key setups directly.
