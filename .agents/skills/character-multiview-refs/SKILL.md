---
name: character-multiview-refs
description: Prepare, repair, review or register Stage 1 character concept art and orthographic head and body references, including single-view replacements and creator-selected expression art.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 1 modeling references

Follow [conversation permissions](../../../docs/stage-approval.md). Check `approvals list` for this character and stage. Record explicit user instructions accompanying a brief or a yes to a concrete proposal. Honor them without asking twice. A channel without a count covers only definite work from the request. Respect route preferences. Ask an interactive yes/no question only for the shortfall and continue independent work. Use `approvals run` once per order. For web work reserve before upload and `settle` the receipt. Reconcile uncertain orders before repeating the same task.

Check the current project and requested slots with `python3 -m server.cli project-get --id <id>`. For a new project use `python3 -m server.cli project-create --id <id>` and register the supplied concept. Use the approved concept (`concept_three_view`), user notes and any accepted views. For a profile-only task, inspect the available images and fill the supplied schema without generating views.

## Expression art is creator-reviewed

For a complete character workflow, after the creator confirms the neutral head front, follow [expression art](../../../docs/expression-art.md). A request limited to modeling views does not include expressions. For a standalone expression-art task skip the modeling steps below.

- Check `expression-art status`. Use the confirmed neutral head front for every pose. Use creator-supplied files or native host image generation only. Generate natural closed eyes and an eyes-closed open-mouth laugh separately, then a grid of angry, sad, surprised and relaxed. Preserve confirmed cells.
- Present the complete unmarked images to the creator with a labeled sheet. Do not filter, grade, diagnose or correct the art, infer structure notes or commission another pass. Only rework the cells explicitly requested. The creator decides all structural questions here.
- Record only explicit selections and notes via preview and confirm. No modeling uploads, provider fallback or automatic approval. Keep this work out of the modeling review and the modeling slots.

## Produce compatible views

- For a complete set, deliver separate `head_` and `body_` images in **front, left, back, right** order. Left and right belong to the character. A left profile faces the left edge. Record which side owns asymmetric features.
- Use a clean white background and consistent orthographic scale within each set. Show the head with hair, neutral closed mouth and no neck or clothing. Show the entire headless body with a clean neck cut and no hair. Match the agreed arm pose across projections.
- Before generating profiles, check the [side silhouette and arm projection](references/view-consistency.md) against the design. Watch for long hair filling the space under the chin or an A-pose projecting forward.
- Use the requested route. For Agent generation use available built-in tools. Work on copies and iterate on the affected views until they agree. Try [local cleanup and alignment](references/reference-delivery.md) for a stray chin, framing or side mismatch. Preserve the original design, asymmetry and accepted views outside scope.
- Keep external APIs and keys in Local Core. Preview with `confirmed=false`. When requesting new scope, show provider, endpoint, parameters, input revision and task count. Submit approved calls only with `confirmed=true`. Check asynchronous `provider_task_id` records and sync interrupted jobs before considering another paid call.

## Review and hand off

Compare views together against the design. Check landmarks, silhouette, occlusions and the **number, attachment and direction** of repeated features. Distinguish flat prints from raised or hanging details. Keep the original design for painting if the user approves simplifying a modeling view. Fix clear mismatches yourself. If plausible interpretations would change the character, show the relevant crops and ask about the design.

Register each requested image in Studio or with `python3 -m server.cli asset-register --id <id> --slot <slot> --file <image> --expected-revision <revision>`. Match the task's starting revision. Use each returned revision for the next write. On conflict pause writes, refresh and reconcile. Show the overview or changed views for user confirmation before Stage 2.
