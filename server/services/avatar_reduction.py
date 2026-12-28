# SPDX-License-Identifier: Apache-2.0
"""Budget the visible, exported avatar. No bpy or project writes here."""
from server.services import InvalidInput, history
from server.services.vrm_diff import Model

BLEND = "work/character_vrm_ready.blend"
VRM = "exports/avatar_preview.vrm"
VERSION = 1


def inventory(model):
    if model.unreadable:
        raise InvalidInput("无法完整核对 VRM · " + "、".join(sorted(model.unreadable)))
    parts = {}
    for i in sorted(model.active):
        node = model.nodes[i]
        if "mesh" not in node:
            continue
        name = node["name"]
        primitives = model.groups["mesh"][name]["primitives"]
        mesh = model.doc["meshes"][node["mesh"]]
        count = sum(p["triangles"] for p in primitives)
        if not count:
            raise InvalidInput("无法核算空网格 · " + name)
        morph = any(p.get("targets") for p in mesh["primitives"])
        reason = ("多图元" if len(primitives) != 1 else "形态键" if morph else
                  "小件" if count <= 12 else "")
        parts[name] = dict(triangles=count, vertices=sum(p["vertices"] for p in primitives),
                           primitives=len(primitives), skin="skin" in node, morph=morph,
                           protected=reason, physics=node.get("extras", {}).get("acc_physics_group"))
    if not parts:
        raise InvalidInput("没有可计数的网格。")
    return parts


def source(root, project):
    files = {}
    for rel, slot in ((BLEND, "work_character_vrm_ready"), (VRM, "export_avatar_preview")):
        digest = project["assets"].get(slot, {}).get("sha256")
        history._check(history._path(root, rel), digest)
        files[rel] = digest
    return dict(project=project["id"], revision=project["revision"], files=files,
                version=VERSION)


def inspect(root, project):
    identity = source(root, project)
    parts = inventory(Model(history._path(root, VRM).read_bytes()))
    return dict(source=identity, token=history._hash(identity), parts=parts,
                total=sum(p["triangles"] for p in parts.values()))
