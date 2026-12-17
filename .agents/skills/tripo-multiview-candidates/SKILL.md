---
name: tripo-multiview-candidates
description: Generate, import, compare or adopt Stage 2 head and body 3D candidates from approved references. Recover interrupted jobs and evaluate repaired revisions before segmentation.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 2 candidate selection

Read the current revision, selected slots, assets and job ledger via Local Core. Work on the requested role(s). For a comparison or an import, use the available models directly. For generation, check the approved images for each role in front, left, back, right order. Studio requires the front. Confirm any unintended omissions or side mismatches before spending credits.

For paid API generation without a requested count, suggest one candidate per requested role first. Verify the first task ID before submitting another role. Review results before proposing extra draws.

## Acquire only what is needed

- Follow the user's choice of import, web or API. Keep revisions in distinct unused slots such as `candidate_body_02`. Preserve accepted models. See [routes, download and recovery](references/candidate-delivery.md) for route-specific steps.
- **Tripo Studio web** (CN and global). Compare the live total credits for one candidate and each batch size with identical settings. Unless the user specifies a count, recommend the largest batch their plan allows at the single-candidate price (often 4). Get approval before uploading or generating. Recheck the count, each model's settings and the total immediately before Generate. Stop if pricing is unclear or the approved terms change.
- **API**. Keep calls and credentials in Local Core. Preview with `confirmed=false`. Show provider, endpoint, model, parameters, inputs, revision and exact task count. Submit only after explicit approval with `confirmed=true`. Check the recorded `provider_task_id` after each submission. Download promptly. On interruption sync first, including before requesting extra candidates.
- Use the latest `expected_revision` on writes. A stale task or uncertain submission requires reconciliation before continuing.

## Compare and hand off

View each candidate from front, both sides and back against the design. Check silhouette, part count, attachment, and separations needed for movement. Report consequential topology differences and likely repair cost separately from preview lighting. Check whether a printed motif became a solid or a raised ornament became flat. For ambiguous details, missing surfaces or repairs, use [targeted inspection and handoff](references/geometry-review.md).

When registering a repaired candidate, include any relevant `repair`, `texture_handoff` and `rig_handoff` notes in its metadata. Carry forward only still-valid notes.

Show comparable views, slot names and tradeoffs. The user chooses the head and body. Record only approved roles in Studio or with `python3 -m server.cli candidate-select --id <id> --head <head_slot> --body <body_slot> --expected-revision <revision>` (omit an unrequested role). Verify `selected` and hand off the exact files, revisions and unresolved concerns to Stage 3.
