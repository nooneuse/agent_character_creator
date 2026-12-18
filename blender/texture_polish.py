# SPDX-License-Identifier: GPL-3.0-or-later
"""Export a piece mask or composite a same-size edit onto an open rework GLB."""
import argparse
import hashlib
import json
import struct
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from blender.texture_check import triangles, write_png
from blender.uv_inspection import atlas_ids, read_uv


def require(test, message):
    if not test:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def rgb(path, size):
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        require(list(image.size) == [size, size], "底色与修订图尺寸必须相同。")
        image.colorspace_settings.name = "Non-Color"
        image.alpha_mode = "STRAIGHT"
        pixels = np.empty((size, size, 4), np.float32)
        image.pixels.foreach_get(pixels.ravel())
        require(np.all(pixels[:, :, 3] == 1), "含透明像素，请单独处理透明通道。")
        return np.rint(pixels[::-1, :, :3]*255).astype(np.uint8)
    finally:
        bpy.data.images.remove(image)


def base_color(data):
    """Only support one embedded, untransformed, dedicated base color image."""
    magic, version, length, size, kind = struct.unpack_from("<4sIII4s", data)
    require((magic, version, length, kind) == (b"glTF", 2, len(data), b"JSON"), "需要 GLB 2.0")
    doc = json.loads(data[20:20+size])
    binary = data[28+size:]
    require(struct.unpack_from("<I4s", data, 20+size) == (len(binary), b"BIN\0")
            and len(doc["buffers"]) == 1 and "uri" not in doc["buffers"][0]
            and not doc.get("extensionsUsed"), "仅支持无扩展的单缓冲区 GLB。")
    indices, others = set(), set()
    for mat in doc["materials"]:
        pbr = mat["pbrMetallicRoughness"]
        tex = pbr["baseColorTexture"]
        require(not tex.get("texCoord"), "仅支持首层 UV。")
        indices.add(doc["textures"][tex["index"]]["source"])
        for slot in (pbr.get("metallicRoughnessTexture"), mat.get("normalTexture"),
                     mat.get("occlusionTexture"), mat.get("emissiveTexture")):
            if slot:
                others.add(doc["textures"][slot["index"]]["source"])
    require(len(indices) == 1 and not indices & others, "需要一张独立共用的底色图。")
    image = doc["images"][indices.pop()]
    index = image["bufferView"]
    view = doc["bufferViews"][index]
    start = view.get("byteOffset", 0)
    end = start + view["byteLength"]
    require(start % 4 == 0 and end <= len(binary) and image["mimeType"] in ("image/jpeg", "image/png")
            and not any(a.get("bufferView") == index or "sparse" in a for a in doc["accessors"])
            and sum(i.get("bufferView") == index for i in doc["images"]) == 1, "底色数据范围不独立。")

    def replace(png):
        padded = png + bytes(-len(png) % 4)
        stop = end + (-end % 4)
        delta = len(padded) - (stop-start)
        for other in doc["bufferViews"]:
            if other is view:
                continue
            offset = other.get("byteOffset", 0)
            if offset >= stop:
                other["byteOffset"] = offset + delta
            else:
                require(offset + other["byteLength"] <= start, "其他数据与底色重叠。")
        raw = binary[:start] + padded + binary[stop:]
        doc["buffers"][0]["byteLength"] = len(raw)
        image["mimeType"] = "image/png"
        view["byteLength"] = len(png)
        meta = json.dumps(doc, separators=(",", ":")).encode()
        meta += b" " * (-len(meta) % 4)
        return (struct.pack("<4sIII4s", magic, version, 28+len(meta)+len(raw), len(meta), kind)
                + meta + struct.pack("<I4s", len(raw), b"BIN\0") + raw)

    return binary[start:end], replace


