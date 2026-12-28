# SPDX-License-Identifier: Apache-2.0
"""Build a reviewable, version-bound report without promoting any files."""
from __future__ import annotations

import json
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.release_service import find_blender_bin
from server.project_store import _sha256_file
from server.services import InvalidInput, history
from server.services.vrm_diff import ERRORS, GROUPS, Model

REPORT_VERSION = 2


def scope(value):
    if not isinstance(value, dict) or any(
        k not in GROUPS or not isinstance(names, list) or not names or
        any(not isinstance(n, str) or not n.strip() or len(n) > 512 for n in names)
        for k, names in value.items()
    ):
        raise InvalidInput("预期范围应为检查类别到对象名称列表的映射，整类用 *。")
    return value


def fields(a, b, prefix=""):
    if a == b:
        return
    if type(a) is type(b) and isinstance(a, (dict, list)):
        if isinstance(a, list):
            a, b = dict(enumerate(a)), dict(enumerate(b))
        for key in sorted(a.keys() | b.keys()):
            path = f"{prefix}.{key}" if prefix else str(key)
            if key in a and key in b:
                yield from fields(a[key], b[key], path)
            else:
                yield path
    else:
        yield prefix or "value"


def group(key, before, after, expected, issues=()):
    changes = []
    allowed = expected.get(key, [])
    for name in sorted(before.keys() | after.keys()):
        a, b = before.get(name), after.get(name)
        if a == b:
            continue
        state = "added" if name not in before else "removed" if name not in after else "changed"
        match = name in allowed or "*" in allowed
        changes.append(dict(name=name, state=state, fields=list(fields(a, b)), before=a, after=b,
                            scope=("expected" if match else "unexpected") if expected else "undeclared"))
    status = "changed" if changes else "unknown" if issues else "same" if before else "missing"
    return dict(key=key, label=GROUPS[key], status=status, changes=changes,
                issues=list(dict.fromkeys(issues)), before=len(before), after=len(after))


def same_topology(a, b, name):
    def layout(model):
        return [(p["vertices"], p["topology"]) for p in model.groups["mesh"][name]["primitives"]]
    return layout(a) == layout(b)


def skin_details(change, a, b):
    name = change["name"]
    old, new = a.weights.get(name), b.weights.get(name)
    if not old or not new or len(old) != len(new) or not same_topology(a, b, name):
        change["note"] = "新增、缺失或拓扑变化，无法逐顶点对应。"
        return
    counts = Counter()
    changed = 0
    examples = []
    for i, (left, right) in enumerate(zip(old, new)):
        if left == right:
            continue
        changed += 1
        x, y = dict(left), dict(right)
        counts.update(k for k in x.keys() | y.keys() if x.get(k) != y.get(k))
        if len(examples) < 5:
            examples.append(dict(row=i, before=x, after=y))
    change.update(changed_rows=changed, total_rows=len(old), bones=dict(counts), examples=examples)


def classify_skin(result, a, b):
    # A shared joint palette may grow on every mesh. Only collapse verified
    # matches with unchanged matrices for all joints actually used by the mesh.
    direct = []
    tables = defaultdict(list)
    for change in result["changes"]:
        skin_details(change, a, b)
        name = change["name"]
        if change["fields"] == ["binding"] and change.get("changed_rows") == 0:
            used = {bone for row in a.weights[name] for bone, _ in row}
            affected = sorted(j for j in used if a.bindings[name][j] != b.bindings[name][j])
            if not affected and used:
                key = change["before"]["binding"], change["after"]["binding"], change["scope"]
                tables[key].append(name)
                continue
            if affected:
                change["changed_bind_matrices"] = affected
        direct.append(change)
    result["changes"] = direct
    result["binding_only"] = [dict(before=old, after=new, scope=scope, meshes=names)
                              for (old, new, scope), names in tables.items()]


def compare_vrm(left, right, expected):
    try:
        a, b = Model(left), Model(right)
    except ERRORS as err:
        return [group(k, {}, {}, expected, [f"VRM 无法配对 · {err}"]) for k in GROUPS]
    groups = []
    for key in GROUPS:
        issues = [side + " · " + issue for side, model in (("原件", a), ("副本", b)) for issue in model.issues[key]]
        if key in a.unreadable or key in b.unreadable:
            # A partial parse is not evidence of additions or removals.
            groups.append(group(key, {}, {}, expected, issues))
            continue
        if key == "skin":
            for name in sorted(a.weights.keys() & b.weights.keys()):
                if not same_topology(a, b, name):
                    issues.append("两版 · " + name + " 拓扑变化，无法确认权重对应。")
        result = group(key, a.groups[key], b.groups[key], expected, issues)
        if key == "skin":
            classify_skin(result, a, b)
        groups.append(result)
    return groups


def compare_blend(paths, expected, runner):
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "scene.json"
        runner = runner or BlenderRunner(find_blender_bin)
        result = runner.run(BLENDER_SCRIPTS / "rework_snapshot.py", [*map(str, paths), str(out)],
                            factory_startup=True, timeout=120)
        if result.returncode:
            raise InvalidInput("Blender 读取失败，请检查场景与版本。")
        a, b = json.loads(out.read_bytes())
        return [group(k, a[k], b[k], expected) for k in a]


