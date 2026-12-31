---
name: vrm-release-export
description: Run Stage 7 formal VRM 1.0 release export. Require explicit user-supplied metadata (model name, version, authors, optional references/copyright/contact, and VRM 1.0 license terms—never guess author or rights), render a 512x512 portrait thumbnail with strict neutral Shape Key reset afterward, pack textures into same-revision exports/avatar.blend, export verified exports/avatar.vrm + release_check.json + release_manifest.json + exports/bundle.zip, and verify live in Web Studio.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 7: Formal VRM 1.0 Metadata, Portrait Thumbnail & Release Bundle (`vrm-release-export`)

For user-facing work, follow the [director](../character-creation-director/SKILL.md) and the [handoff contract](../../../docs/conversation.md) for `vrm`. As the assigned worker, stay within the brief and workspace. Send decisions and permission gaps to the host. Leave delegation, independent review assignment and user questions to the host. Return versions, files, changes, checks, open issues and a recommendation. Keep inspection requests read-only.

These steps are local. A [character-wide channel permission](../../../docs/stage-approval.md) never approves adoption, authorship, licensing or publication. For requested upstream paid rework, use that operation's stage and live project allowance. Ask interactively only for missing decisions and continue independent work.

Use this skill after Stage 6 (`projects/<id>/work/character_vrm_ready.blend` has passed expression & lip-sync verification).

## 1. Strict User-Authorship & License Rules (Never Guess Metadata)

Never fabricate, infer, or auto-fill `authors`, `copyright_information`, or VRM 1.0 license restrictions:

- **Required fields**:
  - `name`: Model display name (e.g. `Gemini Chan`).
  - `authors`: Non-empty list of creator names confirmed by the user.
- **Optional attribution fields**:
  - `version` (default `"1.0.0"`), `references` (inspirations/credits list), `copyright_information`, `contact_information`, `third_party_licenses`, `other_license_url`.
- **VRM 1.0 license enums** (exact VRM 1.0 schema identifiers):
  - `avatar_permission`: `onlyAuthor` | `onlySeparatelyLicensedPerson` | `everyone`
  - `commercial_usage`: `personalNonProfit` | `personalProfit` | `corporation`
  - `credit_notation`: `required` | `unnecessary`
  - `modification`: `prohibited` | `allowModification` | `allowModificationRedistribution`
  - `allow_redistribution`: `true` | `false`

## 2. Same-Revision Blender Export (`blender/export_release.py`)

Both the CLI (`python3 -m server.cli export-release`) and Web Studio endpoint (`POST /api/projects/<id>/export-release`) share `server/release_service.py` to invoke `blender/export_release.py`:

1. **512×512 square bust portrait (`exports/thumbnail.png`)**:
   - Frames the head/shoulders neatly, renders at `512×512` with a gentle `happy = 0.30` smile, then **strictly resets every non-`Basis` Shape Key back to `0.0`** before saving `avatar.blend` or exporting `avatar.vrm`.
2. **Metadata, embedded thumbnail & texture packing (`exports/avatar.blend` & `exports/avatar.vrm`)**:
   - Loads `exports/thumbnail.png` in `sRGB`, packs it, and assigns `arm.data.vrm_addon_extension.vrm1.meta` fields (`vrm_name`, `version`, `authors`, `references`, `copyright_information`, license terms, and `thumbnail_image`).
   - Calls `bpy.ops.file.pack_all()` so `exports/avatar.blend` is self-contained when distributed.
   - Saves `exports/avatar.blend` and exports `exports/avatar.vrm` from the exact same scene state (`export_scene.vrm`).
3. **Binary GLB audit & ZIP packaging (`exports/release_check.json`, `release_manifest.json`, `exports/bundle.zip`)**:
   - Inspects `exports/avatar.vrm` directly: verifies `VRMC_vrm` (`specVersion == "1.0"`, `meta`, `thumbnailImage != null`, the approved humanoid mapping, 13 base expressions and separate `gaze` status), `VRMC_springBone` (springs & colliders preserved), and `VRMC_materials_mtoon`.
   - Computes exact byte sizes & SHA-256 checksums for `avatar.vrm`, `avatar.blend`, `thumbnail.png`, and `bundle.zip`, bundling them with `release_check.json`, `release_manifest.json`, and `README.txt`.

