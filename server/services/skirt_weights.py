# SPDX-License-Identifier: Apache-2.0
"""Read exported VRM 1.0 skin weights, independently of the live animation and Blender."""
from __future__ import annotations

import hashlib
import json
import math
import struct
import tempfile
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

from server.project_store import ProjectStore, _sha256_file
from server.services import InvalidInput, checked_project, decode_base64_bytes


def master_path(pdir: Path, assets: dict):
    paths = ("exports/avatar_preview.vrm", assets.get("export_avatar_preview", {}).get("path"))
    return max((rel for rel in paths if rel and (pdir / rel).is_file()),
               key=lambda rel: (pdir / rel).stat().st_mtime_ns, default=None)


def preview_path(pdir: Path, assets: dict):
    # Registered copies preserve mtime. Prefer the standard filename on a tie.
    candidates = ("exports/avatar.vrm", master_path(pdir, assets))
    return max((rel for rel in candidates if rel and (pdir / rel).is_file()),
               key=lambda rel: (pdir / rel).stat().st_mtime_ns, default=None)


def _at(items, index):
    if type(index) is not int or not 0 <= index < len(items):
        raise InvalidInput(f"VRM 索引越界：{index}")
    return items[index]


def _glb(data):
    magic, version, size, length, kind = struct.unpack_from("<4sIII4s", data)
    if (magic, version, size, kind) != (b"glTF", 2, len(data), b"JSON"):
        raise InvalidInput("需要完整的二进制 VRM 1.0 文件。")
    doc = json.loads(data[20:20 + length])
    size, kind = struct.unpack_from("<I4s", data, 20 + length)
    binary = memoryview(data)[28 + length:]
    if kind != b"BIN\0" or size != len(binary) or not doc.get("extensions", {}).get("VRMC_vrm"):
        raise InvalidInput("缺少 VRM 1.0 数据或内嵌缓冲区。")
    return doc, binary


def _accessor(doc, binary, index, shape, types, weights=False):
    acc = _at(doc["accessors"], index)
    dtype = acc["componentType"]
    if ("sparse" in acc or acc["type"] != shape or dtype not in types
            or bool(acc.get("normalized")) != (weights and dtype != 5126)):
        raise InvalidInput(f"不支持的 VRM 顶点格式，accessor {index}。")
    view = _at(doc["bufferViews"], acc["bufferView"])
    fmt = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}[dtype]
    item = struct.Struct("<" + fmt * {"SCALAR": 1, "VEC2": 2, "MAT4": 16, "VEC3": 3, "VEC4": 4}[shape])
    offset, start = view.get("byteOffset", 0), acc.get("byteOffset", 0)
    stride, count = view.get("byteStride", item.size), acc["count"]
    if (view["buffer"] != 0 or "EXT_meshopt_compression" in view.get("extensions", {})
            or min(offset, start) < 0 or count < 1 or stride < item.size
            or start + (count - 1) * stride + item.size > view["byteLength"]
            or offset + view["byteLength"] > len(binary)):
        raise InvalidInput(f"VRM 数据范围异常或不支持压缩，accessor {index}。")
    values = [item.unpack_from(binary, offset + start + i * stride) for i in range(count)]
    if acc.get("normalized"):
        divisor = 255 if dtype == 5121 else 65535
        return [tuple(w / divisor for w in row) for row in values]
    return values


def _vertices(doc, binary, node, prim):
    attrs = prim["attributes"]
    if prim.get("mode", 4) != 4 or "KHR_draco_mesh_compression" in prim.get("extensions", {}):
        raise InvalidInput("目前仅检查未压缩的三角网格。")
    joints = _at(doc["skins"], node["skin"])["joints"]
    points = _accessor(doc, binary, attrs["POSITION"], "VEC3", (5126,))
    sets = {k.split("_")[1] for k in attrs if k.startswith(("JOINTS_", "WEIGHTS_"))}
    if "0" not in sets:
        raise InvalidInput("网格缺少 JOINTS_0 或 WEIGHTS_0。")
    influences = [defaultdict(float) for _ in points]
    for suffix in sorted(sets):
        ids = _accessor(doc, binary, attrs["JOINTS_" + suffix], "VEC4", (5121, 5123))
        weights = _accessor(doc, binary, attrs["WEIGHTS_" + suffix], "VEC4", (5121, 5123, 5126), True)
        if len(ids) != len(points) or len(weights) != len(points):
            raise InvalidInput("顶点与蒙皮数据长度不一致。")
        for row, indices, values in zip(influences, ids, weights):
            for i, w in zip(indices, values):
                if not math.isfinite(w) or w < 0:
                    raise InvalidInput("存在无效权重。")
                if w:
                    bone = _at(joints, i)
                    _at(doc["nodes"], bone)
                    row[bone] += w
    faces = ([i for i, in _accessor(doc, binary, prim["indices"], "SCALAR", (5121, 5123, 5125))]
             if "indices" in prim else list(range(len(points))))
    if len(faces) % 3 or max(faces) >= len(points) or not all(math.isfinite(v) for p in points for v in p):
        raise InvalidInput("三角面索引或顶点位置无效。")
    # Primitives may share accessors. Keep only referenced rows and their original indices.
    used = sorted(set(faces))
    remap = {old: new for new, old in enumerate(used)}
    return [points[i] for i in used], [influences[i] for i in used], [remap[i] for i in faces], used


