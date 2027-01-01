# SPDX-License-Identifier: Apache-2.0
"""Read-only VRM comparison. Resolve glTF references before comparing values."""
from __future__ import annotations

from collections import defaultdict
import hashlib
from functools import lru_cache
import math
import struct

from server.services import InvalidInput
from server.services.history import _hash
from server.services.skirt_weights import _accessor, _at, _glb, _vertices

GROUPS = {
    "mesh": "网格与拓扑", "skin": "蒙皮权重", "skeleton": "骨架与静置姿态",
    "constraint": "节点约束", "physics": "弹簧链与碰撞体", "expression": "表情与形变", "gaze": "视线",
    "material": "材质、贴图与 UV",
}
FACE = "blink blinkLeft blinkRight aa ih ou ee oh happy relaxed surprised angry sad".split()
LOOK = "lookLeft lookRight lookUp lookDown".split()
ERRORS = (InvalidInput, ValueError, KeyError, IndexError, TypeError, AttributeError, struct.error, OverflowError)


def _scene_nodes(doc, nodes):
    if "scenes" not in doc:
        return set(range(len(nodes)))
    pending = list(_at(doc["scenes"], doc.get("scene", 0)).get("nodes", []))
    active = set()
    while pending:
        i = pending.pop()
        if i in active:
            raise InvalidInput("场景节点重复或存在循环。")
        active.add(i)
        pending.extend(_at(nodes, i).get("children", []))
    return active


def _effective_count(path):
    """Inspect only bound deltas, without requiring unique names or a complete rig."""
    doc, binary = _glb(path.read_bytes())
    ext = doc["extensions"]["VRMC_vrm"]
    if ext.get("specVersion") != "1.0":
        raise InvalidInput("请检查 VRM 1.0 版本。")
    nodes = doc.get("nodes", [])
    active = _scene_nodes(doc, nodes)
    presets = ext.get("expressions", {}).get("preset", {})

    @lru_cache(maxsize=None)
    def moved(mesh_index, index):
        found = False
        for prim in _at(doc["meshes"], mesh_index)["primitives"]:
            target = _at(prim.get("targets", []), index)
            if "POSITION" not in target:
                continue
            delta = _accessor(doc, binary, target["POSITION"], "VEC3", (5126,))
            if len(delta) != _at(doc["accessors"], prim["attributes"]["POSITION"])["count"]:
                raise InvalidInput("表情目标顶点数量不匹配。")
            if "indices" in prim:
                indices = _accessor(doc, binary, prim["indices"], "SCALAR", (5121, 5123, 5125))
                offsets = (_at(delta, i) for i, in indices)
            else:
                offsets = delta
            found |= any(any(row) for row in offsets)
        return found

    total = 0
    for key in FACE:
        expr = presets.get(key, {})
        effective = False
        for field in ("materialColorBinds", "textureTransformBinds"):
            for bind in expr.get(field, []):
                _at(doc.get("materials", []), bind["material"])
                effective = True
        for bind in expr.get("morphTargetBinds", []):
            node, weight = bind["node"], bind["weight"]
            mesh = _at(nodes, node)["mesh"]
            if not math.isfinite(weight) or not 0 <= weight <= 1:
                raise InvalidInput("请检查表情绑定权重。")
            effective |= node in active and weight > 0 and moved(mesh, bind["index"])
        total += effective
    return total


@lru_cache(maxsize=16)
def _display_count(path, stamp):
    return _effective_count(path)


