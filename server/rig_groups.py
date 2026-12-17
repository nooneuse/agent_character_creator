# SPDX-License-Identifier: Apache-2.0
"""Data-only contract shared by Local Core and the standalone Blender scripts."""

RIG_ROLES = {
    "left_hand": ("hand", "left"), "right_hand": ("hand", "right"),
    "left_sleeve": ("sleeve", "left"), "right_sleeve": ("sleeve", "right"),
    "torso": ("torso", "center"), "waist_chain": ("waist_chain", "center"),
}


def rig_roles_by_part(groups, upper_parts):
    """Validate a sparse assignment. Missing parts keep the legacy classifier."""
    if not isinstance(groups, dict):
        raise ValueError("rig_groups must be an object")
    by_part = {}
    for role, entry in groups.items():
        if role not in RIG_ROLES:
            raise ValueError(f"Unknown rig_groups role: {role}")
        if not isinstance(entry, dict) or not isinstance(entry.get("parts"), list):
            raise ValueError(f"rig_groups.{role}.parts must be a list")
        for name in entry["parts"]:
            if not isinstance(name, str) or not name or name not in upper_parts:
                raise ValueError(f"rig_groups.{role}: {name!r} is not an upper_body part")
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
