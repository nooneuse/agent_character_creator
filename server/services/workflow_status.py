# SPDX-License-Identifier: Apache-2.0
"""Read production evidence without running builds or changing their baselines."""
from urllib.parse import urlencode

from server.project_store import _sha256_file
from server.services import approvals, history, impact, materials_and_assembly, permissions, references, review_policy, rework

SKILLS = dict(refs="character-multiview-refs", candidates="tripo-multiview-candidates",
              groups="mesh-segmentation-and-grouping", proportion="uv-texture-and-mtoon-assembly",
              rig="vrm-rigging-and-springbone", expressions="vrm-facial-expressions", vrm="vrm-release-export")
ROLES = ("head", "body")


def link(pid, stage, workspace=None):
    query = dict(project=pid, tab=stage)
    if workspace:
        query["reviewWorkspace"] = workspace
    return "/?" + urlencode(query)


def _channels(root):
    rows = []
    for grant in approvals.read(root):
        if grant.get("closed") and not approvals.pending(grant):
            continue
        row = dict(stage=grant["stage"], pending=approvals.pending(grant), closed=bool(grant.get("closed")))
        if "provider" in grant:
            row.update({k: grant[k] for k in ("provider", "preference", "operations", "targets", "excluded", "cap")
                        if k in grant}, **permissions.usage(grant))
        else:
            row.update(balances=approvals.public(grant)["balances"])
        rows.append(row)
    return rows


def _workspaces(root, pid):
    base = root / ".rework"
    if not base.is_symlink():
        for path in base.glob("*"):
            if rework.ID.fullmatch(path.name):
                item = rework._read(base, path.name, pid)
                if item["status"] == "open":
                    yield dict(workspace=path.name, stage=item["stage"], goal=item["goal"],
                               url=link(pid, item["stage"], path.name))


def progress(root, project):
    pid, assets = project["id"], project["assets"]
    rows, _, latest_texture = materials_and_assembly.inspect_texture_groups(root, assets, project.get("groups"))
    texture = materials_and_assembly.texture_preview_status(root, assets, rows, latest_texture)
    texture["missing"] = [k for k, r in rows.items() if r["group_glb"]["exists"] and not r["texture_glb"]["exists"]]
    _, observed = impact._observe(root, project, texture_rows=rows)
    _, known = impact._ledger(root, observed)
    checks = impact._status(project, observed, known)
    warnings = [{k: r[k] for k in ("stage", "step", "reasons")} for r in checks if r["state"] == "review"]
    if texture["preview_stale"] and (root / impact.CHAR).is_file():
        warnings.append(dict(stage="proportion", step="assembly", reasons=["贴图与当前组装预览待核对"]))
    views, models, selected, segmented = {}, {}, {}, []
    for role in ROLES:
        views[role] = [v for v in ("front", "left", "back", "right")
                       if references.find_image_rel(root, assets, f"{role}_{v}")]
        prefix = f"candidate_{role}_"
        models[role] = sorted(s for s, a in assets.items() if s.startswith(prefix)
                              and history._path(root, a["path"]).is_file())
        slot = project["selected"].get(role)
        if slot in models[role]:
            selected[role] = slot
            asset = assets[slot]
            if asset.get("sha256") != _sha256_file(root / asset["path"]):
                warnings.insert(0, dict(stage="candidates", step=role, reasons=["定稿文件和登记版本不符"]))
        elif slot:
            warnings.insert(0, dict(stage="candidates", step=role, reasons=["选中的候选已缺失"]))
        if f"parts/parts_{role}_segmented.glb" in observed["groups"]["inputs"]:
            segmented.append(role)

    outputs = {path for row in observed.values() for path in row["outputs"]}
    released = all("exports/" + name in outputs for name in ("avatar.vrm", "avatar.blend", "bundle.zip"))
    ready = dict(refs=all(len(v) == 4 for v in views.values()), candidates=len(selected) == 2,
                 groups=impact.CLASSIFIED in outputs and any(p.startswith("parts/group_") for p in outputs),
                 proportion=impact.CHAR in outputs,
                 rig=impact.READY in outputs and "exports/avatar_preview.vrm" in outputs,
                 expressions=impact.GRID in outputs and impact.READY in outputs, vrm=released)
    # An imported or older project may have no upstream sources. Never ask for a
    # rebuild just to fill an earlier gap. Show missing evidence separately.
    index = max((i for i, ok in enumerate(ready.values()) if ok), default=-1)
    if segmented:
        index = max(index, 1)
    if observed["assembly"]["outputs"]:
        index = max(index, 2)
    if observed["input"]["outputs"] or observed["rig"]["outputs"]:
        index = max(index, 3)
    if observed["vrm"]["outputs"]:
        index = max(index, 5)
    stage = list(ready)[min(index + 1, 6)]
    actions = dict(refs="准备缺少的正交参考图", candidates="生成缺少的候选并比较",
                   groups="拆件并完成贴图与物理分组", proportion="检查贴图、组装与比例",
                   rig="制作并验收绑骨与物理", expressions="制作并验收表情和口型",
                   vrm="核对发布信息与验收结果，确认后导出")
    kind, action = "produce", actions[stage]
    if released:
        kind, action = "inspect", "核对现有发布包与当前母版，提供下载"
    elif stage == "vrm":
        kind = "decision"
    elif index < 1:
        missing = [r for r in ROLES if r not in selected and not models[r]]
        if not missing:
            stage, kind, action = "candidates", "decision", "比较候选并确认未选定的部位"
        elif all(len(views[r]) == 4 for r in missing):
            stage, action = "candidates", actions["candidates"]
    if warnings:
        stage, kind, action = warnings[0]["stage"], "inspect", "先核对版本变化及影响范围"
    jobs = [{k: job.get(k) for k in ("job_id", "stage", "provider", "status", "input_revision")}
            for job in project["jobs"].values() if job.get("status") not in ("failed", "canceled", "cancelled", "success")]
    channels = _channels(root)
    suggestion = dict(stage=stage, kind=kind, action=action, url=link(pid, stage))
    if kind == "produce":
        operation = stage
        if stage == "groups" and len(segmented) < 2:
            operation = "segment"
        elif stage == "proportion" and impact.BASE not in outputs:
            operation = "texture"
        suggestion["operation"] = operation
    if jobs or any(row["pending"] for row in channels):
        suggestion = dict(kind="reconcile", action="先同步未决任务，避免重复提交。其他独立工作可继续。",
                          after_sync=suggestion)
    return dict(project=pid, name=project["name"], selected=selected, views=views, candidates=models,
                concept=references.find_image_rel(root, assets, "concept_three_view"), texture=texture,
                segmented=segmented, stages=[dict(stage=s, evidence=ok, url=link(pid, s)) for s, ok in ready.items()],
                warnings=warnings, jobs=jobs, channels=channels, workspaces=list(_workspaces(root, pid)),
                review=review_policy.preferences(root),
                suggestion=suggestion)
