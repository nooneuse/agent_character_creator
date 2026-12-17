---
name: character-multiview-refs
description: Prepare, repair, review or register Stage 1 character concept art and orthographic head and body references, including single-view replacements.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 1 modeling references

Check the current project and requested slots with `python3 -m server.cli project-get --id <id>`. For a new project use `python3 -m server.cli project-create --id <id>` and register the supplied concept. Use the approved concept (`concept_three_view`), user notes and any accepted views. For a correction, preserve unrelated slots. For a profile-only task, inspect the available images and fill the supplied profile schema. Flag unclear details and stop there.

## Produce compatible views

- For a complete set, deliver separate `head_` and `body_` images in **front, left, back, right** order. Left and right belong to the character. A left profile faces the left edge. Record which side owns asymmetric features.
- Use a clean white background and consistent orthographic scale within each set. Show the head with hair, neutral closed mouth and no neck or clothing. Show the entire headless body with a clean neck cut and no hair. Match the agreed arm pose across projections.
- Before generating profiles, check the [side silhouette and arm projection](references/view-consistency.md) against the design. Watch for long hair filling the space under the chin or an A-pose projecting forward.
- Follow the requested route and inputs. External API calls and keys stay in Local Core. Preview paid requests with `confirmed=false`. Show provider, endpoint, parameters, input revision and task count before approval. Submit only the approved request with `confirmed=true`. Verify the recorded `provider_task_id` for asynchronous jobs. On interruption sync first. Avoid automatic retries or paid fallback.

## Review and hand off

Compare views together against the design. Check landmarks, silhouette, occlusions and the **number, attachment and direction** of repeated features. Distinguish flat prints from raised or hanging details. Keep the original design for painting if the user approves simplifying a modeling view. Resolve contradictory evidence before reconstruction.

Register each requested image in Studio or with `python3 -m server.cli asset-register --id <id> --slot <slot> --file <image> --expected-revision <revision>`. Match the task's starting revision. Use each returned revision for the next write. On conflict stop, refresh and reconcile. Show the overview or changed views for user confirmation before Stage 2.

For alignment, local cleanup or generation limits, see [reference delivery](references/reference-delivery.md).