def run(workspace, group, part, apply=None):
    ws = Path(workspace).absolute()
    require(ws.resolve() == ws and ws.parent.name == ".rework", "请使用原项目的返工工作区。")
    root = ws.parent.parent
    record = json.loads((ws/"task.json").read_bytes())
    task = record["task"]
    require(task["workspace"] == ws.name and task["project"] == root.name and task["stage"] == "proportion"
            and task["status"] == "open" and record["digest"] == sha(json.dumps(
                task, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()), "返工任务已变化或已结束。")
    files = task["origin"]["files"]
    paths = [p for p in task["paths"] if p == f"textures/texture_{group}.glb" or
             (p.startswith(f"textures/texture_{group}_") and p.endswith(".glb"))]
    require(len(paths) == 1 and Path(paths[0]).parent == Path("textures"), "请选择唯一一份目标贴图副本。")
    path = ws/"files"/paths[0]
    scratch = ws/"scratch"
    require(path.resolve() == path and scratch.resolve() == scratch and path.stat().st_nlink == 1, "请使用独立文件。")
    data = path.read_bytes()
    source, replace = base_color(data)

    def original(rel):
        f = root/rel
        require(f.resolve() == f and sha(f.read_bytes()) == files[rel], "返工基线已变化，请重新核对。")
        return f

    parent, subset = group, None
    plan = "textures/texturePlan.json"
    if plan in files:
        for key, info in json.loads(original(plan).read_bytes()).items():
            for batch in info["batches"]:
                if batch["group"] == group:
                    parent, subset = key, batch["parts"]
    bpy.ops.wm.open_mainfile(filepath=str(original("work/parts_classified.blend")), load_ui=False, use_scripts=False)
    meshes = [o for o in bpy.data.collections["Tex_"+parent].objects
              if o.type == "MESH" and (subset is None or o.name in subset)]
    names = [o.name for o in meshes]
    require(part in names and (subset is None or sorted(names) == sorted(subset)), "该件不在所选任务内。")
    pieces = [triangles(o) for o in meshes]
    owners = np.repeat(np.arange(1, len(names)+1), [len(p) for p in pieces])
    uv, resolution = read_uv(str(path), np.concatenate(pieces))
    require(resolution and resolution[0] == resolution[1] <= 4096 and uv.min() >= 0 and uv.max() <= 1,
            "仅支持 4K 以内的方形底色和 0～1 内的 UV。")
    size = resolution[0]
    ids = atlas_ids(uv, owners, size)
    require(ids is not None, "UV 重叠过多，无法安全生成掩码。")
    mask = ids == names.index(part)+1
    require(mask.any(), "目标没有独占像素。")
    out = Path(tempfile.mkdtemp(dir=scratch, prefix="polish-"))
    src = out/("source.png" if source.startswith(b"\x89PNG") else "source.jpg")
    src.write_bytes(source)
    before = rgb(src, size)
    write_png(out/"original.png", before)
    write_png(out/"mask.png", np.repeat(mask[..., None], 3, axis=2).astype(np.uint8)*255)
    summary = dict(group=group, part=part, sha256=sha(data), size=size, exclusive=int(mask.sum()),
                   overlap=int((ids < 0).sum()), before_bytes=len(data))
    if apply:
        edit = Path(apply).resolve()
        require(edit.parent.parent == scratch and edit.suffix.lower() == ".png"
                and json.loads((edit.parent/"report.json").read_bytes()) == summary, "请用本轮导出目录中的修订 PNG。")
        after = rgb(edit, size)
        after[~mask] = before[~mask]
        changed = (after != before).any(axis=2)
        require(changed.any(), "掩码内没有变化。")
        png = out/"result.png"
        write_png(png, after)
        result = replace(png.read_bytes())
        require(base_color(result)[0] == png.read_bytes() and np.array_equal(rgb(png, size), after),
                "底色回读校验失败。")
        summary.update(changed=int(changed.sum()), outside=int((changed & ~mask).sum()),
                       after_bytes=len(result), result_sha256=sha(result))
        temp = out/"result.glb"
        temp.write_bytes(result)
        require(path.read_bytes() == data and json.loads((ws/"task.json").read_bytes()) == record, "副本已变化。")
        temp.replace(path)
    (out/"report.json").write_text(json.dumps(summary, indent=2))
    print(out, summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace")
    parser.add_argument("group")
    parser.add_argument("part")
    parser.add_argument("--apply")
    run(**vars(parser.parse_args(sys.argv[sys.argv.index("--")+1:])))