def _bones(doc):
    ext = doc["extensions"]
    human = {b["node"]: key for key, b in ext["VRMC_vrm"]["humanoid"]["humanBones"].items()}
    chains = defaultdict(list)
    for i, spring in enumerate(ext.get("VRMC_springBone", {}).get("springs", [])):
        name = spring.get("name") or f"spring_{i}"
        for joint in spring["joints"]:
            chains[joint["node"]].append(name)
    bones = {}
    for i, node in enumerate(doc["nodes"]):
        role, names = human.get(i), chains[i]
        if role == "hips":
            category = "hips"
        elif role in ("leftUpperLeg", "leftLowerLeg", "rightUpperLeg", "rightLowerLeg"):
            category = "leftLeg" if role.startswith("left") else "rightLeg"
        elif not role and any(name.lower().startswith("skirt") for name in names):
            category = "skirt"
        else:
            category = "other"
        bones[i] = dict(name=node.get("name") or f"node_{i}", role=role, chains=names, category=category)
    return bones


CATEGORIES = ("hips", "skirt", "leftLeg", "rightLeg", "legs", "other")


def _summary(rows):
    # Means include vertices without this influence. Combined leg peaks are per vertex.
    stats = {key: dict(mean=0, peak=0, count=0) for key in CATEGORIES}
    bones = {}
    for location, weights, totals in rows:
        for key, value in totals.items():
            if value:
                s = stats[key]
                s["count"] += 1
                s["mean"] += value
                if value > s["peak"]:
                    s.update(peak=value, location=location)
        for bone, value in weights.items():
            s = bones.setdefault(bone, dict(node=bone, mean=0, peak=0, count=0))
            s["mean"] += value
            s["count"] += 1
            if value > s["peak"]:
                s.update(peak=value, location=location)
    for s in [*stats.values(), *bones.values()]:
        s["mean"] /= max(1, len(rows))
    return dict(vertices=len(rows), unweighted=sum(not w for _, w, _ in rows),
                non_unit=sum(abs(sum(w.values()) - 1) > 0.001 for _, w, _ in rows if w),
                categories=stats, bones=sorted(bones.values(), key=lambda b: -b["mean"]))


def _scene_nodes(doc):
    # Some exporters keep alternate scenes in the file. Follow Studio's default scene.
    if not doc.get("scenes"):
        return range(len(doc["nodes"]))
    pending = list(_at(doc["scenes"], doc.get("scene", 0)).get("nodes", []))
    active = set()
    while pending:
        index = pending.pop()
        if index not in active:
            pending.extend(_at(doc["nodes"], index).get("children", []))
            active.add(index)
    return sorted(active)


