<!-- SPDX-License-Identifier: Apache-2.0 -->

# When segmentation and intended motion disagree

## Several named parts share one mesh

Repeated ornaments can have different positions and motion while referencing the same glTF mesh. Use each node's inventory name and bounds. The color-ID renderer, group exporter and assembly importer isolate shared mesh data in memory before editing it. Keep the original GLB and assign each part independently.

If two parts still look identical, check the visible angles and their individual bounds. Verify that an offset moves only its intended part and that both names survive in the classified scene. For an older export that failed with “Cannot apply to a multi user”, retry with the updated scripts and the original input after checking overwrite impact.

## One mesh crosses a motion boundary

Check whether the surfaces must move together. A shirt and a loose skirt can share an artist's seam while needing separate weights. A continuous outfit may need a local split along an existing boundary. Check seam continuity before and after, then verify opening under movement during rigging. Do not permanently weld separately moving parts for a shared texture.

## A cuff, fingertip or tiny island is difficult to identify

Compare the part in isolation with the full limb, including the back view. A nail may be separate from its finger. A small connected island may be a deliberate surface. Check the opposite side and distant fragments before assigning an entire object to a hand or sleeve. Keep ambiguous labels sparse. A garment spanning the chest and both cuffs cannot take a single sleeve label.

## Decorations float or appear detached

Check depth from oblique views. A rigid pin, a dangling charm and an intentionally offset ornament have different attachment requirements. For an unintended gap on a separate rigid piece, try a small reversible translation in the draft:

```json
{"part_nudges": {"body__ornament": [0, 0, -0.002]}}
```

This is an example offset, in glTF metres (+X right, +Y up, +Z front). The Blender inventory uses Z-up. Verify axes in the actual scene. Preserve other offsets and compare both profiles and the attachment after export. For intended motion, note the parent piece and expected relationship for [attachment tracking](../../../../docs/attachment-tracking.md).

## A skirt and lining use the same texture

Decide which layers should swing, follow the body or stay attached to another piece. The [Astra review](../../../../docs/astra-retrospective.md) illustrates why a clean static seam alone is insufficient. Preserve the default skirt `center = hips` and check walking and stationary side-to-side dragging during Stage 5.
