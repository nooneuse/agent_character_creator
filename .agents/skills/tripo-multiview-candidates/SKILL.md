---
name: tripo-multiview-candidates
description: Generate, import, compare or adopt Stage 2 head and body 3D candidates. Use when a batch disappoints, a favorite needs repair, or a generation job needs recovery before segmentation.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 2 candidate selection

For user-facing work, follow the [director](../character-creation-director/SKILL.md) and the [handoff contract](../../../docs/conversation.md) for `candidates`. As the assigned worker, stay within the brief and workspace. Send decisions and permission gaps to the host. Leave delegation, independent review assignment and user questions to the host. Return versions, files, changes, checks, open issues and a recommendation. Keep inspection requests read-only.

Check the current revision, selected slots, assets and job ledger via Local Core. Work on the requested roles. Use existing files for import or comparison. Review-only requests leave selections and assets unchanged. For generation, verify the approved front, left, back and right views. Studio requires the front. Resolve orientation or label errors before spending. Ask only when missing or disputed views change the intended input.

## Acquire candidates

Follow the chosen route. See [delivery and recovery](references/candidate-delivery.md) for inputs, confirmation and downloads. Sync interrupted jobs before retrying. Use the latest `expected_revision` for writes and reconcile stale versions first.

Follow [conversation permissions](../../../docs/stage-approval.md). Check `approvals list` for this character and stage. Record explicit user instructions accompanying a brief or a yes to a concrete proposal. Honor them without asking twice. A channel without a count covers only definite work from the request. Respect route preferences. Ask an interactive yes/no question only for the shortfall and continue independent work. Use `approvals run` once per order. For web work reserve before upload and `settle` the receipt. Reconcile uncertain orders before repeating the same task.

- **Tripo web** — Honor an explicit count. Otherwise compare one with the largest batch (often four) once per billing configuration, even with external price lookup off. Choose the largest same-price batch. Reuse across roles. For ordinary confirmation, combine upload and generation when the quote is available. Verify settings, count and total before Generate. Pause on unclear pricing and check changed terms against live permission.
- **API** — Keep keys and calls in Local Core. Unless specified, suggest one per requested role. For ordinary confirmation preview with `confirmed=false` and show provider, endpoint, model, parameters, inputs, revision and task count. Only then submit the approved request with `confirmed=true`. Verify each `provider_task_id` before another submission and download promptly.

## Decide and hand off

Compare front, both sides and back against the design. Judge likeness separately from repair effort. Check silhouette, part count, attachments and gaps needed for movement. Check whether printed motifs became solid or ornaments lost depth. Use [geometry checks and repair registration](references/geometry-review.md) for suspicious areas or local fixes.

If no candidate feels right, a favorite has flaws, or a later stage prompts a swap, [choose between revising inputs, another draw, a repair or a trial fit](references/candidate-decisions.md). Review existing results and check authorization before generating more.

Show matched views, slot IDs and tradeoffs. Keep originals and accepted work. Try in-scope repairs on copies, recheck and register in unused slots with provenance and relevant `repair`, `texture_handoff` and `rig_handoff` notes. Let the user choose. [Select only approved roles](references/candidate-delivery.md#record-a-choice) and verify the exact files, revision and open issues for Stage 3.
