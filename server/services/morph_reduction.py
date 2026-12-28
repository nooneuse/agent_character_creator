# SPDX-License-Identifier: Apache-2.0
"""Derive test poses from the actual VRM binds. Never infer a role from a mesh name."""
from itertools import product

from server.services import InvalidInput
from server.services.vrm_diff import FACE, LOOK


def bindings(model, node_index):
    mesh = model.doc["meshes"][model.nodes[node_index]["mesh"]]
    names = mesh.get("extras", {}).get("targetNames", [])
    if (len(mesh["primitives"]) != 1 or not names or len(names) > 64 or
            any(not isinstance(k, str) or not k for k in names) or len(set(names)) != len(names)
            or len(names) != len(mesh["primitives"][0].get("targets", []))):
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
