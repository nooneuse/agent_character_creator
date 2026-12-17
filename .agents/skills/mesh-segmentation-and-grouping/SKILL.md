---
name: mesh-segmentation-and-grouping
description: Verify Stage 3 segmentation inputs, inspect segmented head or body meshes, assign texture, material, physics and optional rig groups, and hand off grouped GLBs for texturing.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 3 segmentation and grouping

Read the project revision and `selected` slot for each requested role. Match the `source_meta` repair, texture and rig notes to the actual inputs. Preserve intended movement boundaries and leave painted details for texturing. Reuse valid segmented inputs for a grouping-only task. Protect approved outputs before replacement. Use the current `expected_revision` for writes. Pause writes and reconcile conflicts.

## Obtain the correct split

For new segmentation, compare the **actual input file and hash** with the approved candidate. Follow [input preflight](../../../docs/candidate-preflight.md) for cloud task reuse, local repairs or an optional upload copy. Keep originals. A provider task ID alone cannot identify a local repair.

Route external API calls and keys through Local Core. Preview with `confirmed=false`. Show provider, endpoint, parameters, input version and task count. Only submit the approved preflight with `confirmed=true`. Verify the recorded `provider_task_id` and sync before any retry. For web work confirm the file, site and cost before uploading or starting a task. For API jobs use `job-wait-download` with the local job ID and `parts_<role>_segmented` slot. Verify the resulting `parts/parts_<role>_segmented.glb` against the intended model.

## Decide and verify assignments

Compare color-ID and textured views, inventory and design. Isolate unclear parts, inspect more angles and try reversible local fixes for gaps or floating details. Recheck [motion boundaries](references/motion-boundaries.md) against the intended movement. Show the user a close-up only when a consequential design choice remains.

Give every mesh one texture, one material and one physics assignment. Keep head and body in separate texture groups until aligned. For shader or motion differences alone, prefer separate material or physics assignments on a shared texture. Extra texture groups can add UV and texture jobs. Add optional `rig_groups` only for unambiguous `upper_body` parts. Check the character's own left/right. Recheck old labels and offsets after a new split.

Use the [group draft format and export checks](references/group-draft.md) when writing or updating groups. Verify all three color views, coverage and unresolved parts. Saving `parts/groups.json` and exporting the classified scene and GLBs are separate actions. Report which completed. Hand off actual group files, face counts and warnings before Stage 4.
