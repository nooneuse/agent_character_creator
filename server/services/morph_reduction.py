# SPDX-License-Identifier: Apache-2.0
"""Derive test poses from the actual VRM binds. Never infer a role from a mesh name."""
from itertools import product

from server.services import InvalidInput
from server.services.vrm_diff import FACE, LOOK
from server.services.skirt_weights import _accessor


def bindings(model, node_index):
    mesh = model.doc["meshes"][model.nodes[node_index]["mesh"]]
    names = mesh.get("extras", {}).get("targetNames", [])
    primitives = mesh["primitives"]
    if (not primitives or len({p.get("material") for p in primitives}) != len(primitives)
            or not names or len(names) > 64 or
            any(not isinstance(k, str) or not k for k in names) or len(set(names)) != len(names)
            or any(len(names) != len(p.get("targets", [])) for p in primitives)):
        return {}
    presets = {}
    for role, expr in model.vrm.get("expressions", {}).get("preset", {}).items():
        if role not in FACE + LOOK:
            continue
        values = {}
        for bind in expr.get("morphTargetBinds", []):
            if bind["node"] == node_index:
                key = names[bind["index"]]
                w = bind["weight"]
                if not 0 <= w <= 1 or key in values:
                    return {}
                if w:
                    values[key] = w
        if values:
            presets[role] = values
    if set(names) != {key for row in presets.values() for key in row}:
        return {}
    return dict(names=names, presets=presets)


def samples(mapping):
    """Return unique pose vectors. Linear return paths reuse the same samples."""
    presets, names = mapping["presets"], mapping["names"]
    poses = {}

    def add(label, **mix):
        weights = [sum(w * presets.get(role, {}).get(k, 0) for role, w in mix.items()) for k in names]
        vector = tuple(min(1., w) for w in weights)
        poses.setdefault(vector, label)

    add("neutral")
    for key in names:
        poses.setdefault(tuple(float(k == key) for k in names), "key/" + key)
    for role in presets:
        for t in (.25, .5, .75, 1.):
            add(f"{role}/{t}", **{role: t})
    moods = ("happy", "relaxed", "sad", "angry", "surprised")
    acts = ("blink", "blinkLeft", "blinkRight", "aa", "ih", "ou", "ee", "oh")
    for mood, act in product(moods, acts):
        if mood not in presets or act not in presets:
            continue
        for w, t in product((.25, .5, .75, 1.), repeat=2):
            add(f"{mood}/{w}+{act}/{t}", **{mood: w, act: t * (1-w if mood == "happy" else 1)})
    for h, v in product(("lookLeft", "lookRight"), ("lookUp", "lookDown")):
        for role, w in (("blink", 0), ("blink", .5), ("blink", 1), ("happy", .5), ("happy", 1)):
            add(f"{h}+{v}+{role}/{w}", **{h: 1, v: 1, role: w})
    if len(poses) > 1024:
        raise InvalidInput("形变采样过大，请保留该分件。")
    return dict(names=names, labels=list(poses.values()), weights=list(poses))


def vertices(model, name):
    """Pair the exported position and all morph deltas, independent of index order."""
    node = next(n for n in model.nodes if n["name"] == name)
    mesh = model.doc["meshes"][node["mesh"]]
    result = set()
    for slot, prim in enumerate(mesh["primitives"]):
        indices = [prim["attributes"]["POSITION"]] + [t["POSITION"] for t in prim["targets"]]
        arrays = [_accessor(model.doc, model.binary, i, "VEC3", (5126,)) for i in indices]
        if len({len(a) for a in arrays}) != 1:
            raise InvalidInput("形态键顶点数不符 · " + name)
        result.update((slot, *row) for row in zip(*arrays))
    return result


def verify(original, candidate, changed):
    """Permit new topology hashes only for proven submeshes of the original morphs."""
    def mapping(model, name):
        return bindings(model, next(i for i in model.active if model.nodes[i]["name"] == name))

    allowed = set()
    for name in changed:
        before, after = mapping(original, name), mapping(candidate, name)
        if not before or before != after or not vertices(candidate, name) <= vertices(original, name):
            raise InvalidInput("表情绑定或形态键顶点来源改变 · " + name)
        for key in before["names"]:
            target = name + "/" + key
            def states(model):
                return [(a["default"], bool(a["moved"])) for a in model.groups["expression"][target]]
            if states(original) != states(candidate):
                raise InvalidInput("形态键失效或默认值变化 · " + target)
            allowed.add(target)
    return allowed


def binding_signature(item, allowed):
    if not isinstance(item, dict) or "morphTargetBinds" not in item:
        return item
    return dict(item, morphTargetBinds=[
        dict(bind, delta=None) if bind["target"] in allowed else bind
        for bind in item["morphTargetBinds"]])
