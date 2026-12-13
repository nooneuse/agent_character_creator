<!-- SPDX-License-Identifier: Apache-2.0 -->

# Local mouth polish

Start with the [accepted pair and edit scope](../SKILL.md#1-choose-the-starting-version-and-scope). Capture neutral lips, the target expression and an accepted vowel from the front, side and slightly below. In a copy, isolate the outer lip rim, painted seam, inner walls and tongue to locate the source of the defect. Measure the actual corners, width and depth on this face.

## Choose a repair

| Observation | Local action |
| --- | --- |
| Resting lips lose their shape | Compare the neutral texture, UVs and side profile with the approved reference. Preserve the volume of both rims and the corner taper. Keep speech changes in the affected keys. |
| Two lines appear in a closed emotion | If the intended mouth is closed, bring both edges to a shared contact curve between the corners. Check for a painted seam or detail mesh that still draws a second line. |
| The old seam floats across an opening | Follow the inner rim with the closed-mouth detail so it tucks inside as the lips part. Check partial openings and the return to neutral before touching the resting texture. |
| A vowel looks square or stretches skin | Trace upper and lower lip connectivity around the corners. Keep split UV seams aligned. Shape the jaw drop for A (`aa`), rounded opening for O (`oh`) and narrower forward shape for U (`ou`) against the character's own lip width. Add local geometry only if the rim cannot support the contour and all affected keys, UVs and weights can be preserved. |
| A smile protrudes or reveals a pale strip from below | Inspect the profile and underside. Adjust only the offending lip segment and follow it with the adjacent cavity edge in the same key. Check the eyes in that shared key. |
| The cavity shows stacked bands or a white palate | Check material assignment, baked shadow and exposed gaps separately. If the interior plates cannot cover the opening, try a continuous recessed lining. Keep it behind the lower rim throughout speech. Match the approved palette and protect the exterior skin. |

## Verify the result

1. With automatic playback off, inspect the closed poses and each of `aa / ih / ou / ee / oh` at half and full weight. Use Blender for samples unavailable on Studio sliders. Watch for a second seam, stretching at the corners, abrupt changes of depth and leaks below the lip.
2. In the exported VRM, check the five-vowel loop and a mixed pose such as `happy ≈ 0.8` with `aa ≈ 0.4`. Confirm the expression remains recognizable, the opening stays continuous and the cavity remains inside the face.
3. Compare neutral, unaffected vowels and eye poses against the accepted pair under the same lighting. For a lip-only edit, check the unchanged eye region even if the face shares one mesh. Finish the [export checks](../SKILL.md#verify-the-exported-candidate-after-every-pass).
