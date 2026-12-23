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
| Hair or folds have dark streaks | Compare `normals.png` with shaded and unlit views in 同帧诊断. Check whether marked areas coincide with visible artifacts. Preserve intentional shading and record relevant follow-up for assembly. |
| A root sticks to a sleeve, a strap twists behind the body | Check `oblique.png` and `components.png` with the relevant mesh in `report.json`. Distinguish a shared vertex from a designed attachment. |
| Similar extra parts appear on multiple candidates | Compare the count and root location against the source views. Identify shared input issues before requesting another draw. |

In [Astra's case](../../../../docs/astra-retrospective.md), one wing lost its front surface under culling and shared a single vertex with a sleeve. Those observations require different checks. After a repair, repeat the affected views and inspect surrounding geometry for new intersections. A clean report alone cannot establish correct motion.

## Printed detail or separate object?

Compare the design with oblique and profile views. Look for intended thickness, silhouette, attachment and independent motion. A printed planet and a dangling charm can share the same outline from the front. Check the connected surfaces in isolation. A separate island alone does not justify deletion. If intent is uncertain, show the user both interpretations.

When a repair is in scope, keep the original and try the fix on a copy. Check that the underlying surface is intact, compare retained geometry and inspect the same angles again. Preserve the original design reference for details deferred to painting.

## Register the repair for later stages

Use a fresh slot, the actual source slot and the current revision. Example for a local repair:

```sh
python3 -m server.cli asset-register --id demo --slot candidate_body_03 --file "body-repair.fbx" \
  --meta '{"source_slot":"candidate_body_02","repair":"Removed raised print geometry. Kept the clasp.","texture_handoff":"Paint the motif on the belt.","rig_handoff":"Keep the charm separate from the belt for motion."}' \
  --expected-revision 12
```

Keep each note short and omit unused fields. The three text fields live in `source_meta`. Stage 3 quotes all three, Stage 4 texture tasks quote the painting note, and Stage 5 rigging tasks quote the motion note. Only the selected version contributes. When revising again, review the previous notes and include those still applicable. Avoid links, credentials and commands. Check the returned metadata and revision before handing off.
