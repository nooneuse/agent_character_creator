# SPDX-License-Identifier: Apache-2.0
"""Shared release texture policy and lossless GLB repacking. No Blender dependency."""
from __future__ import annotations

import hashlib
import json
import re
import struct
import zlib
from pathlib import Path

REGIONS = ("head", "hair", "upper_body", "lower_body", "accessories", "other")
MODES = ("original", "lossless", "quality", "compact", "custom")


def validate_options(value):
    if not isinstance(value, dict) or set(value) - {"mode", "regions"}:
        raise ValueError("贴图设置需要 mode 和可选的 regions 对象。")
    mode = value.get("mode")
    if mode not in MODES:
        raise ValueError("请选择有效的贴图优化模式。")
    if mode != "custom":
        if "regions" in value:
            raise ValueError("仅自定义模式可指定部位。")
        return {"mode": mode}
    regions = value.get("regions")
    if not isinstance(regions, dict) or not regions or set(regions) - set(REGIONS):
        raise ValueError("请选择有效的自定义贴图部位。")
    clean = {}
    for key, rule in regions.items():
        if not isinstance(rule, dict) or set(rule) - {"max_size", "jpeg_quality"}:
            raise ValueError("贴图部位参数不正确。")
        limit, quality = rule.get("max_size", 0), rule.get("jpeg_quality", 0)
        if type(limit) is not int or limit not in (0, 512, 1024, 2048, 4096):
            raise ValueError("贴图长边应为 0、512、1024、2048 或 4096。")
        if type(quality) is not int or not (quality == 0 or 75 <= quality <= 100):
            raise ValueError("JPEG 质量应为 0 或 75 至 100。")
        clean[key] = {"max_size": limit, "jpeg_quality": quality}
    return {"mode": mode, "regions": clean}


def preview_key(geometry, preview_sha256, options):
    """The HD preview covers all embedded images, even with unchanged topology."""
    key = json.dumps([geometry, preview_sha256, options], sort_keys=True).encode()
    return hashlib.sha256(key).hexdigest()


def _rule(options, regions):
    def region_rule(key):
        if options["mode"] == "custom":
            rule = options["regions"].get(key, {})
            return rule.get("max_size", 0), rule.get("jpeg_quality", 0)
        if key not in ("head", "other"):
            if options["mode"] == "quality":
                return (4096 if key == "hair" else 2048), 0
            if options["mode"] == "compact":
                return (2048 if key == "hair" else 1024), 90
        return 0, 0

    if not regions:
        return 0, 0
    sizes, qualities = zip(*(region_rule(key) for key in regions))
    return (0 if 0 in sizes else max(sizes)), (0 if 0 in qualities else max(qualities))


def _uses(doc):
    # All references count, including MToon and duplicate PBR images. Only known
    # colour slots are eligible. A single non-colour/transparent use vetoes resizing.
    images = doc.get("images", [])
    uses = [set() for _ in images]
    protected = {}
    thumb = doc.get("extensions", {}).get("VRMC_vrm", {}).get("meta", {}).get("thumbnailImage")
    if thumb is not None:
        protected[thumb] = "thumbnail"

    eyes = re.compile(r"eye|iris|pupil|lash|cilia|(?:^|_)lid|眼|瞳|睫", re.I)

    def visit(node, region, opaque, path=()):
        if isinstance(node, list):
            for item in node:
                visit(item, region, opaque, path)
        if not isinstance(node, dict):
            return
        if path and path[-1].lower().endswith("texture") and "index" in node:
            tex = doc["textures"][node["index"]]
            if "source" in tex:
                index = tex["source"]
                uses[index].add(region)
                if eyes.search(material.get("name", "")):
                    protected.setdefault(index, "eyes")
                if path not in (("pbrMetallicRoughness", "baseColorTexture"),
                                ("extensions", "VRMC_materials_mtoon", "shadeMultiplyTexture"),
                                ("emissiveTexture",)):
                    protected.setdefault(index, "data")
                if not opaque:
                    protected.setdefault(index, "alpha")
        for key, item in node.items():
            visit(item, region, opaque, path + (key,))

    for material in doc.get("materials", []):
        name = material.get("name", "").lower().removeprefix("acc_mat_")
        region = next((key for key in REGIONS if re.match(key + r"($|[_.-])", name)), "other")
        visit(material, region, material.get("alphaMode", "OPAQUE") == "OPAQUE")
    for i, image in enumerate(images):
        if eyes.search(image.get("name", "")):
            protected.setdefault(i, "eyes")
    return uses, protected


