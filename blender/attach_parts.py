# SPDX-License-Identifier: GPL-3.0-or-later
"""Append fitted attachments to the native rig without round-tripping the body."""
import json
import re
import struct
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

CONVERT = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))


def read(path):
    data = path.read_bytes()
    size = struct.unpack_from("<I", data, 12)[0]
    return json.loads(data[20:20 + size]), memoryview(data)[28 + size:]


def load_materials(doc, binary, start, directory):
    # Let the installed VRM importer reconstruct the MToon node trees. Only
    # append these materials from the temporary scene, never its body or rig.
    names = {}
    for i, mat in enumerate(doc.get("materials", [])):
        mat["name"] = f"FitMaterial_{i}"
        if i >= start:
            names[i] = mat["name"]
    if not names:
        return {}
    raw = json.dumps(doc).encode()
    raw += b" " * (-len(raw) % 4)
    temp = directory / "materials.vrm"
    with temp.open("wb") as f:
        f.write(struct.pack("<4sIII4s", b"glTF", 2, 28+len(raw)+len(binary), len(raw), b"JSON"))
        f.write(raw)
        f.write(struct.pack("<I4s", len(binary), b"BIN\0"))
        f.write(binary)
    result = bpy.ops.import_scene.vrm(filepath=str(temp), use_addon_preferences=False,
                                      extract_textures_into_folder=False, enable_mtoon_outline_preview=False)
    if "FINISHED" not in result:
        raise ValueError("部件材质导入失败")
    bpy.ops.file.pack_all()
    library = directory / "materials.blend"
    bpy.data.libraries.write(str(library), {bpy.data.materials[k] for k in names.values()}, fake_user=True)
    return names


def local(n):
    if "matrix" in n:
        return Matrix(np.reshape(n["matrix"], (4, 4)).T)
    x, y, z, w = n.get("rotation", (0, 0, 0, 1))
    return Matrix.LocRotScale(Vector(n.get("translation", (0, 0, 0))),
                              Quaternion((w, x, y, z)), Vector(n.get("scale", (1, 1, 1))))


def accessor(doc, binary, i):
    a = doc["accessors"][i]
    v = doc["bufferViews"][a["bufferView"]]
    # The shared writer repacks all attachment attributes.
    dtype = np.dtype({5121:"u1", 5123:"<u2", 5125:"<u4", 5126:"<f4"}[a["componentType"]])
    width = {"SCALAR":1, "VEC2":2, "VEC3":3, "VEC4":4, "MAT4":16}[a["type"]]
    values = np.ndarray((a["count"], width), dtype, binary, v["byteOffset"],
                        strides=(v.get("byteStride", width*dtype.itemsize), dtype.itemsize))
    return values / np.iinfo(dtype).max if a.get("normalized") else values


