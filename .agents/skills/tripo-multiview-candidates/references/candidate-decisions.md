<!-- SPDX-License-Identifier: Apache-2.0 -->

# When the choice is difficult

Start with what the creator wants to keep. If they like a face but dislike a broken fringe, investigate the fringe first. A favorite is still a candidate until the user confirms it. If the user has no favorite, show the most useful tradeoff and why another attempt might help. Leaving the batch undecided is fine.

## What would change the decision?

| Observation | Useful next move |
| --- | --- |
| Several versions share an unwanted feature | Trace it to the actual submitted views. Check cropping, mirrored sides, conflicting silhouettes and repeated accessories. If the references disagree, propose a targeted correction before generating again. Recurrence alone cannot prove an input error. |
| The references agree but the candidates differ in the features that matter | If none captures the design, another batch with the same inputs can be reasonable. Explain which variation might help. If the same fault persists, reconsider the inputs, settings or local repair before spending again. Check existing jobs and authorization before any additional draw. |
| The preferred silhouette survives a local defect | Estimate what a repair would disturb. For an authorized repair, test the smallest informative area on a copy. Compare the exported result with the original under the same conditions. Protect nearby good details. If the defect spreads across the design, revisit the alternatives. |
| A good part looks wrong only after assembly | Try it on a temporary copy of the accepted counterpart. Keep the body, camera and lighting fixed when comparing heads. Check scale, neck contact, profile and hair clearance before changing the design. |

For example, a favorite face has a dark fringe and a second candidate has cleaner hair but a different expression. If the silhouette is intact and the streak disappears in unlit color, check normals and lighting. Try correcting the shading on a copy before proposing a new head. If a gap persists in the silhouette, inspect the mesh itself.

## Make the evidence comparable

In Stage 2, put the current choice alongside contenders from any batch. Use the original art as a separate reference. For faces, a second crop aligned by eye centers and eye spacing helps compare lid shape, mouth, jaw and fringe openings. Keep an unscaled view for overall proportions. Compare gray versions under matching light when makeup or highlights differ. For a dark streak, [compare the silhouette, normals and unlit color](geometry-review.md#a-detail-disappears-or-seems-attached-to-the-wrong-surface) before cutting away hair.

Check hidden structure where it affects the intended pose. When the assembled view is ambiguous, isolate the connected surfaces around a wrist or upper leg in a working copy, then restore the complete outfit. A skirt can hide an abruptly ending leg. A high quad ratio can coexist with hands joined to sleeves. Inspect the actual junction before deciding how hard it will be to separate. Explain the consequence for motion and flag anything still untested.

## Revisit a previous choice

For a late change, preserve the accepted assembly and local edits before rebuilding. A temporary fit needs no change to `selected`. Show a [static comparison](../../../../docs/static-compare.md) when available. After approval, change only the requested role. Restoring the entire candidate stage also changes the other selection and candidate inventory.

Trace what depends on the replaced part. For a new head, recheck segmentation, groups, textures and the neck join. A correction fitted to the old head may no longer apply. Check the [project notebook](../../../../docs/character-notebook.md) for previous fixes and [review what a rebuild would replace](../../../../docs/stage-impact.md).
