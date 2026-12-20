# SPDX-License-Identifier: Apache-2.0
"""Data-only contract shared by Local Core and the standalone Blender scripts."""

RIG_ROLES = {
    "left_hand": ("hand", "left"), "right_hand": ("hand", "right"),
    "left_sleeve": ("sleeve", "left"), "right_sleeve": ("sleeve", "right"),
    "torso": ("torso", "center"), "waist_chain": ("waist_chain", "center"),
}


def rig_part_allowed(role, name, upper_parts, lower_parts):
    if name in lower_parts:
        return role == "waist_chain" and name not in upper_parts
    return name in upper_parts


def waist_chain_conflict(name, physics, mounts):
    # As in the group exporter, an unassigned part defaults to fixed.
    for group, meta in physics.items():
        if group != "fixed" and name in meta.get("parts", []):
            return f"must be fixed, got {group}"
    if name in mounts:
        return "cannot also be a wing mount"
    return None


def rig_roles_by_part(groups, upper_parts, lower_parts=(), physics=None):
    """Validate a sparse assignment. Missing parts keep the legacy classifier."""
    if not isinstance(groups, dict):
        raise ValueError("rig_groups must be an object")
    by_part = {}
    for role, entry in groups.items():
        if role not in RIG_ROLES:
            raise ValueError(f"Unknown rig_groups role: {role}")
        if not isinstance(entry, dict) or not isinstance(entry.get("parts"), list):
            raise ValueError(f"rig_groups.{role}.parts must be a list")
        if role == "waist_chain":
            mounts = wing_mounts_by_part(physics or {}).values()
        for name in entry["parts"]:
            if not isinstance(name, str) or not name or not rig_part_allowed(role, name, upper_parts, lower_parts):
                allowed = "upper_body or lower_body" if role == "waist_chain" else "upper_body"
                raise ValueError(f"rig_groups.{role}: {name!r} must belong to {allowed}")
            if role == "waist_chain":
                conflict = waist_chain_conflict(name, physics or {}, mounts)
                if conflict:
                    raise ValueError(f"rig_groups.waist_chain: {name!r} {conflict}")
            if name in by_part:
                raise ValueError(f"Duplicate rig_groups assignment for {name}: {by_part[name]}, {role}")
            by_part[name] = role
    return by_part


def wing_mounts_by_part(physics):
    """Validate optional wing -> rigid mount links without guessing from names."""
    if "swing_wings" not in physics:
        return {}
    wings = physics["swing_wings"]
    if not isinstance(wings, dict) or not isinstance(wings.get("parts"), list):
        raise ValueError("physics_groups.swing_wings.parts must be a list")
    mounts = wings.get("fixed_mounts", {})
    if not isinstance(mounts, dict):
        raise ValueError("swing_wings.fixed_mounts must be an object")
    fixed = (physics.get("fixed") or {}).get("parts", [])
    for wing, mount in mounts.items():
        if (wing not in wings["parts"] or wing in fixed or not isinstance(mount, str)
                or mount not in fixed or mount in wings["parts"]):
            raise ValueError(f"swing_wings.fixed_mounts requires a wing and a fixed part: {wing!r} -> {mount!r}")
    return mounts
