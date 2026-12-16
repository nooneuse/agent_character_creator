<!-- SPDX-License-Identifier: Apache-2.0 -->

# When segmentation and intended motion disagree

## Blender stops with “Cannot apply to a multi user”

If inspection shows two separate objects but group export stops while applying transforms, check whether multiple nodes reference the same mesh data. In a local test two named nodes referencing one mesh produced an inventory and both views, then failed on export. With separate mesh data the same two assignments exported successfully.

Keep the accepted input. On an editable copy, make the affected mesh data single-user if appropriate. Preserve transforms and names, then recheck the inventory, assignments and exported coverage. Merging the objects could destroy the movement boundary.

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
