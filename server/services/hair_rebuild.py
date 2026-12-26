# SPDX-License-Identifier: Apache-2.0
"""A head-only modeling pass in a normal Stage 3 rework workspace."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import shlex
import shutil
import struct
import tempfile
from array import array
from pathlib import Path
from uuid import uuid4

from server.project_store import _now_iso, _sha256_file
from server.services import InvalidInput, hair_design, history, impact
from server.services.candidate_checks import candidate_file
from server.services.candidates import format_handoff
from server.services.references import find_image_rel
from server.services.skirt_weights import _accessor, _at

HEAD = "parts/parts_head_segmented.glb"
SLOT = "parts_head_segmented"
MODES = {"whole": "整套发型", "local": "局部发束"}
SKILL = ".agents/skills/mesh-segmentation-and-grouping"


def inputs(root, project):
    assets = project["assets"]
    selected = project["selected"].get("head")
    source = {}
    if selected:
        asset = assets.get(selected, {})
        path = candidate_file(root, selected, asset)
        digest = _sha256_file(path)
        if asset.get("sha256") and asset["sha256"] != digest:
            raise InvalidInput("选定头模与登记内容不同，请先核对来源。")
        source = dict(slot=selected, path=path.relative_to(root).as_posix(), sha256=digest)
    refs = {}
    for slot in ("concept_three_view", "head_front", "head_left", "head_back", "head_right"):
        rel = find_image_rel(root, assets, slot)
        if rel and history._belongs("refs", rel):
            refs[rel] = _sha256_file(history._path(root, rel))
    return dict(source=source, references=refs)


def prepare(root, project, task, mode, design):
    if task["stage"] != "groups" or task["paths"] != [HEAD] or not isinstance(mode, str) or mode not in MODES:
        raise InvalidInput("重建头发只能使用第三阶段的头部分件 GLB，请指定整发或局部。")
    asset = project["assets"].get(SLOT)
    if asset and (asset["path"] != HEAD or asset.get("sha256") != task["origin"]["files"][HEAD]):
        raise InvalidInput("头部分件和登记不符，请先核对拆件版本。")
    context = inputs(root, project)
    context["mode"] = mode
    context["parts"] = sorted(inventory(root / HEAD))
    context["design"] = hair_design.prepare(design, context["parts"])
    context["handoff"] = ("" if context["design"]["method"] == "reference"
                          else format_handoff(project, stage=3, roles=("head",)))
    return context


def independent(task):
    """Keep old styling advice out of a drawing-led brief, including resumed tasks."""
    design = task.get("hair_rebuild", {}).get("design")
    return bool(design and design.get("method") == "reference")


def brief(task, revision, directory):
    info = task["hair_rebuild"]
    refs = "".join(f"- {key} · {digest}\n" for key, digest in info["references"].items())
    source = info["source"]
    pid = shlex.quote(task["project"])
    cli = f"python3 -m server.cli --projects-root {shlex.quote(str(directory.parents[2]))}"
    options = f"--id {pid} --expected-revision {revision}"
    if independent(task):
        original = "初始副本可能含原发。先在临时场景隔离目标旧发再预览。"
        context = ""
    else:
        original = (f"拆件前对照 {source['slot']} · {source['path']} · SHA-256 {source['sha256']}"
                    if source else "只有本地拆件时，按现有参考判断，缺少原件处标明未验证。")
        check = f"拆件前后对照 · {cli} compare-parts --role head {options}\n" if source else ""
        context = f"{info['handoff']}\n{check}原件清单 · {'、'.join(info['parts'])}\n"
    return (f"\n## Agent 重建头发 · {MODES[info['mode']]}\n"
            f"按 {SKILL}/SKILL.md 和 {SKILL}/references/hair-rebuild.md 制作。\n"
            f"只读参考相对项目目录。{original}\n{refs}{context}"
            f"{hair_design.brief(task, directory, HEAD)}"
            "保护未选区域、脸、五官和饰品。不得上传、重新调用拆件或代为采用。\n"
            "交付完整头部分件 GLB，保持坐标与独立可编辑的零件。编辑稿保存为 scratch/hair.blend。"
            f"用 {cli} rework inspect {options} --workspace {task['workspace']} 核对。"
            "说明零件对应、整头与发件各自的三角面变化、贴图和随动建议。先展示同机位对照，等待用户选择。\n")


def inventory(path, role="head"):
    """Count visible mesh instances. Only uniquely named, geometry-identical parts can inherit labels."""
    label = "头部" if role == "head" else "身体"
    prefix = role + "__"
    try:
        raw = path.read_bytes()
        magic, version, size, length, kind = struct.unpack_from("<4sIII4s", raw)
        doc = json.loads(raw[20:20 + length])
        size_bin, tag = struct.unpack_from("<I4s", raw, 20 + length)
        binary = memoryview(raw)[28 + length:]
        if ((magic, version, size, kind) != (b"glTF", 2, len(raw), b"JSON")
                or (tag, size_bin) != (b"BIN\0", len(binary)) or doc["asset"]["version"] != "2.0"
                or len(doc["buffers"]) != 1 or "uri" in doc["buffers"][0]
                or not 0 <= len(binary) - doc["buffers"][0]["byteLength"] <= 3
                or any("uri" in img for img in doc.get("images", []))):
            raise ValueError
        pending = [(i, "") for i in _at(doc["scenes"], doc.get("scene", 0))["nodes"]]
        parts, seen, cache = {}, set(), {}
        while pending:
            i, parent = pending.pop()
            node = _at(doc["nodes"], i)
            if i in seen:
                raise ValueError
            seen.add(i)
            transform = history._hash([parent, node.get("matrix"), node.get("rotation"),
                                       node.get("scale"), node.get("translation")])
            pending.extend((child, transform) for child in node.get("children", []))
            if "skin" in node or "EXT_mesh_gpu_instancing" in node.get("extensions", {}):
                raise ValueError
            if "mesh" not in node:
                continue
            m = node["mesh"]
            mesh = _at(doc["meshes"], m)
            if m not in cache:
                cache[m] = _mesh(doc, binary, mesh)
            triangles, signature = cache[m]
            name = node.get("name") or mesh.get("name")
            if not isinstance(name, str) or not name.strip() or name.startswith(("body__" if role == "head" else "head__")):
                raise InvalidInput(f"请给{label}零件设置独立名称，避免使用其他部位前缀。")
            key = name if name.startswith(prefix) else prefix + name
            if key in parts:
                raise InvalidInput(f"{label}零件重名，请检查分件 · " + name)
            parts[key] = (triangles, signature, transform)
        if not parts:
            raise ValueError
        return parts
    except InvalidInput as exc:
        raise InvalidInput(f"请检查{label}分件 GLB · " + str(exc).replace("VRM", "GLB")) from exc
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, struct.error, OverflowError, RecursionError) as exc:
        raise InvalidInput(f"请提供含有效静态三角网格和内嵌资源的完整{label} GLB。") from exc


def _mesh(doc, binary, mesh):
    count, fingerprint = 0, hashlib.sha256()
    for prim in mesh["primitives"]:
        if (prim.get("mode", 4) != 4 or prim.get("targets")
                or "KHR_draco_mesh_compression" in prim.get("extensions", {})):
            raise ValueError
        xyz = _accessor(doc, binary, prim["attributes"]["POSITION"], "VEC3", (5126,))
        points = array("f", (x for point in xyz for x in point))
        if not all(map(math.isfinite, points)):
            raise ValueError
        indices = (array("I", (x for x, in _accessor(doc, binary, prim["indices"], "SCALAR", (5121, 5123, 5125))))
                   if "indices" in prim else array("I", range(len(xyz))))
        if len(indices) % 3 or max(indices) >= len(xyz):
            raise ValueError
        fingerprint.update(struct.pack("<QQ", len(points), len(indices)))
        fingerprint.update(points)
        fingerprint.update(indices)
        count += len(indices) // 3
    if not count:
        raise ValueError
    return count, fingerprint.hexdigest()


def inspect(root, project, task, directory, files):
    delta = compare_geometry(root, project, task, directory, files, task["hair_rebuild"])
    review = hair_design.observation(task, directory, task["origin"]["files"][HEAD], files[HEAD]["sha256"])
    return dict(observation=review, **delta)


def compare_geometry(root, project, task, directory, files, info, *, lock_transforms=False):
    current = inputs(root, project)
    if any(info[k] != v for k, v in current.items()):
        raise InvalidInput("选定头模或参考图已变化，请核对后重新创建。")
    before = inventory(root / HEAD)
    after = before if files[HEAD]["sha256"] == task["origin"]["files"][HEAD] else inventory(directory / "files" / HEAD)
    if lock_transforms:
        moved = sorted(k for k in before.keys() & after.keys() if before[k][2] != after[k][2])
        if moved:
            raise InvalidInput("请保留原件变换 · " + "、".join(moved))
    kept = sorted(k for k, v in before.items() if after.get(k) == v)
    changed_locks = sorted(set(info.get("design", {}).get("locked", [])) - set(kept))
    if changed_locks:
        raise InvalidInput("几何锁零件有变动或缺失，请恢复后再检查 · " + "、".join(changed_locks))
    unchanged = sum(before[k][0] for k in kept)

    def stats(parts):
        total = sum(v[0] for v in parts.values())
        return dict(triangles=total, changed_triangles=total - unchanged, parts=len(parts),
                    by_part={k: v[0] for k, v in parts.items()})

    return dict(before=stats(before), after=stats(after), kept=kept,
                removed=sorted(before.keys() - after.keys()), added=sorted(after.keys() - before.keys()),
                modified=sorted((before.keys() & after.keys()) - set(kept)))


def regroup(groups, kept):
    """Ignore old labels and offsets for replaced or ambiguous geometry, including reused names."""
    updated = copy.deepcopy(groups)

    def keep(name):
        return not name.startswith("head__") or name in kept

    for field in ("texture_groups", "material_groups", "physics_groups", "rig_groups"):
        entries = updated.get(field, {})
        for key, entry in list(entries.items()):
            parts = [p for p in entry.get("parts", []) if keep(p)]
            if len(parts) != len(entry.get("parts", [])):
                if not parts:
                    del entries[key]
                    continue
                entry["parts"] = parts
                for field_name in ("polygons", "vertices", "group_glb"):
                    entry.pop(field_name, None)
                if "part_count" in entry:
                    entry["part_count"] = len(parts)
            if "fixed_mounts" in entry:
                entry["fixed_mounts"] = {p: m for p, m in entry["fixed_mounts"].items() if keep(p) and keep(m)}
    if "part_nudges" in updated:
        updated["part_nudges"] = {p: v for p, v in updated["part_nudges"].items() if keep(p)}
    return updated


def stage_groups(root, current, target, kept, staging, sources):
    path = impact.GROUPS
    if current["config"]:
        target["config"] = regroup(current["config"], set(kept))
    if path not in current["files"]:
        return
    existing = json.loads(history._path(root, path).read_bytes())
    updated = regroup(existing, set(kept))
    if updated == existing:
        return
    dest = staging / "groups"
    dest.write_bytes(history._encode(updated))
    target["files"][path] = dict(bytes=dest.stat().st_size, mtime_ns=str(dest.stat().st_mtime_ns),
                                 sha256=_sha256_file(dest))
    sources[path] = dest


def save(directory, report, files, *, role=None, kind="hair"):
    if (not role and not report.get(kind)) or not report["can_accept"]:
        raise InvalidInput("请先完成并检查对应的重建副本。")
    rel = f"parts/parts_{role}_segmented.glb" if role else HEAD
    key = uuid4().hex
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        folder = Path(tmp) / "candidate"
        folder.mkdir()
        model = folder / f"{role or 'head'}.glb"
        shutil.copyfile(history._path(directory, "files/" + rel), model)
        history._check(model, files[rel]["sha256"])
        blend = history._path(directory, f"scratch/{kind}.blend")
        blend_digest = None
        if not role and blend.is_file():
            blend_digest = _sha256_file(blend)
            shutil.copyfile(blend, folder / f"{kind}.blend")
            history._check(folder / f"{kind}.blend", blend_digest)
        folder.rename(directory / key)
    return dict(key=key, saved_at=_now_iso(), sha256=files[rel]["sha256"], blend=bool(blend_digest),
                blend_sha256=blend_digest)