def _png_repack(data):
    """Recompress only IDAT. Keep filters, colour metadata and other chunks verbatim."""
    i, end, pieces = 8, 0, []
    while i + 12 <= len(data):
        size, tag = struct.unpack_from(">I4s", data, i)
        stop = i + size + 12
        if stop > len(data):
            raise ValueError("PNG 数据不完整。")
        if tag == b"IDAT":
            if not pieces:
                start = i
            elif i != end:
                return data
            pieces.append(data[i + 8:stop - 4])
            end = stop
        i = stop
    if not pieces:
        raise ValueError("PNG 缺少图像数据。")
    decoder = zlib.decompressobj()
    raw = decoder.decompress(b"".join(pieces), 128 * 1024 * 1024)
    if not decoder.eof or decoder.unused_data:
        return data
    out = zlib.compress(raw, 6)
    if len(out) + 12 >= end - start:
        return data
    chunk = b"IDAT" + out
    return data[:start] + struct.pack(">I", len(out)) + chunk + struct.pack(">I", zlib.crc32(chunk)) + data[end:]


def _read(path):
    raw = path.read_bytes()
    if len(raw) < 28 or struct.unpack_from("<I", raw, 12)[0] > len(raw) - 28:
        raise ValueError("VRM 文件不完整。")
    magic, version, length, n, tag = struct.unpack_from("<4sIII4s", raw)
    size, kind = struct.unpack_from("<I4s", raw, 20 + n)
    if (magic, version, length, tag, kind, n + size + 28) != (b"glTF", 2, len(raw), b"JSON", b"BIN\0", len(raw)):
        raise ValueError("仅支持标准内嵌 GLB 2.0。")
    doc = json.loads(raw[20:20 + n])
    buffers = doc["buffers"]
    if len(buffers) != 1 or "uri" in buffers[0] or not 0 <= size - buffers[0]["byteLength"] <= 3:
        raise ValueError("VRM 缓冲区不完整。")
    if "EXT_meshopt_compression" in doc.get("extensionsUsed", []):
        raise ValueError("暂不支持带独立压缩缓冲区的 VRM。")
    for view in doc["bufferViews"]:
        offset = view.get("byteOffset", 0)
        if (view["buffer"] != 0 or offset < 0 or view["byteLength"] <= 0
                or offset + view["byteLength"] > buffers[0]["byteLength"]):
            raise ValueError("VRM 缓冲视图越界。")
    return doc, memoryview(raw)[28 + n:]


def _payload(binary, view):
    offset = view.get("byteOffset", 0)
    return binary[offset:offset + view["byteLength"]]