def preview_expression_count(root, *, verify=False):
    """Only cache display reads. Admission and acceptance re-read the actual preview."""
    path = root / "exports/avatar_preview.vrm"
    try:
        if not path.is_file() or path.resolve() != path.absolute():
            return None
        if verify:
            return _effective_count(path)
        stat = path.stat()
        return _display_count(path, (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    except ERRORS + (OSError,):
        return None


def _sorted(values):
    def identity(value):
        if isinstance(value, dict):
            return (value.get("node") or value.get("name") or value.get("target") or "", _hash(value))
        return ("", _hash(value))
    return sorted(values, key=identity)


class Model:
    def __init__(self, data):
        self.doc, self.binary = _glb(data)
        self.vrm = self.doc["extensions"]["VRMC_vrm"]
        self.nodes = self.doc["nodes"]
        self.parents = {}
        self.groups = {key: {} for key in GROUPS}
        self.issues = defaultdict(list)
        self.unreadable = set()
        self.active = _scene_nodes(self.doc, self.nodes)
        self.bindings = {}
        self.weights = {}
        self.targets = {}
        self.effective = set()
        self.materials = self.doc.get("materials", [])
        for items in (self.nodes, self.materials):
            if any(not isinstance(x.get("name"), str) or not x["name"] for x in items) or len({x["name"] for x in items}) != len(items):
                raise InvalidInput("节点或材质无名称或重名，无法唯一配对。")
        for parent in self.nodes:
            for i in parent.get("children", []):
                if i in self.parents:
                    raise InvalidInput("节点存在多个父级。")
                self.parents[i] = parent["name"]
        self.read(["skeleton", "skin"], self.skeleton)
        self.read(["constraint"], self.constraints)
        self.read(["physics"], self.physics)
        self.read(["material"], self.material)
        for i, node in enumerate(self.nodes):
            if "mesh" in node:
                self.read(["mesh", "skin", "material", "expression"], self.mesh, i, node)
        self.read(["expression", "gaze"], self.expressions)

    def read(self, groups, fn, *args):
        try:
            fn(*args)
        except ERRORS as err:
            self.unreadable.update(groups)
            for key in groups:
                self.issues[key].append(f"{fn.__name__} 无法完整解析 · {err}")

    def node(self, i):
        return _at(self.nodes, i)["name"]

    def transform(self, i):
        n = self.nodes[i]
        return dict(active=i in self.active, parent=self.parents.get(i), **{k: n[k] for k in
                    ("matrix", "rotation", "translation", "scale") if k in n})

    def skeleton(self):
        out = self.groups["skeleton"]
        human = self.vrm["humanoid"]["humanBones"]
        out["humanoid"] = {k: self.node(v["node"]) for k, v in human.items()}
        for i, n in enumerate(self.nodes):
            if "mesh" not in n:
                out["node/" + n["name"]] = self.transform(i)
        for skin in self.doc.get("skins", []):
            joints = [self.node(i) for i in skin["joints"]]
            matrices = (_accessor(self.doc, self.binary, skin["inverseBindMatrices"], "MAT4", (5126,))
                        if "inverseBindMatrices" in skin else [None] * len(joints))
            if len(matrices) != len(joints) or len(set(joints)) != len(joints):
                raise InvalidInput("蒙皮关节与逆绑定矩阵无法对应。")
            binding = dict(zip(joints, matrices))
            skin_id = _hash(binding)
            for joint, matrix in binding.items():
                out.setdefault("bind/" + joint, []).append(matrix)
            for n in self.nodes:
                if "skin" in n and _at(self.doc["skins"], n["skin"]) is skin:
                    self.bindings[n["name"]] = binding
                    self.groups["skin"][n["name"]] = dict(binding=skin_id)
        for key, value in out.items():
            if key.startswith("bind/"):
                out[key] = _sorted(value)

    def constraints(self):
        # VRMC_node_constraint 1.0 lives on the destination, including mesh nodes.
        axes = {"roll": ("X", "Y", "Z"),
                "aim": ("PositiveX", "NegativeX", "PositiveY", "NegativeY", "PositiveZ", "NegativeZ")}
        out = self.groups["constraint"]
        for node in self.nodes:
            ext = node.get("extensions", {})
            if "VRMC_node_constraint" not in ext:
                continue
            name = node["name"]
            spec = ext["VRMC_node_constraint"]
            if spec["specVersion"] != "1.0":
                raise InvalidInput(f"{name} 的节点约束版本不受支持")
            rules = spec["constraint"]
            kinds = set(rules) - {"extensions", "extras"}
            if len(kinds) != 1 or not kinds <= {"rotation", "aim", "roll"}:
                raise InvalidInput(f"{name} 的约束类型不明确")
            kind = kinds.pop()
            rule = rules[kind]
            source = self.node(rule["source"])
            weight = rule.get("weight", 1)
            if source == name or type(weight) not in (int, float) or not 0 <= weight <= 1:
                raise InvalidInput(f"{name} 的来源或跟随量无效")
            entry = dict(type=kind, source=source, weight=weight)
            if kind in axes:
                axis = rule[kind + "Axis"]
                if axis not in axes[kind]:
                    raise InvalidInput(f"{name} 的约束轴无效")
                entry["axis"] = axis
            out[name] = entry

    def physics(self):
        ext = self.doc["extensions"].get("VRMC_springBone", {})
        out = self.groups["physics"]
        colliders = [dict(c, node=self.node(c["node"])) for c in ext.get("colliders", [])]
        groups = [dict(g, colliders=_sorted(_at(colliders, i) for i in g["colliders"]))
                  for g in ext.get("colliderGroups", [])]
        for prefix, items in (("collider", colliders), ("group", groups)):
            for item in items:
                key = prefix + "/" + (item.get("node") or item.get("name") or "未命名")
                out.setdefault(key, []).append(item)
        for key in out:
            out[key] = _sorted(out[key])
        for s in ext.get("springs", []):
            joints = [dict(j, node=self.node(j["node"])) for j in s["joints"]]
            name = s.get("name") or joints[0]["node"]
            if not isinstance(name, str) or name in out:
                raise InvalidInput("裙链或弹簧链重名 · " + name)
            out[name] = dict(s, joints=joints, center=self.node(s["center"]) if "center" in s else None,
                             colliderGroups=_sorted(_at(groups, i) for i in s.get("colliderGroups", [])))

    def material(self):
        images = []
        for image in self.doc.get("images", []):
            view = _at(self.doc["bufferViews"], image["bufferView"])
            start, length = view.get("byteOffset", 0), view["byteLength"]
            if view["buffer"] or start < 0 or length <= 0 or start + length > len(self.binary):
                raise InvalidInput("贴图数据范围异常。")
            images.append(hashlib.sha256(self.binary[start:start+length]).hexdigest())

        def resolve(value):
            if isinstance(value, list):
                return [resolve(x) for x in value]
            if not isinstance(value, dict):
                return value
            if "index" in value:
                tex = _at(self.doc["textures"], value["index"])
                sampler = _at(self.doc["samplers"], tex["sampler"]) if "sampler" in tex else {}
                return dict(value, index=dict(image=_at(images, tex["source"]), sampler=sampler))
            return {k: resolve(v) for k, v in value.items()}

        for mat in self.materials:
            self.groups["material"][mat["name"]] = resolve(mat)

    def mesh(self, i, n):
        name = n["name"]
        mesh = _at(self.doc["meshes"], n["mesh"])
        shapes = mesh.get("extras", {}).get("targetNames", [])
        parts, slots, rows = [], [], []
        targets = defaultdict(list)
        for p in mesh["primitives"]:
            attrs = p["attributes"]
            def values(index, shape):
                return _accessor(self.doc, self.binary, index, shape, (5126,))

            if "skin" in n:
                points, influences, faces, used = _vertices(self.doc, self.binary, n, p)
                rows.extend(tuple(sorted((self.node(j), w) for j, w in r.items())) for r in influences)
            else:
                if p.get("mode", 4) != 4:
                    raise InvalidInput("仅支持三角网格。")
                points = values(attrs["POSITION"], "VEC3")
                used = list(range(len(points)))
                faces = ([v for v, in _accessor(self.doc, self.binary, p["indices"], "SCALAR", (5121, 5123, 5125))]
                         if "indices" in p else used)
                if len(faces) % 3 or max(faces) >= len(points):
                    raise InvalidInput("三角面索引无效。")

            def digest(index, shape):
                data = values(index, shape)
                return _hash([data[v] for v in used])

            parts.append(dict(vertices=len(points), triangles=len(faces)//3, topology=_hash(faces),
                              position=_hash(points), normal=digest(attrs["NORMAL"], "VEC3") if "NORMAL" in attrs else None))
            slots.append(dict(material=_at(self.materials, p["material"])["name"] if "material" in p else None,
                              uv={k: digest(v, "VEC2") for k, v in attrs.items() if k.startswith("TEXCOORD_")}))
            for idx, target in enumerate(p.get("targets", [])):
                delta = values(target["POSITION"], "VEC3")
                offsets = [delta[v] for v in used]
                targets[idx].append(dict(position=_hash(offsets), moved=sum(any(v) for v in offsets),
                                         **{k: digest(a, "VEC3") for k, a in target.items() if k != "POSITION"}))
        self.groups["mesh"][name] = dict(transform=self.transform(i), primitives=parts)
        defaults = n.get("weights", mesh.get("weights", []))
        self.groups["material"]["slots/" + name] = slots
        if rows:
            self.weights[name] = rows
            self.groups["skin"].setdefault(name, {})["weights"] = _hash(rows)
        for idx, data in targets.items():
            key = name + "/" + (_at(shapes, idx) if shapes else "#" + str(idx))
            if key in self.groups["expression"]:
                raise InvalidInput("形态键重名 · " + key)
            for part in data:
                part["default"] = _at(defaults, idx) if defaults else 0
            self.targets[i, idx] = key
            self.groups["expression"][key] = data

    def expressions(self):
        out = self.groups["expression"]
        for kind, expressions in self.vrm.get("expressions", {}).items():
            for name, expr in expressions.items():
                item = dict(expr)
                effective = False
                for field in ("materialColorBinds", "textureTransformBinds"):
                    if field in expr:
                        item[field] = _sorted(dict(b, material=_at(self.materials, b["material"])["name"])
                                              for b in expr[field])
                        effective |= bool(item[field])
                morph = []
                for b in expr.get("morphTargetBinds", []):
                    key = self.targets[b["node"], b["index"]]
                    effective |= (b["node"] in self.active and b["weight"] > 0
                                  and any(part["moved"] for part in out[key]))
                    morph.append(dict(target=key, weight=b["weight"], delta=_hash(out[key])))
                item.update(morphTargetBinds=_sorted(morph), bound=effective)
                if effective and kind == "preset":
                    self.effective.add(name)
                out[kind + "/" + name] = item
        gaze = self.groups["gaze"]
        look = self.vrm.get("lookAt")
        if look:
            gaze["lookAt"] = look
            if look.get("type", "bone") == "expression":
                for name in LOOK:
                    if "preset/" + name in out:
                        gaze[name] = out["preset/" + name]
                    if name not in self.effective:
                        self.issues["gaze"].append("缺少有效方向绑定 · " + name)
            elif look.get("type", "bone") == "bone":
                human = self.groups["skeleton"].get("humanoid", {})
                eyes = [human.get(key) for key in ("leftEye", "rightEye")]
                gaze["eyes"] = eyes
                for eye in eyes:
                    if eye:
                        gaze["node/" + eye] = self.groups["skeleton"].get("node/" + eye)
                if not all(eyes) or eyes[0] == eyes[1]:
                    self.issues["gaze"].append("缺少独立的左右眼骨。")
            else:
                self.issues["gaze"].append("无法识别视线驱动方式。")
            for key, value in look.items():
                if key.startswith("rangeMap") and value.get("outputScale") == 0:
                    self.issues["gaze"].append("方向幅度为零 · " + key)
        missing = [name for name in FACE if name not in self.effective]
        if missing:
            self.issues["expression"].append(f"13 项中 {len(missing)} 项缺少有效绑定 · " + "、".join(missing))
