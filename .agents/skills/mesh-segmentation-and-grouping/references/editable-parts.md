<!-- SPDX-License-Identifier: Apache-2.0 -->

# When parts in one group need separate edits

Start with the next edit. Can you isolate the surface to paint, adjust its weights, deform it or replace it without disturbing its neighbour? When in doubt, isolate the apparent part or select its faces. Inspect both the selection and what remains when hidden. Restore the full design for comparison. A colour-ID view shows what was separated. A connected surface can still span two editing needs.

## Keep, split or defer

- **Eyeliner and lashes.** A painted stroke can stay on the lid. Look in profile for raised roots or projecting tips. If the lid and lashes can blink together cleanly, they can stay continuous. When separate access helps preserve the makeup or replace a lash, try isolating the raised surface. It can share the face texture, material and fixed physics group. A fixed lash still needs to follow the eyelid during expressions.
- **Sleeve and torso.** If a loose sleeve needs different weights, try a short cut along the existing armhole edges. Check that the sleeve separates without taking the neck or torso with it. A fitted continuous sleeve may work with a smooth weight transition. Keep the attachment at the shoulder distinct from clearance at the cuff.
- **Crown and back hair.** Look for the transition from a stable root to a swinging length. Try isolating the long section below the braid or tie. Check that the crown stays intact and mark the shared root for matching weights. Splitting every sculpted strand adds little when the strands move and shade together.
- **Defer when the boundary is unclear.** If tracing a lash would remove skin or leave an unsupported edge, keep the face intact and identify the area for Stage 6. A later rebuild can use the textured design. For grouping-only work, keep the input and hand off the limitation without recutting.

## Try a small cut on a copy

For a split within scope, start with the difficult boundary. Follow existing edges where practical. For a fused lash, mark a few definite lash and skin faces, then follow the ridge from an oblique view. A graph cut across adjacent faces can suggest a path between the marked regions. Check the corners for borrowed skin and isolated slivers. If the path crosses the lid, adjust the selection or defer.

Reopen the exported mesh. For a separation-only edit, check that triangle counts, winding, positions and corner normals match the source. Compare by geometry when indices change, accounting for coincident faces. Preserve UVs where present and record intentional cleanup separately. Compare the whole model and the isolated surfaces from matching views under the same light. A matching silhouette can hide a shading change. After registration, use [拆件前后对照](../../../../docs/segment-comparison.md) or `compare-parts` to locate differences. Check ambiguous matches in context before inferring damage.

Hand off any shared seam and the motion that tests it. After texturing, hide the lashes and look for leftover makeup on the skin. During rigging check the sleeve seam as the arm lifts and the hair roots as the head turns. During expression work check the lash roots through a blink. Mark untested motion as pending. See [motion boundaries](motion-boundaries.md) for attachment and grouping choices.
