<!-- SPDX-License-Identifier: Apache-2.0 -->

# Optional expression generator

Use this route for a [first build or requested rebuild](../SKILL.md#choose-the-starting-version) when the input fits the generator. It writes the input Blend and creates a new set of expressions. For local edits, stay on the approved authored version.

## Check suitability

`blender/expressions_vrm.py` groups head objects using vertex counts and world bounds. Check its assumptions against the current model. A dense eyeliner can outrank the face in vertex count. A merged head may contain both irises without separate eye objects. Inspect the actual surfaces before relying on automatic labels.

For a compatible model the generator uses the following techniques. Adapt them to the character if you need a custom pass.

- **Lids**. Iris bounds locate the opening more reliably than a long lash wing. The generator uses a smooth curve and a welded graph to avoid interpreting UV seams as lid edges. Inspect lash contact during closure and blink overrides when emotions already close the eyes.
- **Lips**. On a pre-cut oral pocket, tracing upper and lower walls along connected surfaces avoids cutting across overlapping rims with a height threshold. A joined seam may need new inner walls. Check the visible opening and the oral material from below.
- **Measurements**. The script prints `Mouth stretched faces (aa=1.0)` for a fixed world-space region. A zero count alone cannot confirm coverage. Inspect the actual lip region and investigate visible stretching even if the log is clean.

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
