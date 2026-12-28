# SPDX-License-Identifier: Apache-2.0
"""Stage 6 selection and accounting. The Stage 7 worker owns all mesh changes."""
import json

from server.project_store import _sha256_file
from server.services import InvalidInput, avatar_reduction as avatar, history, morph_reduction
from server.services.vrm_diff import FACE, LOOK, Model

CHECK = "work/vrm_preview_check.json"


def inventory(root, project):
    identity = avatar.source(root, project)
    model = Model(history._path(root, avatar.VRM).read_bytes())
    parts = avatar.inventory(model)
    meta = project["assets"]["export_avatar_preview"].get("source_meta") or {}
    previous = meta.get("expression_reduction", {})
    surfaces = meta.get("expression_surfaces")
    protected = set(previous.get("parts", [])) if previous.get("files") == identity["files"] else set()
    rows = {}
    for i in sorted(model.active):
        name = model.nodes[i]["name"]
        if name not in parts or not parts[name]["morph"]:
            continue
        item = parts[name]
        count = item["triangles"]
        mapping = morph_reduction.bindings(model, i) if item["eligible"] and count >= 14 else {}
        roles = sorted(mapping.get("presets", {}))
        # Interior edge collapse removes pairs. Don't recommend small ornaments
        # or pieces driven solely by gaze. Explicit re-evaluation is allowed.
        dense = count >= 1500 if surfaces is None else name in surfaces and count >= 500
        rows[name] = dict(before=count, minimum=12 + count % 2, roles=roles,
                          keys=mapping.get("names", []), optimized=name in protected,
                          suggested=name not in protected and dense and
                          bool(set(roles).intersection(("blink", "aa", "ih", "ee", "ou", "oh"))),
                          reason="" if mapping else ("小件" if count < 14 else "无法完整对应材质区与预设"))
    total = sum(p["triangles"] for p in parts.values())
    token = history._hash([identity, rows])
    info = dict(total=total, token=token, parts=rows, missing=sorted(set(FACE) - model.effective))
    return info, dict(source=identity, token=token, parts=parts, total=total)


def prepare(root, project, options):
    if not isinstance(options, dict):
        raise InvalidInput("请先读取面部试减清单。")
    info, snapshot = inventory(root, project)
    rows = info["parts"]
    if set(options) == {"automatic"} and options["automatic"] is True:
        if info["missing"]:
            raise InvalidInput("基础表情绑定不完整，已保留生成结果，请先检查预设。")
        selection = [k for k, v in rows.items() if v["suggested"]]
        # Offer a conservative first trial, never a silent edit of the generated pair.
        before = sum(rows[k]["before"] for k in selection)
        target = before - 2 * (before // 10)
    else:
        if set(options) != {"token", "parts", "target"} or options["token"] != info["token"]:
            raise InvalidInput("面部来源或预算字段有变化，请重新读取。")
        selection, target = options["parts"], options["target"]
    if (not isinstance(selection, list) or not selection or
            any(not isinstance(k, str) or k not in rows or rows[k]["reason"] for k in selection)
            or len(set(selection)) != len(selection)):
        raise InvalidInput("请选择可对应的形态键网格。没有适合自动试减的件时可手动选择。")
    selection = sorted(selection)
    before = sum(rows[k]["before"] for k in selection)
    minimum = sum(rows[k]["minimum"] for k in selection)
    if type(target) is not int or not minimum <= target < before or (before-target) % 2:
        raise InvalidInput(f"选中件目标须在 {minimum} 至 {before-2} 面之间，按两面递减。")
    brief = dict(mode="exact", target=info["total"]-before+target, editable=selection, morphs=selection)
    plan = avatar.resolve(snapshot, dict(brief=brief))
    roles = sorted({role for k in selection for role in rows[k]["roles"]})
    expected = dict(mesh=selection, skin=selection, material=["slots/" + k for k in selection],
                    expression=[k + "/" + key for k in selection for key in rows[k]["keys"]]
                    + ["preset/" + role for role in roles])
    if set(roles).intersection(LOOK):
        expected["gaze"] = sorted(set(roles).intersection(LOOK))
    return dict(plan=plan, before=before, target=target, roles=roles, expected=expected,
                missing=info["missing"], prior=[k for k, v in rows.items() if v["optimized"]])


def build(directory, request, runner):
    plan = request["plan"]
    result = avatar.build(directory, plan, runner)
    check = directory / "files" / CHECK
    if check.is_file():
        data = json.loads(check.read_bytes())
        if data.get("file_size_bytes") != (directory / "files" / avatar.VRM).stat().st_size:
            raise InvalidInput("试减检查报告与预览不匹配。")
        data["vrm_path"] = avatar.VRM
        check.write_bytes(history._encode(data))
        result["files"][CHECK] = _sha256_file(check)
    selected = plan["brief"]["editable"]
    rows = {k: result["parts"][k] for k in selected}
    changed = [k for k, r in rows.items() if r["before"] != r["actual"]]
    actual = sum(r["actual"] for r in rows.values())
    if (not changed or plan["before"]-result["actual"] != request["before"]-actual
            or any(not rows[k].get("poses") for k in changed)):
        raise InvalidInput("面部变化与整身回读不符，已停止试减。")
    return dict(before=request["before"], target=request["target"], actual=actual,
                total_before=plan["before"], total_after=result["actual"], parts=rows,
                changed=changed, protected=sorted(set(changed) | set(request["prior"])),
                roles=request["roles"], missing=request["missing"], files=result["files"],
                met=result["met"] and actual == request["target"])
