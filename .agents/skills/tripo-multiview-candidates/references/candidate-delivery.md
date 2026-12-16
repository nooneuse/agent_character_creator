<!-- SPDX-License-Identifier: Apache-2.0 -->

# Acquiring or recovering a candidate

## Existing model or web export

For local FBX/GLB files, use Stage 2 batch import or register one file per unused candidate slot. Replace example values and use the project's current revision.

```sh
python3 -m server.cli asset-register --id demo --slot candidate_body_02 --file "body-repair.fbx" --expected-revision 12
```

Check the returned path and hash. Give a repair a fresh slot even if it came from the same model. Preserve its relationship to the source in the handoff. A prior cloud task may still contain the unmodified original.

## Tripo Studio web

1. Check existing tasks on the requested site. Match inputs by view label. When switching quantities, check each candidate's model, topology and face limit again. Compare whole-batch quotes against one candidate. For example, if 1 and 2 cost the same but 4 costs more, recommend 2 unless the user specifies otherwise.
2. Show the site, input revision, views, settings, task count, output count and total credits for approval before uploading or generating. If pricing requires an upload, request upload-only permission first, then get approval for the quoted batch.
3. Verify the final quote and settings immediately before submitting. Do not generate without a clear price. Get fresh approval for any change. Submit once and record all returned task IDs. Recover the original batch after interruptions. Never repeat submissions or place API orders to fill a batch.

## API input and confirmation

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
