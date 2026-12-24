<!-- SPDX-License-Identifier: Apache-2.0 -->

# Acquiring or recovering a candidate

## Existing model or web export

For local FBX/GLB files, use Stage 2 batch import or register one file per unused candidate slot. Replace example values and use the project's current revision.

```sh
python3 -m server.cli asset-register --id demo --slot candidate_body_02 --file "body-export.fbx" --expected-revision 12
```

Check the returned path and hash. For a local revision use the [repair registration example](geometry-review.md#register-the-repair-for-later-stages) to retain the source and handoff notes.

For paid work check the [live stage approval](../../../../docs/stage-approval.md) first. Use `approvals` for covered work. Its API submit places the order. Its web submit reserves the task count before browser work, followed by `record`. Use ordinary confirmation only when Stage 2 has neither an active grant nor an unresolved order.

## Tripo Studio web

1. Check existing tasks and view labels. Use the requested count if specified. Otherwise reuse a verified comparison from this production run (conversation or project notes) when site, account, plan, model, topology, face limit and other billable options match. Switching from head to body alone does not require another comparison.
   - Without a match, finish configuration first. Compare whole-batch totals for one and the largest available batch with identical settings. If 1 and 4 match, skip 2. If 4 costs more, try 2. Recommend the largest same-price batch.
   - Keep the configuration, chosen count and total with the task record. A single paid receipt alone cannot establish which sizes share a price.
2. Without a grant, get approval for the site, input revision, views, settings, task count, output count and total credits. When several known batches are requested, present their costs and inputs together. If pricing requires an upload, get permission for that upload first.
3. A matching price is not approval. Check that this batch falls within the user's approved scope without asking again. Immediately before submitting, check the quantity, each model's settings and the live total together. Stop on unclear pricing. If the quote or plan changes, discard the stale comparison and obtain fresh approval. Submit once and record all returned task IDs. Recover the original batch after interruptions. Never repeat submissions or place API orders to fill a batch.

## API input and confirmation

A Studio Agent task package describes the chosen route and settings. Check that any active grant covers these exact parameters before using its fixed template. Do not silently change the model, seed or topology to fit.

Studio Stage 2 uses Local Core `POST /api/projects/<id>/candidates/generate`. Preview one role per request with the actual project revision. For example, the following preview uses the Tripo topology preset.

```json
{
  "expected_revision": 12, "provider": "tripo_cn", "role": "body",
  "model": "P2-20260801", "quad": true, "face_limit": 25000,
  "texture": true, "pbr": true, "confirmed": false
}
```

- `tripo_cn` and `tripo_global` upload the available local view files through Local Core on confirmation. Check `source_slots` and `target_slot` before submission.
- `tokenhub` needs approved public or pre-signed image URLs in `public_urls` and its own model. Verify the URLs correspond to the intended images and order. Keep private links out of reports. Missing inputs or credentials require a route decision before proceeding.
- The returned `cli_command` only previews parameters. Use the candidate endpoint in Studio to resolve the view slots. Confirm the actual provider, interface, inputs and count with the user. Only then submit the same request there with `confirmed=true`. After a revision or input change, refresh and re-preview. Check outstanding jobs before reusing a proposed target slot.

## Interrupted or expiring downloads

Use the **local job ID** from the project ledger for sync. Verify the matching provider task ID and role. If the outcome is uncertain, check the provider record before any retry. Signed download links can expire quickly.

```sh
python3 -m server.cli job-sync --id demo --job-id "$job"
python3 -m server.cli job-wait-download --id demo --target "${job}:candidate_body_02"
```

Use the wait command for a pending download. Repeat `--target` with distinct jobs and slots in one invocation if needed. Refresh the project afterward and verify files, revisions and hashes. Do not resubmit a generation to recover a download.

## Record a choice

After the user chooses, select the approved roles in Studio or via the CLI. For example, to change only the head, replace the sample values with the current project, registered slot and revision.

```sh
python3 -m server.cli candidate-select --id demo --head candidate_head_09 --expected-revision 13
```

Use `--body` for a body choice. Omitted roles retain their selections. Verify the returned `selected` map and revision, then match the selected asset paths and hashes to the reviewed files. Registration alone leaves the previous choice in place.
