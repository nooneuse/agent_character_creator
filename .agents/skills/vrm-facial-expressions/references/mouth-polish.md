<!-- SPDX-License-Identifier: Apache-2.0 -->

# Local mouth polish

Start with the [accepted pair and edit scope](../SKILL.md#choose-the-starting-version). Select comparison views that reveal the defect. A side view shows lip projection and a low angle reveals the palate. In a copy, isolate the outer lip rim, painted seam, inner walls and tongue to locate the source of the defect. Measure the actual corners, width and depth on this face.

## Choose a repair

| Observation | Local action |
| --- | --- |
| Resting lips shift or lose their shape | With all weights at zero, align the two faces using unchanged landmarks and compare seam height, width, curvature and corners. Keep the reliable portions as guides when repairing broken edges. Check the neutral texture, UVs and rim volume in profile. Recheck after speech returns to rest. |
| Two lines appear in a closed emotion | If the intended mouth is closed, bring both edges to a shared contact curve between the corners. Check for a painted seam or detail mesh that still draws a second line. |
| The old seam floats across an opening | Follow the inner rim with the closed-mouth detail so it tucks inside as the lips part. Check partial openings and the return to neutral before touching the resting texture. |
| Dark flecks sit outside the mouth corners or a closed seam splits into separate openings | Compare neutral with each affected pose. Toggle the original cavity and new lining separately, or assign diagnostic colors. Trace each visible patch to its surface. Fit the lining to both moving corners and cover or retire only the confirmed redundant surface. Recheck the closed seam, vowels and affected emotions with normal materials. |
| A vowel looks square or stretches skin | Trace upper and lower lip connectivity around the corners. Keep split UV seams aligned. Shape the jaw drop for A (`aa`), rounded opening for O (`oh`) and narrower forward shape for U (`ou`) against the character's own lip width. Add local geometry only if the rim cannot support the contour and all affected keys, UVs and weights can be preserved. |
| A smile protrudes or reveals a pale strip from below | Inspect the profile and underside. Adjust only the offending lip segment and follow it with the adjacent cavity edge in the same key. Check the eyes in that shared key. |
| The cavity shows stacked bands or a white palate | Check material assignment, baked shadow and exposed gaps separately. If the interior plates cannot cover the opening, try a continuous recessed lining. Keep it behind the lower rim throughout speech. Check [mouth depth](expression-style.md#mouth-depth) after the opening is sound. Match the approved palette and protect the exterior skin. |

## Example checks by affected motion

1. For a change to the lip rims, inspect closed poses and affected vowels at partial and full weight with automatic playback off. Use Blender for samples unavailable on Studio sliders. Watch for a second seam, stretching at the corners, abrupt changes of depth and leaks below the lip.
2. For a speech interaction, check the exported vowel loop and a mixed pose such as `happy ≈ 0.8` with `aa ≈ 0.4`. Confirm the expression remains recognizable, the opening stays continuous and the cavity remains inside the face.
3. Compare neutral, unaffected vowels and eye poses against the accepted pair under the same lighting. For a lip-only edit, check the unchanged eye region even if the face shares one mesh. Finish the [export checks](../SKILL.md#verify-the-exported-result).