def analyze(data, extra_node=None, with_geometry=False):
    doc, binary = _glb(data)
    bones = _bones(doc)
    skirt = {i for i, b in bones.items() if b["category"] == "skirt"}
    parts, geometry, candidates, all_rows, warnings = [], [], [], [], []
    for index in _scene_nodes(doc):
        node = doc["nodes"][index]
        if "mesh" not in node:
            continue
        group = node.get("extras", {}).get("acc_physics_group")
        tagged = group == "swing_skirt"
        name = node.get("name") or f"node_{index}"
        if "skin" not in node:
            if tagged:
                warnings.append(f"{name} 标为裙摆但未绑定蒙皮。")
            continue
        candidates.append(dict(node=index, name=name, group=group))
        mesh = _at(doc["meshes"], node["mesh"])
        if not mesh["primitives"]:
            raise InvalidInput(f"{name} 缺少网格图元。")
        chunks = [_vertices(doc, binary, node, p) for p in mesh["primitives"]]
        influenced = any(skirt.intersection(w) for _, rows, _, _ in chunks for w in rows)
        if not (tagged or influenced or extra_node == index):
            continue
        rows = []
        for primitive, (points, influences, faces, used) in enumerate(chunks):
            if with_geometry:
                geometry.append(dict(node=index, points=points, influences=influences, indices=faces))
            for vertex, point, weights in zip(used, points, influences):
                totals = defaultdict(float)
                for bone, value in weights.items():
                    totals[bones[bone]["category"]] += value
                totals["legs"] = totals["leftLeg"] + totals["rightLeg"]
                location = dict(node=index, primitive=primitive, vertex=vertex, position=point)
                rows.append((location, weights, totals))
        parts.append(dict(node=index, name=name, group=group, tagged=tagged, influenced=influenced, **_summary(rows)))
        all_rows.extend(rows)
    if extra_node is not None and not any(p["node"] == extra_node for p in parts):
        raise InvalidInput("请指定当前 VRM 中已蒙皮的网格节点。")
    if not skirt:
        warnings.append("未识别以 Skirt 开头的 SpringBone 链。自定义链按其他骨骼列出。")
    if not all_rows:
        warnings.append("未识别裙摆分件，可手动选择已蒙皮的网格。")
    regions = []
    if all_rows:
        heights = [loc["position"][1] for loc, _, _ in all_rows]
        low, high = min(heights), max(heights)
        bands = [[], [], []]
        for y, row in zip(heights, all_rows):
            bands[min(2, int(3 * (y - low) / (high - low))) if high > low else 1].append(row)
        for i, band in enumerate(bands):
            regions.append(dict(y_min=low + (high - low) * i / 3, y_max=low + (high - low) * (i + 1) / 3,
                                **_summary(band)))
    total = _summary(all_rows)
    report = dict(sha256=hashlib.sha256(data).hexdigest(), parts=parts, total=total, regions=regions,
                  bones={b["node"]: bones[b["node"]] for b in total["bones"]}, warnings=warnings)
    return dict(report=report, geometry=geometry, candidates=candidates)


def _inspection_source(store, project_id, body):
    if body.get("expected_revision") is None:
        raise InvalidInput("请提供 expected_revision。")
    project = checked_project(store, project_id, body)
    pdir = store.project_dir(project_id)
    def selected():
        key = body.get("preview_source")
        if key is None:
            return preview_path(pdir, project["assets"])
        if key == "master":
            return master_path(pdir, project["assets"])
        if key == "release":
            return "exports/avatar.vrm" if (pdir / "exports/avatar.vrm").is_file() else None
        from server.services.rework import preview_candidate
        return preview_candidate(pdir, project, key)

    source = selected()
    if not source:
        raise InvalidInput("请先导出 VRM。")
    path = pdir / source
    if pdir.resolve() not in path.resolve().parents or path.suffix.lower() != ".vrm":
        raise InvalidInput("请使用当前项目内的 VRM 文件。")

    def verify_source(digest):
        checked_project(store, project_id, body)
        if (selected() != source or not path.is_file()
                or _sha256_file(path) != digest):
            raise InvalidInput("检查期间 VRM 已变化，请重新检查。")

    return project, pdir, source, verify_source