def add_mesh(doc, binary, index, arm, world, names, materials):
    node = doc["nodes"][index]
    skin = doc["skins"][node["skin"]] if "skin" in node else None
    def get(i):
        return accessor(doc, binary, i)
    if skin:
        binds = get(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
        rest = np.stack([np.array(CONVERT @ world(j)) for j in skin["joints"]]) @ binds
        # One common rest transform is required to bake the fitting offset
        # without changing the shape when a joint begins to rotate.
        if not np.allclose(rest, rest[0], atol=2e-5):
            raise ValueError("部件关节的绑定姿态不一致，请在源工程整理后重试")
        transform = rest[0]
    else:
        transform = np.array(CONVERT @ world(index))
    for p in doc["meshes"][node["mesh"]]["primitives"]:
        a = p["attributes"]
        positions = get(a["POSITION"]) @ transform[:3,:3].T + transform[:3,3]
        faces = (get(p["indices"]) if "indices" in p else np.arange(len(positions))).reshape(-1,3)
        if np.linalg.det(transform[:3,:3]) < 0:
            faces = faces[:,::-1]
        data = bpy.data.meshes.new(node["name"])
        data.from_pydata(positions.tolist(), [], faces.tolist())
        data.update()
        if "material" in p:
            data.materials.append(materials[p["material"]])
        for key in sorted(a):
            if key.startswith("TEXCOORD_"):
                uv = get(a[key])[faces.flatten()].copy()
                uv[:,1] = 1 - uv[:,1]
                layer = data.uv_layers.new(name=key)
                layer.data.foreach_set("uv", uv.astype(np.float32).ravel())
            elif key.startswith("COLOR_"):
                color = get(a[key])
                if color.shape[1] == 3:
                    color = np.column_stack((color, np.ones(len(color))))
                data.color_attributes.new(key, "FLOAT_COLOR", "POINT").data.foreach_set(
                    "color", color.astype(np.float32).ravel())
        if "NORMAL" in a:
            normals = get(a["NORMAL"]) @ np.linalg.inv(transform[:3,:3])
            normals /= np.maximum(1e-12, np.linalg.norm(normals, axis=1, keepdims=True))
            data.shade_smooth()
            data.normals_split_custom_set_from_vertices(normals.tolist())
        obj = bpy.data.objects.new(node["name"], data)
        bpy.context.scene.collection.objects.link(obj)
        obj.parent = arm
        obj.matrix_parent_inverse = arm.matrix_world.inverted()
        obj.modifiers.new("Armature", "ARMATURE").object = arm
        if skin:
            groups = [obj.vertex_groups.new(name=names[j]) for j in skin["joints"]]
            for v, (js, ws) in enumerate(zip(get(a["JOINTS_0"]), get(a["WEIGHTS_0"]))):
                for j, w in zip(js, ws):
                    if w:
                        groups[j].add([v], float(w), "REPLACE")
        else:
            obj.vertex_groups.new(name=names[index]).add(list(range(len(positions))), 1, "REPLACE")


def springs(arm, base, fitted, names):
    sb = arm.data.vrm_addon_extension.spring_bone1
    count = len(base["extensions"].get("VRMC_springBone", {}).get("springs", []))
    if len(sb.springs) != count:
        raise ValueError("原工程与预览的物理链数量不同")
    spec = fitted["extensions"].get("VRMC_springBone", {})
    for s in spec.get("springs", [])[count:]:
        chain = sb.add_spring()
        chain.vrm_name = s["name"]
        if "center" in s:
            chain.center.bone_name = names[s["center"]]
        for j in s["joints"]:
            joint = chain.add_joint()
            joint.node.bone_name = names[j["node"]]
            joint.hit_radius = j.get("hitRadius", 0)
            joint.stiffness = j.get("stiffness", 1)
            joint.gravity_power = j.get("gravityPower", 0)
            joint.gravity_dir = CONVERT.to_3x3() @ Vector(j.get("gravityDir", (0,-1,0)))
            joint.drag_force = j.get("dragForce", .5)
        for ref in s.get("colliderGroups", []):
            group = sb.add_collider_group()
            group.vrm_name = s["name"] + "_contact"
            for idx in spec["colliderGroups"][ref]["colliders"]:
                c = spec["colliders"][idx]
                matches = [x for x in sb.colliders if x.node.bone_name == names[c["node"]]
                           and x.shape_type.lower() in c["shape"]]
                if len(matches) != 1:
                    raise ValueError("工程碰撞体无法唯一匹配")
                group.add_collider().collider_uuid = matches[0].uuid
            chain.add_collider_group().collider_group_uuid = group.uuid


def build(source, preview, fitted, output, exported):
    base, _ = read(preview)
    doc, binary = read(fitted)
    nodes = doc["nodes"]
    start = len(base["nodes"])
    parents = {c:i for i,n in enumerate(nodes) for c in n.get("children", [])}
    def world(i):
        m = local(nodes[i])
        while i in parents:
            i = parents[i]
            m = local(nodes[i]) @ m
        return m

    titles = [m.get("name", "Attachment") for m in doc.get("materials", [])]
    materials = load_materials(doc, binary, len(base.get("materials", [])), output.parent)
    bpy.ops.wm.open_mainfile(filepath=str(source), use_scripts=False)
    bpy.context.preferences.filepaths.save_version = 0
    if materials:
        groups = set(bpy.data.node_groups)
        with bpy.data.libraries.load(str(output.parent / "materials.blend"), link=False) as (_, dest):
            dest.materials = list(materials.values())
        materials = dict(zip(materials, dest.materials))
        # Library append may suffix shared MToon groups (.001 etc.). The
        # add-on recognizes only its canonical output group on export.
        for group in set(bpy.data.node_groups) - groups:
            if group.name.startswith("VRM Add-on MToon "):
                existing = bpy.data.node_groups.get(re.sub(r"\.\d{3}$", "", group.name))
                if existing in groups:
                    group.user_remap(existing)
        for i, mat in materials.items():
            mat.name = titles[i]
            if "VRMC_materials_mtoon" in doc["materials"][i].get("extensions", {}):
                if not mat.vrm_addon_extension.mtoon1.enabled:
                    raise ValueError("无法保留 MToon 材质 " + mat.name)
    arm = bpy.data.objects["AvatarArmature"]
    human = doc["extensions"]["VRMC_vrm"]["humanoid"]["humanBones"]
    names = {v["node"]:nodes[v["node"]]["name"] for v in human.values()}
    inv = arm.matrix_world.inverted() @ CONVERT
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bones = arm.data.edit_bones
    created = []
    for i in range(start, len(nodes)):
        if "skin" in nodes[i]:
            continue
        bone = bones.new(nodes[i]["name"])
        names[i] = bone.name
        bone.head = (inv @ world(i)).translation
        bone.tail = bone.head + Vector((0,0,.02))
        created.append(i)
    for i in created:
        parent = parents[i]
        bone = bones[names[i]]
        bone.parent = bones[names[parent]]
        if parent < start and (bone.parent.head - (inv @ world(parent)).translation).length > .001:
            raise ValueError("当前预览与工程挂点错位")
        for c in nodes[i].get("children", []):
            tip = bones[names[c]].head
            if (tip-bone.head).length > .0001:
                bone.tail = tip
                break
    bpy.ops.object.mode_set(mode="OBJECT")
    # Keep part identity and usage notes with the editable scene. Local node
    # indices from the transient GLB have no meaning in a later export.
    installed = {bone.get("acc_part_id") for bone in arm.data.bones}
    for i in created:
        info = nodes[i].get("extras", {}).get("accPart")
        if info:
            if info["id"] in installed:
                raise ValueError("工程已安装此部件 " + info["name"])
            bone = arm.data.bones[names[i]]
            bone["acc_part_id"] = info["id"]
            bone["acc_part_info"] = json.dumps({k:v for k,v in info.items() if k != "meshes"}, ensure_ascii=False)
    for i in range(start, len(nodes)):
        if "mesh" in nodes[i]:
            add_mesh(doc, binary, i, arm, world, names, materials)
    springs(arm, base, doc, names)
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    result = bpy.ops.export_scene.vrm(filepath=str(exported), export_invisibles=False,
                                      export_only_selections=False, armature_object_name=arm.name,
                                      ignore_warning=True)
    if "FINISHED" not in result:
        raise ValueError("组装预览导出失败")


if __name__ == "__main__":
    build(*(Path(arg).resolve() for arg in sys.argv[sys.argv.index("--")+1:]))
