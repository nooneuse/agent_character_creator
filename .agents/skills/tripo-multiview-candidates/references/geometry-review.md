<!-- SPDX-License-Identifier: Apache-2.0 -->

# Visual comparison and geometry clues

If comparable previews are missing, use the Studio viewer or render under the same lighting with the standalone Blender worker. Set `BLENDER` to the executable and use fresh QA output paths.

```sh
"$BLENDER" --background --factory-startup --python-exit-code 1 --python blender/render_preview.py -- render \
  --model "$candidate" --output "$qa/body-02.png" --stats-json "$qa/body-02.json"
"$BLENDER" --background --factory-startup --python-exit-code 1 --python blender/render_preview.py -- compare \
  --inputs "$qa/body-01.png" "$qa/body-02.png" --output "$qa/comparison.png"
```

Compare proportions and features first. Use vertex/face counts, quad ratio and UV coverage to explain specific editing risks. Lighting and PBR highlights can change during Stage 4.

## A detail disappears or seems attached to the wrong surface

Run Stage 2 deep inspection or `python3 -m server.cli inspect-candidate --id <id> --slot <slot> --expected-revision <revision>`. Verify the slot and source hash in the [inspection report](../../../../docs/candidate-preflight.md).

| Symptom | Evidence to compare |
| --- | --- |
| Wing, hair or hem disappears from one direction | Compare double-sided and culled rows in `culling.png`. Inspect winding and intended thickness before changing normals. |
| A root sticks to a sleeve, a strap twists behind the body | Check `oblique.png` and `components.png` with the relevant mesh in `report.json`. Distinguish a shared vertex from a designed attachment. |
| Similar extra parts appear on multiple candidates | Compare the count and root location against the source views. Identify shared input issues before requesting another draw. |

In [Astra's case](../../../../docs/astra-retrospective.md), one wing lost its front surface under culling and shared a single vertex with a sleeve. Those observations require different checks. After a repair, repeat the affected views and inspect surrounding geometry for new intersections. A clean report alone cannot establish correct motion.
