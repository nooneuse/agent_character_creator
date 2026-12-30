<!-- SPDX-License-Identifier: Apache-2.0 -->

# UV and texture handoff

Check the actual task GLB, including each split batch. [Tripo v3 Smart UV](https://developers.tripo3d.ai/en/docs/changelog) accepts up to 80,000 equivalent triangles per input. For larger inputs, consider splitting or [Stage 3 reduction](../../../../docs/rework.md#智能减面) before upload. Re-export adopted changes and verify UV and texture provenance before reuse. Check texture and web limits separately.

Follow [conversation permissions](../../../../docs/stage-approval.md) and the selected UV preference. A shared channel allowance covers both UV and texture, including in-scope split batches and revised inputs. Paths below are relative to the project. Local POST routes start at `/api/projects/<id>/`. Read `stage4_textures.groups` on the current project and compare the source, UV and textured files with the approved split. A populated slot does not prove that a later edit is included.

## Before generating anything

- The bundle lists groups missing both UV and texture files in `pending_uv_groups`. Groups with textures but no standalone UV go into `uv_review_groups`. Check the texture against the current mesh and requested scope. Skip usable results that need no repaint. For a requested repaint, look for a matching UV in existing jobs or files before proposing a new unwrap.
- Before unwrapping, compare the actual upload with the current route's face limit and units. The local polygon warning is advisory. If the count is unknown, check the file. If it exceeds the real limit, try a local copy and compare seams and part recovery. Get agreement for changes to the approved geometry.
- If only the reference changed, keep a verified UV and redo only the affected texture. If the mesh changed, inspect the mapping, seams, orientation and part layout again. Resolve an uncertain source or a polygon warning before spending credits. Simplification can change both part recovery and shading.
- For missing or stale guides use `textures/guides` with an explicit nonempty `groups` list. An omitted or empty list targets all exports. Protect good guides before replacement. Inspect `textures/guides/guide_<group>_{front,back}.png`. Check the background, orientation and crop before drawing.
- Align `textures/refs/ref_<group>_{front,back}.png` to the corresponding guide on white. Overlay the silhouettes and inspect small islands, holes and left/right details. Keep disconnected accessories in their projected positions. Exclude neighboring parts. For example, omit bangs from the forehead when hair belongs to a separate group. Preserve attached features belonging to this group.
- Run the local [reference check](../../../../docs/texture-check.md) for the affected group via `inspect-texture` or `textures/inspect` with `group` and the current `expected_revision`. Compare both views and zoom in on suspect parts. Check tiny or hidden pieces from the other side. Inspect pale areas and colors inside the silhouette against the design. Use the numbers to locate issues, without chasing a score or asking the user to resolve ordinary edge noise.
- The current texture service uses the front alone for `head`. Other groups use front and back when available. It can accept front alone with a warning. Check what the unseen side needs before proceeding.

## When a web task is blocked

Check the reason, task history and charge status for the affected groups. Recover existing work. If submission or billing is uncertain, reconcile it before another upload or order. Respect service restrictions. For an explicit content violation, address the issue or seek review. Do not route around it.

If the inputs are allowed and no order or charge occurred, consider a supported API on the same site for just the unfinished groups. Reuse verified UVs and references. Check the actual files, site and API availability with Local Core. If API use is authorized and consistent with user preferences, proceed within its limits. Otherwise explain the change and request separate approval for API uploads and charges. Web credits and permissions do not carry over.

Follow the [price lookup preference](../../../../AGENTS.md#制作时如何协作). Reuse reliable quotes within the same billing configuration. With lookup off, use available information and state unknown API costs plainly. Do not search for missing prices or assume the preview supplies them. Keep any explicit budget limit.

## Import, submit or resume

Use Studio uploads or `textures/upload` with `group`, `kind` (`uv_glb`, `texture_glb`, `ref_front` or `ref_back`), `filename`, `content_base64` and `expected_revision`. Verify the resolved paths after each import. For web UV, wait for the selected site's GLB. Check the UV layer and compare the mesh with the original. Never switch to paid UV automatically.

To inspect API parameters, preflight `textures/run-api` per group and step. Include `provider` (`tripo_cn` or `tripo_global`), `group`, `expected_revision` and `confirmed=false`. Group ready jobs in one proposal. Refresh the revision and verify each input before submission. Recheck new inputs or changed terms. Ask only about missing scope.

| Step | Verify before confirmation |
| --- | --- |
| `stage=uv` | `resolved_input` is the intended group GLB. Check polygon warnings and `target_slot`. |
| `stage=texture` | Set `require_uv=true` and `texture_quality=detailed`. Verify references and `resolved_input`. A task ID must refer to this UV on the same site. Use `reuse_uv=false` to prefer the registered local UV when its contents differ from the cloud result. |

Check the job ledger for existing work. Use `jobs/sync` with the local `job_id` and `auto_download=true` to retrieve results. Refresh the revision and inspect `uv_<group>_01` or `texture_<group>_01`. Check the textured mesh from both sides and behind occluders. A successful job alone cannot establish alignment or coverage.