def _save_bundle(pdir, folder, filename, png, report, verify_source):
    try:
        data = decode_base64_bytes(png)
    except (ValueError, TypeError, AttributeError) as exc:
        raise InvalidInput("缺少检查图。") from exc
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or not data.endswith(bytes.fromhex("0000000049454e44ae426082")):
        raise InvalidInput("请提供完整的 PNG 检查图。")
    root = pdir / "work" / folder
    root.mkdir(parents=True, exist_ok=True)
    dest = root / uuid4().hex
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        work = Path(tmp)
        (work / filename).write_bytes(data)
        (work / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        verify_source(report.get("sha256"))
        work.rename(dest)
    return dest.relative_to(pdir).as_posix()


def _attachment_instruction(data, end):
    """Check the shape of the client report. The browser owns deformation sampling."""
    def index(n):
        return type(n) is int and n >= 0

    def valid_point(point, allow_surface):
        if not isinstance(point, dict) or not all(index(point.get(k)) for k in ("node", "primitive")):
            return False
        if index(point.get("vertex")):
            return "face" not in point and "barycentric" not in point
        face, bary = point.get("face"), point.get("barycentric")
        return (allow_surface and isinstance(face, list) and len(face) == 3 and all(map(index, face))
                and isinstance(bary, list) and len(bary) == 3
                and all(type(x) in (int, float) and -1e-6 <= x <= 1.000001 for x in bary)
                and abs(sum(bary) - 1) <= 1e-6)

    if (not isinstance(data, dict) or data.get("intent") not in ("unspecified", "fixed", "swing", "leg", "seam")
            or not valid_point(data.get("a"), False) or not valid_point(data.get("b"), True)
            or all(data["a"].get(k) == data["b"].get(k) for k in ("node", "primitive", "vertex"))):
        raise InvalidInput("请指定两个不同的附着点及预期关系。")
    tracks = [data]
    if "tip" in data:
        tip = data["tip"]
        if (not isinstance(tip, dict) or not valid_point(tip.get("c"), False)
                or any(all(tip["c"].get(k) == data[label].get(k) for k in ("node", "primitive", "vertex"))
                       for label in ("a", "b"))):
            raise InvalidInput("请选择独立的末端 C。")
        tracks.append(tip)
    for pair in tracks:
        for mode in ("off", "on"):
            track = pair.get(mode)
            if not isinstance(track, dict) or not isinstance(track.get("frames"), list) or len(track["frames"]) != end + 1:
                raise InvalidInput("附着点回放记录不完整。")
    return (
        "检查 attachment 的预期关系、饰品 A 与参考 B 的位置和局部权重。先核对选点是否符合设计。"
        "对照物理关和开时的间距 gapMm 与相对物理关 F0 的局部位移 driftMm，定位峰值及邻帧。"
        "测接缝时比较同一对点在起始、过渡和最大间距帧的变化。含 tip 时分别核对根部 A 与末端 C 相对 B 的位移，"
        "复看回落，区分挂点偏移、局部形变和允许的末端摆动。必要时补拍其他角度或更换参考点。"
        "只分析，不修改角色。"
    )


# Inclusive last frame in the fixed 60 Hz review, independent of live playback.
LIBRARY_END = {
    "stride": 148, "stroll": 164, "run": 100, "jog": 100,
    **dict.fromkeys(("idle", "sway", "wave", "waveHigh", "reach", "stretch", "leftTurn",
                     "aboutTurn", "squat", "crouch", "pickup", "lift"), 299),
}


HAND_ACTIONS = {"grasp": 120, "raise": 144, "wrist": 150, "Thumb": 120, "Index": 120,
                "Middle": 120, "Ring": 120, "Little": 120}


def _strain_instruction(data, end):
    def valid(value):
        return type(value) in (int, float) and 0 <= value < math.inf

    if (not isinstance(data, dict) or data.get("side") not in ("left", "right")
            or data.get("focus") not in ("palm", "wrist", "shoulder")
            or data.get("baseline") != "bind" or data.get("physics") is not False
            or not valid(data.get("minMm")) or not valid(data.get("radiusMm"))
            or not isinstance(data.get("frames"), list) or len(data["frames"]) != end + 1):
        raise InvalidInput("请提供完整的拉伸检查记录。")
    for frame in data["frames"]:
        if (not isinstance(frame, dict) or type(frame.get("count")) is not int
                or type(frame.get("above")) is not int or not 0 <= frame["above"] <= frame["count"]):
            raise InvalidInput("拉伸边数无效。")
        edge = frame.get("worst")
        if frame["count"] and (not isinstance(edge, dict) or not valid(edge.get("ratio"))
                               or not valid(edge.get("restMm")) or not valid(edge.get("currentMm"))):
            raise InvalidInput("缺少当前帧最大伸长边的数据。")
    return (
        "核对 strain 中的侧别、部位、采样范围与缺失指骨。按物理关闭的同帧原材质和热力图，复查 T 姿势与动作过渡。"
        "结合 frames 的 above 数量峰值、worst 的图元和顶点、原长与当前长度定位。伸长超过 50% 仅用于提示。"
        "结合 seam.peak 核对同位点是否本应相连，跨版本按部件和 bindPositionM 复核选点。"
        "区分自然弯曲与异常尖角、拉丝，必要时换角度或补测接缝。只分析，不修改角色。"
    )


def save_dynamics(store: ProjectStore, project_id: str, body: dict):
    """Archive client-side runtime observations without changing project state."""
    project, pdir, source, verify_source = _inspection_source(store, project_id, body)
    report = body.get("report")
    if (not isinstance(report, dict) or not isinstance(report.get("chains"), list)
            or not isinstance(report.get("view"), dict) or report.get("fps") != 60
            or report.get("action") not in ("walk", "wide", "recover", "recoverRight", "stop", "drag", "brake",
                                             "jump", "turn", *HAND_ACTIONS, *LIBRARY_END)):
        raise InvalidInput("缺少动态验收记录。")
    frames = report["view"].get("frames")
    if (not isinstance(frames, list) or len(frames) != 4 or type(report.get("end")) is not int
            or any(type(f) is not int or not 0 <= f <= report["end"] for f in frames)):
        raise InvalidInput("请提供有效的关键帧。")
    report = dict(report, source=source, project=project_id, revision=project["revision"], origin="studio-playback")

    if report["action"] in LIBRARY_END and report["end"] != LIBRARY_END[report["action"]]:
        raise InvalidInput("请核对内置动作的帧数。")
    if report["action"] in HAND_ACTIONS and (report["end"] != HAND_ACTIONS[report["action"]]
                                              or not ("strain" in report or "attachment" in report)):
        raise InvalidInput("请核对手部与肩部的动作记录。")
    if "strain" in report:
        if "attachment" in report or report["action"] not in (*HAND_ACTIONS, *LIBRARY_END):
            raise InvalidInput("请核对拉伸检查动作。")
        title = "手部与肩部拉伸检查"
        guide = "docs/deformation.md"
        review = _strain_instruction(report["strain"], report["end"])
    elif "attachment" in report:
        title = "饰品跟随与接缝检查"
        guide = "docs/attachment-tracking.md"
        review = _attachment_instruction(report["attachment"], report["end"])
    else:
        title = "裙摆动态验收"
        guide = "docs/skirt-dynamics.md"
        review = (
            "对照相同帧的物理关与开，指出具体动作、机位、帧号和裙片。结合裙链与各碰撞体的接触帧，"
            "复查跟腿、穿模、翻折与回落。负间距是检测点在该次求解时的接触，不等于网格穿模。"
            "缺少证据时说明还需要哪些机位或连续帧。只分析，不修改角色。"
        )
    if report["action"] in LIBRARY_END:
        review = "按 `docs/motion-library.md` 在同一动作与机位复核关键帧和过渡，留意身体轮廓与服装跟随。" + review
    directory = _save_bundle(pdir, "skirt_dynamics", "frames.png", body.get("png"), report, verify_source)
    instruction = (
        f"# {title} · {project_id} · rev {project['revision']}\n"
        f"在 `{pdir / directory}` 查看 frames.png 和 report.json，核对 `{source}` 的 SHA-256。参考 `{guide}`。\n"
        f"{review}"
    )
    return dict(directory=directory, agent_instruction=instruction)


def inspect_skirt(store: ProjectStore, project_id: str, body: dict, *, with_geometry=False):
    project, pdir, source, verify_source = _inspection_source(store, project_id, body)
    extra = body.get("node")
    if extra is not None and type(extra) is not int:
        raise InvalidInput("网格节点编号无效。")
    bundle = "png" in body
    try:
        result = analyze((pdir / source).read_bytes(), extra, with_geometry and not bundle)
    except InvalidInput:
        raise
    except (OSError, KeyError, IndexError, AttributeError, ValueError, TypeError, struct.error) as exc:
        raise InvalidInput(f"无法解析 VRM 蒙皮数据：{exc}") from exc
    report = result["report"]
    report.update(source=source, project=project_id, revision=project["revision"], extra_node=extra)
    if report["total"]["non_unit"] or report["total"]["unweighted"]:
        report["warnings"].append("存在零权重或权重和偏离 1 的顶点，报告保留原始值。")

    if not bundle:
        verify_source(report.get("sha256"))
        return result
    if body.get("sha256") != report["sha256"] or not report["parts"]:
        raise InvalidInput("VRM 已变化或没有可检查分件，请重新检查。")
    view = body.get("view")
    modes = {*CATEGORIES, "dominant", *(f"bone:{n}" for n in report["bones"])}
    if (not isinstance(view, dict) or str(view.get("mode")) not in modes
            or view.get("isolated_node") not in [None, *(p["node"] for p in report["parts"])]):
        raise InvalidInput("所选分件或着色模式已变化，请重新检查。")
    report["view"] = view
    directory = _save_bundle(pdir, "skirt_checks", "weights.png", body["png"], report, verify_source)
    instruction = (
        f"# 裙摆权重检查 · {project_id} · rev {project['revision']}\n"
        f"在 `{pdir / directory}` 查看 weights.png 和 report.json，核对 `{source}` 的 SHA-256 和选区。"
        "参考 `docs/skirt-weights.md`。\n"
        "按分件查看髋骨、裙链及左右大小腿的平均值、峰值和位置。区分外裙、内衬、腿环和应随裙片运动的饰品。"
        "结合角色设计列出可疑位置和验证动作，不能仅凭静态权重断言穿模。"
        "另看侧后方行走、收脚和静止左右横拖，记录翻折与回落。本次只分析，不修改模型。"
    )
    return dict(directory=directory, agent_instruction=instruction)
