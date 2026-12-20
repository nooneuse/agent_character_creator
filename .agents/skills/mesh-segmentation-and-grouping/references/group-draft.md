<!-- SPDX-License-Identifier: Apache-2.0 -->

# Group draft and handoff

## Identify parts

Studio's visual grouping task supplies one `blender/render_preview.py -- inspect-parts` command for each available GLB. Run those standalone commands from the repository root. Compare the inventory's `parts[].name`, color and bounds with the colored and textured sheets. Form keys by prepending the source role to each imported name, for example `body__` + `palm_L`. Confirm actual names in Studio when import renaming occurs.

## Build a complete draft

Use a working file such as `work/groups_draft.json`. Below is a miniature example for a two-part body. Replace both names and cover the entire current inventory, including parts outside a local edit.

```json
{
  "texture_groups": {"upper_body": {"parts": ["body__palm_L", "body__cuff_L"]}},
  "material_groups": {
    "upper_skin": {"parts": ["body__palm_L"]},
    "upper_clothes": {"parts": ["body__cuff_L"]}
  },
  "physics_groups": {"fixed": {"parts": ["body__palm_L", "body__cuff_L"]}},
  "rig_groups": {
    "left_hand": {"parts": ["body__palm_L"]},
    "left_sleeve": {"parts": ["body__cuff_L"]}
  }
}
```

| Dimension | Studio choices and decisions |
| --- | --- |
| `texture_groups` | `head`, `hair`, `upper_body`, `lower_body`, `accessories`. Keep lower garments, legs and shoes together for continuity. Keep a small head ornament with the matching head-side palette. Never mix unaligned `head__` and `body__` parts in one texture export. |
| `material_groups` | `head`, `hair`, `upper_clothes`, `upper_accessories`, `upper_skin`, `lower_clothes`, `lower_accessories`, `lower_skin`, `accessories`. Separate skin from cloth or hardware without an extra texture job. |
| `physics_groups` | `fixed`, `swing_hair`, `swing_skirt`, `swing_tail`, `swing_ribbons`, `swing_wings`. Choose by intended movement. Fixed parts can still deform with the skeleton. |
| `rig_groups` | Optional, one role at most per part. Use `left_hand`, `right_hand`, `left_sleeve`, `right_sleeve` and `torso` only on `upper_body`. Use `waist_chain` on fixed parts in `upper_body` or `lower_body` that should follow `hips` rigidly. Keep decorations that move with the skirt in `swing_skirt` without this label. |

When updating, inspect existing assignments first. `groups-set` replaces texture and physics maps. Omitted material groups and `part_nudges` persist. Omitted rig labels survive while the texture group still supports the role. Moving a fixed waist chain between body textures preserves its label. Reassigning it to a swing group or using it as a wing mount removes its inherited waist label. Explicit conflicting labels are rejected. Supplying any of these optional maps replaces that map in full. Use `{}` to clear it deliberately. After resegmentation an old name can refer to a new piece.

Use `swing_wings` for gentle secondary motion of back-mounted wings. Keep rigid root rings in `fixed`. The optional `physics_groups.swing_wings.fixed_mounts` object maps a wing part key to its matching fixed ring key. Check both sides after any resegmentation. The rig anchors these rings and the inner wing spans to `upperChest`, with independent left and right pivots. Review walking, stopping, arm clearance and ponytail contact on the actual VRM.

After changing wing assignments, re-export the groups and refresh the assembly before rerigging. Wings can share a texture with fixed accessories if each original part remains identifiable. If a texture export combines them, restore separate meshes while preserving UVs and materials before skinning. Check the assembly warnings and original part keys.

## Save and verify

Check for omissions, unknown keys and duplicates in each required dimension. Verify each role against its allowed texture groups. Check that waist chains are fixed and separate from skirt panels and wing mounts. For example, with the current revision substituted:

```sh
python3 -m server.cli groups-set --id demo --file projects/demo/work/groups_draft.json --expected-revision 17
```

Refresh Stage 3 and review texture, material and physics overlays. If export is in scope, use Studio's group export with coordinate checks enabled. Review [overwrite impact](../../../../docs/stage-impact.md) before rebuilding. Export creates `work/parts_classified.blend` and registers the nonempty `parts/group_<name>.glb` files as `part_group_<name>`. Compare the saved groups, exported counts, unassigned parts and warnings with the inventory. Check the selected UV route's face budget before submission.

Later, if the assembled mesh loses labels, inspect `rig_group_coverage` in `work/rig_diagnostics.json` for missing or ambiguous matches. Reconcile part identities and assembly inputs before reweighting.