### Optional geometry trials

Use [Stage 7 whole-avatar trials](../../../docs/avatar-reduction.md#第七页整身试减) before filling metadata. With an Agent allocation brief, preserve the supplied token, budget, protected parts and previous workspace. Only edit the allocation rows in a copy. For another pass at the same total, use the actual previous count and rebuild from the master. Compare the candidate against both the master and the previous trial. Inspect the parts donating triangles too. Reuse paired evidence and check changed facial poses and gaze. For skirts include walking, foot recovery, stationary lateral dragging and sudden stops.

Check the protected roles in the inventory, including static face shells and hair strands. Keep them out of generic reduction. Lock any unrecognized ones explicitly. Only opt mapped facial morphs into multi-pose reduction. Studio’s viewport selector and triangle count identify the model being inspected. Choose the release source separately.

Estimates need no separate review. Keep the master intact. Only use a trial the creator selected for this release. Inspect its open workspace, current revision, registered inputs, attachments, paired files and achieved budget. Stop on missing, stale or unmet inputs. Never substitute the master silently.

For a selected trial, pass the full `task.workspace` ID as `geometry` in texture preview, inspection and export requests, or `--geometry <id>` for CLI export. Omit it for the master. Studio resets the choice after reload or export. Recheck the selected workspace and texture settings before proceeding. Use [impact preview](../../../docs/stage-impact.md) with the same metadata, geometry and texture settings, then submit the current revision and matching impact token after confirming any overwrite.

### Release texture policy

Use the [release texture guide](../../../docs/release-textures.md) to try a local preview before exporting. Studio recommends lossless optimization. CLI and HTTP calls without a texture_compression field preserve the original VRM. For size-sensitive delivery, compare the quality and compact profiles at the hairline, eyes and garment trim. Report the actual before and after VRM sizes, visible losses and the static comparison URL. Keep the full-resolution editable scene. The preview does not require release metadata and never authorizes publication.

Pass the selected policy to the formal export. Verify the final texture_compression report and hashes in both release records against the delivered files. Check the packed Blend separately. Recheck rendering and motion in the intended VRM host.

## 3. Running Formal Export & Auditing Outputs

```bash
python3 -m server.cli export-release \
  --id <id> \
  --expected-revision <rev> \
  --meta '{"name":"...","version":"1.0.0","authors":["..."],"references":["..."],"avatar_permission":"onlySeparatelyLicensedPerson","commercial_usage":"personalNonProfit","credit_notation":"required","allow_redistribution":false,"modification":"prohibited"}'
```

Or fill the **「正式 VRM 1.0 发布与打包导出」** form directly in Web Studio (`http://127.0.0.1:8788/?project=<id>&tab=vrm`).

## 4. Verification Checklist

1. **Visual check (`exports/thumbnail.png`)**: Clean square framing, neutral lighting, gentle expression, no clipping.
2. **Binary & ZIP integrity**: Check `geometry`, actual `triangles` and texture policy against the approved combination. The release has new metadata and a thumbnail, so compare model content to the preview and file hashes to the release manifest. Compare `base_expression_count` and `gaze` with the approved version. Gaze is optional. Test supported directions on the release model. Read `exports/release_check.json` and `exports/release_manifest.json`, plus verify `python3 -m zipfile -t exports/bundle.zip` passes cleanly.
3. **Live Web Studio reload**: Reload `?project=<id>&tab=vrm` and verify `#vrmMetaSummary` displays the formal model name (without `(Preview)`), the expected bone, expression, spring and collider counts for this character, and working download links (`avatar.vrm`, `avatar.blend`, `bundle.zip`).