def build(root, directory, task, report, expected, blend, runner, preview):
    sources = []
    before = task.get("repair", task["origin"])["files"]
    if "repair" in task:
        root = directory / "baseline"
    for path in task["paths"]:
        if path != preview and not path.endswith(".blend"):
            continue
        paths = [history._path(base, path) for base in (root, directory / "files")]
        item = dict(path=path, original=before[path], preview=_sha256_file(paths[1]),
                    groups=[], issues=[])
        sources.append(item)
        if path == preview:
            item["groups"] = compare_vrm(*(p.read_bytes() for p in paths), expected)
        elif blend:
            try:
                item["groups"] = compare_blend(paths, expected, runner)
            except (*ERRORS, OSError, RuntimeError, subprocess.TimeoutExpired) as err:
                item["issues"].append(f"场景未能检查 · {err}")
        else:
            item["issues"].append("未检查场景内部。可选用 Blender 子进程补查。")
    if not sources:
        raise InvalidInput("请选择含场景或预览 VRM 的返工工作区。")
    groups = [g for source in sources for g in source["groups"]]
    changes = [c for g in groups for c in g["changes"]]
    counts = Counter(c["scope"] for c in changes)
    binding_counts = Counter()
    for g in groups:
        for table in g.get("binding_only", []):
            binding_counts[table["scope"]] += len(table["meshes"])
    checks = ["head", "face", "gaze", "hands", "walk", "drag", "stop"]
    changed = {g["key"] for g in groups for c in g["changes"]
               if c["state"] == "changed" or g["key"] == "constraint"}
    if "expression_reduction" in task:
        checks = ["face", "gaze", "head", "hands", "walk", "drag", "stop"]
    elif changed & {"physics", "skin", "constraint"}:
        checks = ["walk", "drag", "stop", "hands", "head", "face", "gaze"]
    elif changed & {"expression", "gaze"}:
        checks = ["face", "gaze", "head", "hands", "walk", "drag", "stop"]
    if "repair" in task:
        checks = ["quickLook", "reversal", "sideStop", "stride", "run", "aboutTurn", "crouch", "stop"]
    elif task["stage"] == "rig":
        checks = ["squat", "crouch", "run", "pickup", *checks]
    return dict(version=REPORT_VERSION, binding_counts=dict(binding_counts),
                token=report.get("file_token", report["token"]), workspace=task["workspace"], expected=expected,
                project=task["project"], stage=task["stage"], base_revision=task["base_revision"],
                feedback=task["feedback"],
                goal=task["goal"], preserve=task["preserve"], sources=sources,
                counts=dict(counts), checks=checks if "preview" in report else [],
                other_files=[p for p in report["changed"] if p not in {s["path"] for s in sources}])


def review(diff):
    """Group matching identities, never sum vertex rows or infer equivalence of fields."""
    entries = {}
    coverage = []
    for index, source in enumerate(diff["sources"]):
        groups = {g["key"]: g for g in source["groups"]}
        coverage.append((Path(source["path"]).suffix, groups))
        for key, g in groups.items():
            for pos, change in enumerate(g["changes"]):
                entry = entries.setdefault((key, change["name"]), dict(
                    key=key, name=change["name"], scope=change["scope"], records={}))
                entry["records"][index] = pos

    items = []
    for entry in entries.values():
        positions = entry.pop("records")
        formats = {coverage[i][0] for i in positions}
        vrm_binding = entry["key"] == "expression" and entry["name"].startswith(("preset/", "custom/"))
        states = []
        for index, (suffix, groups) in enumerate(coverage):
            group_data = groups.get(entry["key"])
            if index in positions:
                state = group_data["changes"][positions[index]]["state"]
            elif not group_data:
                state = "unchecked" if not groups else "unsupported"
            elif (suffix == ".blend" and entry["key"] == "material"
                  and not entry["name"].startswith("slots/")):
                # rework_snapshot.py captures assignments and UVs, not texture bytes.
                state = "unsupported"
            elif group_data["issues"] or group_data["status"] == "unknown":
                state = "unknown"
            elif suffix not in formats and (entry["key"] == "skeleton" or (suffix == ".blend" and vrm_binding)):
                # VRM nodes/bind matrices and expression bindings have no direct
                # scene counterpart. Mesh/shape keys remain comparable by name.
                state = "format_specific"
            elif any(entry["name"] in t["meshes"] for t in group_data.get("binding_only", [])):
                state = "binding_only"
            else:
                state = "unreported"
            states.append(dict(state=state, index=positions.get(index)))
        recorded = {s["state"] for s in states if s["index"] is not None}
        discrepancy = len(recorded) > 1 or any(s["state"] in ("unreported", "binding_only") for s in states)
        items.append(dict(entry, sources=states, discrepancy=discrepancy))
    return dict(items=items, counts=dict(Counter(item["scope"] for item in items)),
                discrepancies=sum(item["discrepancy"] for item in items))
