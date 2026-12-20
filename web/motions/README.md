# Studio motion data · v1

These two local assets contain adapted motion data. Their licenses are separate from the Apache-2.0 player. Keep this notice with the data when redistributing it.

- `accad.bin` — [Open Motion Project](https://accad.osu.edu/research/motion-lab/mocap-system-and-data) by ACCAD / The Ohio State University, [CC BY 3.0 Unported](https://creativecommons.org/licenses/by/3.0/).
- `100style.bin` — [The 100STYLE Dataset](https://www.ianxmason.com/100style/) by Ian Mason, [CC BY 4.0 International](https://creativecommons.org/licenses/by/4.0/).

Agent Character Creator contributors adapted the clips for the VRM normalized humanoid. Changes include trimming, orientation and joint calibration, spine distribution, arm clearance, removal of forward travel, recentering, ground alignment, cycling, time resampling and quantization. Turns remove the smoothed horizontal path. The deep crouch replays the descent in reverse to stand. Four authored gestures use the 100STYLE standing track as their base.

## Source windows

BVH frame numbers are zero-based. The last frame is used for interpolation and cycle alignment. F1 and M1 denote Female1 and Male1. Rows follow storage order within each bank.

| Bank | Clip | Source | Frames |
| --- | --- | --- | --- |
| ACCAD | stride | F1 B03 Walk1 | 94–131 |
| ACCAD | sway | F1 A02 Sway | 118–268 |
| ACCAD | leftTurn | F1 B09 WalkTurnLeft90 | 55–205 |
| ACCAD | aboutTurn | F1 B15 WalkTurnAround180 | 101–251 |
| ACCAD | run | F1 C03 Run | 4–26 |
| ACCAD | crouch | F1 A07 Crouch | 28–115 |
| ACCAD | pickup | F1 A05 PickUpBox | 19–169 |
| ACCAD | lift | M1 A5 PickUpBox | 0–140 |
| ACCAD | stretch | F1 D2 Wait | 746–896 |
| 100STYLE | stroll | Neutral_FW | 575–657 |
| 100STYLE | idle | Neutral_ID | 660–960 |
| 100STYLE | wave, waveHigh, reach | Neutral_ID + authored arms, head and torso | 660–960 |
| 100STYLE | jog | Neutral_FR | 495–543 |
| 100STYLE | squat | Neutral_ID + authored squat | 660–960 |

## Reading or replacing samples

The [catalog](../motion_library.js) specifies bank, zero-based sample offset, count, playback period in 60 Hz frames, four review keys, camera angle and any live transition. Each headerless sample is 91 little-endian signed 16-bit integers (182 bytes). Decode by dividing by 32767. The first three channels are XYZ displacement relative to the rest hips, divided by rest hip height. The next 22 groups are local rotation quaternions in XYZW order, normalized on decode.

1. hips, spine, chest, upperChest, neck, head
2. leftShoulder, leftUpperArm, leftLowerArm, leftHand, leftUpperLeg, leftLowerLeg, leftFoot, leftToes
3. the same eight tracks on the right

To pack a normalized sample in Python, use `struct.pack("<91h", *(round(x * 32767) for x in channels))` after checking the range and quaternion lengths. No character mesh, texture, or rig is included. Keep offsets, fixed review durations, attribution and sample tests in sync when updating a bank. Change the report version when changing motion semantics.
