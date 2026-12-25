<!-- SPDX-License-Identifier: Apache-2.0 -->

# Neutral face topology for expressions

Use the Stage 3 face task after head segmentation and before UV work. Copying the brief does not run Blender. Read the task's actual region list and editable part names. Work only on the complete static GLB copy. Keep the editable quad source in `scratch/face.blend`. Use a separate trial scene for temporary pose tests. Leave the original project, registrations and review decision to Studio.

## Map the character first

- Inspect front, both profiles, oblique and low views. Record asymmetric eye corners, liner edge, sclera exposure, lip line, jaw, chin and nose. Inspect both isolated parts and the whole face with the original materials. Record location, contact count, orientation and shading on each side of every planned seam. Compare the split with its source if available.
- Names can be arbitrary. Check which nodes actually form each feature, including rigid makeup, transparent lashes, accessories and shared skin. Lock neighboring geometry. If the necessary part is outside the editable set, describe the missing part and request a revised scope. A shared mesh needs a second, local boundary inside the approved piece.
- Build one region at a time. Preserve the neutral expression, including slight asymmetry. Adjust density to curvature and deformation, including adding support at the nose or corners. The [Qwen tests](../../../../docs/agent-remodeling-experiments.md) give examples. Their counts and distances are specific to that character.

## Construct the selected regions

- **Shell**. Preserve eye and mouth contact vertices, nose and chin anchors, ears and neck. Route rings around openings into cheek and jaw flow. Project interior vertices onto the corresponding source patch and keep pinned contacts fixed. Keep pole transitions outside flexing corners.
- **Eyes**. Preserve the visible upper and lower edge, outer flick, iris and highlights. Separate mobile lash/eyelid rows from fixed socket detail. Correspond upper and lower inner edges by corner and arclength. Test a shared closing path and intermediate poses. Keep eyelid thickness and layer order in oblique views. Check reopened and smiling eyes.
- **Mouth**. Keep both corners and the resting seam. Transition from the outer skin ring to paired lips, an inner seal and a separate oral wall. Use an open quad grid for the back wall. Check coincident positions and split normals at the face boundary. Look for a step below the lip from both low angles.
- In a Blender subprocess with the repository root on the Python path, use `blender.face_topology`. `bridge(rows)` joins ordered rings, preserving the points and distributing triangles where counts differ. Use matching winding and first landmarks. Split into open strips at important anchors. `bridge(rows, closed=False)` also builds a wall from rows. Check for twists, flipped normals, degeneracy and intersections in the actual result. `paired_rims(upper, lower, segments, closure)` accepts arcs with shared endpoints and returns sampled edges and a trial closing curve. Fit that curve to the character. Keep the original outer seam.
- `deviation(original, candidate)` measures two matching Blender objects in world coordinates, sampling by triangle area in both directions. Check scene units. Measure a local patch separately so the unchanged back of the skull cannot dilute errors. Check pinned points and normals separately. Numerical proximity alone cannot establish the same expression.
- For one primitive per edited node, `replace_parts(source, output, edits)` writes a fresh scratch GLB while preserving other nodes. Use pathlib Paths and raw glTF node names. Each edit is a tuple of local glTF XYZ, triangle indices and a dictionary of matching NumPy vertex attributes excluding POSITION. Preserve original attribute types and split UV/normal vertices. Pass None for attributes only on continuous surfaces suitable for nearest-triangle transfer. Check the shading again. Multi-material parts need per-primitive handling. Do not round-trip untouched nodes through a whole-scene exporter.

## Review and handoff

Reopen the triangulated delivery and compare it to the editable mesh. Keep original node names and transformations. Check the complete character's visible features with and without wireframe, including far eyelids and lip corners. Run the supplied observation recipe, adjusting angle, frame, landmarks and scan lines for this character. A fused head may require manual close-ups. Keep the report in scratch. Report missing evidence if rendering is unavailable.

Inspect the latest copy, share the same-camera comparison and explain changes by region. Hand off contact loops, closing paths, fixed and moving parts, intended diagonal splits and unresolved checks. Stage 6 must re-identify the contact loops on the assembled rig after triangulation and UV splits, test motion in the exported VRM and adjust expressions on a copy. Static review alone cannot approve motion.
