# SPDX-License-Identifier: Apache-2.0
"""Local triangle budgets for saved Stage 3 groups. Work only on rework copies."""
import json
import re
import subprocess
import tempfile
from pathlib import Path

from server.blender_runner import BLENDER_SCRIPTS
from server.project_store import _sha256_file
from server.services import InvalidInput, UV_POLYGON_WARNING, hair_rebuild, history

UV_TARGET = int(UV_POLYGON_WARNING * .95)
DETAIL = re.compile(r"(?<![a-z])(?:face|eye|lash|brow|mouth|lip|tooth|hand|finger|bang|fringe)|脸|眼|眉|口|唇|指|手|刘海", re.I)


def path_for(role):
    return f"parts/parts_{role}_segmented.glb"


def plan(root, project):
    groups = project.get("groups") or {}
    saved = history._path(root, "parts/groups.json")
    try:
        matches = saved.is_file() and json.loads(saved.read_bytes()) == groups
    except ValueError:
        matches = False
    if not matches:
        raise InvalidInput("请先核对并保存分组。")
    sources, counts = {}, {}
    for role in ("head", "body"):
        path = history._path(root, path_for(role))
        asset = project["assets"].get(path.stem)
        if not path.is_file() and not asset:
            continue
        digest = _sha256_file(path) if path.is_file() else None
        if not digest or (asset and (asset["path"] != path_for(role) or asset["sha256"] != digest)):
            raise InvalidInput("分件与登记不一致，请先重新核对 · " + path.name)
        sources[role] = digest
        counts.update({k: v[0] for k, v in hair_rebuild.inventory(path, role).items()})
    rows, used = [], set()
    rigged = {p for name, entry in groups.get("rig_groups", {}).items()
              if name in ("left_hand", "right_hand", "torso") for p in entry["parts"]}
    for group, entry in groups.get("texture_groups", {}).items():
        members = entry.get("parts", [])
        if not members or group == "unassigned":
            continue
        keys = set(members)
        if len(keys) != len(members) or used.intersection(keys) or not keys.issubset(counts):
            raise InvalidInput("纹理分组重复或含有不存在的零件，请先检查并保存分组 · " + group)
        used.update(keys)
        roles = {key.split("__", 1)[0] for key in members}
        count = sum(counts[k] for k in members)
        suggested = [k for k in members if k in rigged or DETAIL.search(k)]
        locked = set(suggested)
        minimum = sum(counts[k] if k in locked else min(counts[k], 12) for k in members)
        rows.append(dict(group=group, role=next(iter(roles)) if len(roles) == 1 else None,
                         triangles=count, recommended=max(minimum, min(UV_TARGET, round(count * .7))),
                         parts={k: counts[k] for k in members}, protected=suggested))
    if not rows:
        raise InvalidInput("请先保存至少一个纹理分组。")
    return dict(token=history._hash([project["revision"], groups, sources]), sources=sources,
                groups=rows, total=sum(counts.values()), uv_limit=UV_POLYGON_WARNING, uv_target=UV_TARGET)


def allocate(counts, target):
    # Sublinear weighting gives small details a larger retained fraction.
    floor = {k: min(12, n) for k, n in counts.items()}
    if target < sum(floor.values()) or not counts:
        raise InvalidInput("目标不足以容纳保护件和每件的基础面数，请提高目标或调整保护。")
    weights = {k: n ** .9 for k, n in counts.items()}
    lo, hi = 0, max(n / weights[k] for k, n in counts.items())
    for _ in range(48):
        scale = (lo + hi) / 2
        ideal = {k: min(n, max(floor[k], scale * weights[k])) for k, n in counts.items()}
        if sum(ideal.values()) > target:
            hi = scale
        else:
            lo = scale
    out = {k: min(n, max(floor[k], int(lo * weights[k]))) for k, n in counts.items()}
    free = (k for k in out if out[k] < counts[k])
    for k in sorted(free, key=lambda k: out[k] - lo * weights[k])[:target - sum(out.values())]:
        out[k] += 1
    return out


def prepare(root, project, options):
    current = plan(root, project)
    if not isinstance(options, dict) or current["token"] != options.get("token"):
        raise InvalidInput("分组或模型已变化，请重新打开智能减面。")
    row = next((r for r in current["groups"] if r["group"] == options.get("group")), None)
    if not row or not row["role"]:
        raise InvalidInput("请选择单独来自头部或身体的一个纹理组。")
    mode, value = options.get("mode"), options.get("value")
    n = row["triangles"]
    if mode == "uv" and n > UV_POLYGON_WARNING:
        target = UV_TARGET
    elif mode == "target" and type(value) is int:
        target = value
    elif mode == "ratio" and type(value) is int and 1 <= value <= 99:
        target = (n * value + 50) // 100
    else:
        raise InvalidInput("请检查目标模式。保留比例可填 1–99 的整数，已达标的组无需按 UV 上限减面。")
    if not 0 < target < n:
        raise InvalidInput("目标面数需要比当前三角面数小且大于零。")
    keep = options.get("protected", row["protected"])
    if not isinstance(keep, list) or not all(isinstance(k, str) and k in row["parts"] for k in keep):
        raise InvalidInput("保护件必须属于目标纹理组。")
    protected = set(keep)
    editable = {k: v for k, v in row["parts"].items() if k not in protected}
    available = target - sum(row["parts"][k] for k in protected)
    budgets = allocate(editable, available)
    return dict(group=row["group"], role=row["role"], before=n, total=current["total"], target=target,
                mode=mode, protected=sorted(protected), source=current["sources"][row["role"]],
                budgets=budgets, tolerance=min(.004, .0008 * sum(editable.values()) / available))


def build(directory, options, runner):
    if runner is None:
        raise InvalidInput("请先配置 Blender。")
    role = options["role"]
    source = directory / "files" / path_for(role)
    history._check(source, options["source"])
    original = hair_rebuild.inventory(source, role)
    with tempfile.TemporaryDirectory(dir=directory / "scratch") as tmp:
        folder = Path(tmp)
        source.rename(folder / "source.glb")
        (folder / "request.json").write_text(json.dumps(options), encoding="utf-8")
        try:
            proc = runner.run(BLENDER_SCRIPTS / "reduce_parts.py", [str(folder)], factory_startup=True, timeout=600)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise InvalidInput("无法运行 Blender 或减面超时，原件已保留。") from exc
        if proc.returncode or not (folder / "preview.glb").is_file():
            raise InvalidInput("Blender 减面失败，请检查静态 GLB 网格与属性。原件已保留。")
        (folder / "preview.glb").rename(source)
        details = json.loads((folder / "report.json").read_bytes())
    result = hair_rebuild.inventory(source, role)
    if (result.keys() != original.keys() or details.keys() != options["budgets"].keys()
            or any(result[k][2] != v[2] or result[k][0] > v[0] or
                   (k not in details and result[k] != v) for k, v in original.items())):
        raise InvalidInput("零件、变换或保护范围校验失败，原件已保留。")
    for key, item in details.items():
        item.update(before=original[key][0], after=result[key][0])
    removed = sum(d["before"] - d["after"] for d in details.values())
    if not removed:
        raise InvalidInput("所选零件在当前保护条件下没有可安全减少的面，已保留原件。")
    return dict(options, after=options["before"] - removed, sha256=_sha256_file(source), details=details,
                uv_limit=UV_POLYGON_WARNING)