def optimize(source: Path, target: Path, options: dict, encode):
    """Rebuild only the BIN layout. Preserve view indices and non-image payloads."""
    options = validate_options(options)
    size = source.stat().st_size
    report = {"options": options, "before_bytes": size, "after_bytes": size,
              "duplicates": 0, "resized": 0, "images": []}
    if options["mode"] == "original":
        if source != target:
            target.write_bytes(source.read_bytes())
        return report
    doc, binary = _read(source)
    uses, protected = _uses(doc)
    views = doc["bufferViews"]
    groups = {}
    for i, image in enumerate(doc.get("images", [])):
        index = image["bufferView"]
        if "uri" in image or not 0 <= index < len(views):
            raise ValueError("图像索引越界。")
        data = _payload(binary, views[index])
        groups.setdefault(hashlib.sha256(data).digest(), []).append(i)

    replacements = {}
    for indices in groups.values():
        images = [doc["images"][i] for i in indices]
        first = images[0]
        data = bytes(_payload(binary, views[first["bufferView"]]))
        mime = first["mimeType"]
        regions = sorted(set().union(*(uses[i] for i in indices)))
        reason = next((protected[i] for i in indices if i in protected), "")
        limit, quality = _rule(options, regions)
        dims = None
        if mime == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n"):
            w, h, bits, color = struct.unpack_from(">IIBB", data, 16)
            dims = [w, h]
            if color != 2 or bits != 8 or b"tRNS" in data[:data.find(b"IDAT")]:
                reason = reason or "channels"
        elif mime != "image/jpeg":
            reason = reason or "format"
        output, new_mime, new_dims = data, mime, dims
        if not reason and (limit or quality) and (not dims or quality or (limit and max(dims) > limit)):
            candidate, fmt, dims, scaled = encode(data, mime, limit, quality)
            new_dims = dims
            if len(candidate) < len(data):
                output, new_mime, new_dims = candidate, fmt, scaled
            else:
                reason = "no_gain"
        if output is data and mime == "image/png" and reason not in ("thumbnail", "format"):
            output = _png_repack(data)
        report["duplicates"] += len(images) - 1
        report["resized"] += int(dims != new_dims)
        report["images"].append(dict(indices=indices, regions=regions, protected=reason,
                                     before=dims, after=new_dims, mime=new_mime,
                                     source_sha256=hashlib.sha256(data).hexdigest(),
                                     sha256=hashlib.sha256(output).hexdigest(),
                                     before_bytes=len(data) * len(indices), after_bytes=len(output)))
        for image in images:
            image["mimeType"] = new_mime
            replacements[image["bufferView"]] = output

    # A bufferView used for geometry must never be replaced with encoded pixels.
    for accessor in doc.get("accessors", []):
        sparse = accessor.get("sparse", {})
        for item in (accessor, sparse.get("indices", {}), sparse.get("values", {})):
            if item.get("bufferView") in replacements:
                raise ValueError("图像和几何共用缓冲视图，无法安全压缩。")
    out = bytearray()
    offsets = {}
    digests = []
    for i, view in enumerate(views):
        data = replacements[i] if i in replacements else _payload(binary, view)
        digest = hashlib.sha256(data).digest()
        digests.append(digest)
        if i in replacements and digest in offsets:
            offset = offsets[digest]
        else:
            offset = len(out)
            if i in replacements:
                offsets[digest] = offset
            out.extend(data)
            out.extend(bytes(-len(out) % 4))
        view.update(byteOffset=offset, byteLength=len(data))
    doc["buffers"][0]["byteLength"] = len(out)
    meta = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
    meta += b" " * (-len(meta) % 4)
    total = 28 + len(meta) + len(out)
    if total >= size:
        if source != target:
            target.write_bytes(source.read_bytes())
        report.update(duplicates=0, resized=0, images=[], unchanged=True)
        return report
    temp = target.with_suffix(".packing")
    with temp.open("wb") as f:
        f.write(struct.pack("<4sIII4s", b"glTF", 2, total, len(meta), b"JSON"))
        f.write(meta)
        f.write(struct.pack("<I4s", len(out), b"BIN\0"))
        f.write(out)
    del out, replacements, binary
    check, packed = _read(temp)
    if check != doc or any(hashlib.sha256(_payload(packed, v)).digest() != h
                           for v, h in zip(check["bufferViews"], digests)):
        raise ValueError("VRM 重打包校验失败。")
    temp.replace(target)
    report["after_bytes"] = total
    return report
