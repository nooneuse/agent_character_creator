# SPDX-License-Identifier: Apache-2.0
"""Shared durable ledger, provider adapters and compatibility with fixed Studio grants."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
from uuid import uuid4

from server.project_access import project_access
from server.project_store import _now_iso, _sha256_file
from server.services import InvalidInput, ProjectResult, SAFE_SLOT_RE, checked_project
from server.services import candidates, jobs, materials_and_assembly, parts, references
from server.services.candidate_checks import segment_input
from server.settings_store import PROVIDER_SPECS

STAGES = {"refs": ("image",), "candidates": ("candidate",), "groups": ("segment",),
          "proportion": ("uv", "texture"), "rig": ("rig",)}
# Provider job names differ from Studio's stage keys.
JOB_OPERATIONS = {
    "image_image_to_multiview": "image", "image_text_to_image": "image", "image_image_to_image": "image",
    "candidates": "candidate", "generation": "candidate", "segment": "segment",
    "uv": "uv", "retopology": "uv", "texture": "texture", "format": "texture",
    "rig_check": "rig", "rig": "rig",
}
TRIPO = ("tripo_cn", "tripo_global")
WEB = ("tripo_web_cn", "tripo_web_global")
OPERATIONS = {
    "image": ("生成参考图", "/generation/text-to-image 或 /generation/image-to-image", "seedream_v5"),
    "candidate": ("生成候选", "/generation/multiview-to-model", candidates.APPROVAL_PRESET["model"]),
    "segment": ("拆件", "/mesh/segment", "v2.0-20260430"),
    "uv": ("展开 UV", "/mesh/uv", "Smart UV · bake"),
    "texture": ("生成贴图", "/models/texture", "v3.5-20260815 · detailed / PBR / original_image"),
    "rig": ("绑骨", "/animations/rig", "v3.0-20260909 · biped / VRM / FBX"),
}
# Never take a provider URL, filesystem path or arbitrary submission parameters from the agent.
EXTRA_IMAGES = {
    "openai": ("/images/generations 或 /images/edits", references.DEFAULT_OPENAI_IMAGE_MODEL),
    "gemini": ("/v1beta/models/gemini-2.5-flash-image:generateContent", "gemini-2.5-flash-image"),
}
FILE = ".stage-approvals.json"


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def require(condition, message):
    if not condition:
        raise InvalidInput(message)


def read(root):
    path = root / FILE
    require(not path.is_symlink(), "授权记录路径异常。")
    if not path.exists():
        return []
    try:
        doc = json.loads(path.read_bytes())
        require(isinstance(doc["grants"], list), "授权记录格式错误，请先核对。")
        if doc["project"] == str(root.resolve()):
            return doc["grants"]
    except (OSError, ValueError, KeyError, TypeError):
        raise InvalidInput("无法读取授权记录，请先核对。")
    # A copied project never inherits authority to spend the original's allowance.
    return []


def save(root, grants):
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
        tmp.write(json.dumps(dict(project=str(root.resolve()), grants=grants), ensure_ascii=False).encode())
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, root / FILE)


def close_stage(root, stage, reason):
    """Called with exclusive project access on explicit acceptance or restore."""
    grants = read(root)
    changed = False
    for g in grants:
        if not g.get("closed") and (stage is None or g["stage"] == stage):
            g.update(closed=_now_iso(), reason=reason)
            changed = True
    if changed:
        save(root, grants)


def pending(g):
    return any(e["status"] == "pending" for e in g["events"])


def blocks(g):
    return not g.get("closed") or pending(g)


def inputs(root, project, stage, labels=None):
    assets = project["assets"]

    def file(rel):
        if not rel:
            return None
        path = root / rel
        require(path.is_file() and path.resolve() == path and root in path.parents, "授权输入必须是项目内的文件。")
        return dict(path=rel, sha256=_sha256_file(path))

    def image(slot):
        return file(references.find_image_rel(root, assets, slot))

    if stage == "refs":
        concept = image("concept_three_view")
        return {slot: ({"concept": concept} if concept and slot != "concept_three_view" else {})
                for slot in references.REF_SLOTS_ORDER if not image(slot)}
    if stage == "candidates":
        result = {}
        for role in ("head", "body"):
            views = {side: image(role + "_" + side) for side in ("front", "left", "back", "right")}
            if views["front"]:
                result[role] = {k: v for k, v in views.items() if v}
        return result
    if stage == "groups":
        result = {}
        for role, slot in project.get("selected", {}).items():
            if role in ("head", "body") and slot:
                _, source = segment_input(root, project, role, "tripo_cn", {})
                if source["registered_sha256"] == source["local_sha256"]:
                    result[role] = {"model": file(source["local_path"])}
        return result
    if stage == "rig":
        rel = "work/rig_input_hairless.glb"
        return {"rig": {"model": file(rel)}} if (root / rel).is_file() else {}
    rows = materials_and_assembly.inspect_texture_groups(root, assets, project.get("groups") or {})[0]
    if labels is not None:
        labels.update({key: f"{row['parent']} / {row['name']}" for key, row in rows.items() if row.get("name")})
    return {key: dict(model=file(row["group_glb"]["path"]), uv=file(row["uv_glb"]["path"]),
                      front=file(row["ref_front_path"]), back=file(row["ref_back_path"]) if row.get("parent", key) != "head" else None)
            for key, row in rows.items() if row["group_glb"]["exists"] and SAFE_SLOT_RE.fullmatch(key)}


def catalog(stage, settings):
    providers = settings.inspect_providers()
    channels = TRIPO + (tuple(EXTRA_IMAGES) if stage == "refs" else () if stage == "rig" else WEB)
    routes = {}
    for operation in STAGES[stage]:
        for provider in channels:
            web = provider in WEB
            label, path, params = OPERATIONS[operation]
            base = PROVIDER_SPECS[provider]["default_base_url"].rstrip("/")
            if provider in EXTRA_IMAGES:
                path, params = EXTRA_IMAGES[provider]
            available = web or (providers[provider]["configured"] and
                                settings.resolve_provider_base_url(provider).rstrip("/") == base)
            routes[operation + "." + provider] = dict(
                operation=operation, label=label, provider=provider, web=web, available=available,
                endpoint=base if web else base + path,
                params=("标准档" if operation == "segment" else "4K · 原图" if operation == "texture"
                        else "P2" if operation == "candidate" else "Smart UV") if web else params,
                unit="积分" if web else "元" if provider == "tripo_cn" else "美元")
    return routes


def count(value, maximum=100):
    require(type(value) is int and 0 < value <= maximum, f"请填写 1 到 {maximum} 的整数。")
    return value


def occupied(event):
    """Keep the original reservation intact for audit, including partially settled batches."""
    return event["tasks"] - event.get("no_order_tasks", 0) if event["status"] != "no_order" else 0


def public(g):
    result = {k: v for k, v in g.items() if k != "accounts"}
    balances = {}
    for key, rule in g["rules"].items():
        used = [e for e in g["events"] if e["route"] == key and e["status"] != "no_order"]
        locked = not g["allow_switch"] and any(
            e["route"] != key and g["rules"][e["route"]]["operation"] == rule["operation"]
            for e in g["events"] if e["status"] != "no_order")
        balances[key] = dict(locked=locked, remaining=rule["limit"] - sum(occupied(e) for e in used),
                             spent=sum(e.get("cost", 0) for e in used))
    return dict(result, balances=balances)


def status(grants, stage, revision, plan):
    current, others = [], []
    for g in grants:
        if "provider" in g:
            continue
        if g["stage"] == stage:
            current.append(public(g))
        elif blocks(g):
            # Only a summary is needed to review or end a different stage's grant.
            routes = []
            if not g.get("closed"):
                for key, balance in public(g)["balances"].items():
                    rule = g["rules"][key]
                    routes.append(dict(provider=rule["provider"], web=rule["web"], label=rule["label"],
                                       remaining=balance["remaining"], locked=balance["locked"]))
            others.append(dict(stage=g["stage"], id=g["id"], pending=pending(g), routes=routes))
    return dict(revision=revision, plan=plan, grants=current, other_stages=others)


class SubmissionSettings:
    """Bind the verified account and official URL through the last upload."""
    def __init__(self, settings, provider, g):
        self.provider = provider
        self.key = settings.resolve_provider_key(provider)
        require(digest([g["id"], self.key]) == g["accounts"][provider], "API 账号已变化，请重新授权。")
        self.load = settings.load
        self.inspect_providers = settings.inspect_providers

    def resolve_provider_key(self, provider):
        require(provider == self.provider, "提交通道不符。")
        return self.key

    def resolve_provider_base_url(self, provider):
        require(provider == self.provider, "提交通道不符。")
        return PROVIDER_SPECS[provider]["default_base_url"]


def grant(root, project, body, accounts, grants, plan):
    require(body.get("confirmed") is True and body.get("allow_upload") is True, "请在 Studio 确认上传范围和付费次数。")
    require(body.get("plan_token") == plan["token"], "输入或授权状态已变化，请重新打开预授权。")
    targets = body.get("targets")
    require(isinstance(targets, list) and targets and all(isinstance(t, str) and t in plan["inputs"] for t in targets),
            "请选择允许上传的输入。")
    rules = body.get("rules")
    require(isinstance(rules, dict) and rules, "请选择至少一项任务。")
    stage = body["stage"]
    g = dict(id=uuid4().hex, stage=stage, revision=project["revision"], created=_now_iso(), events=[],
             labels={t: plan["labels"][t] for t in targets if t in plan.get("labels", {})},
             inputs={t: plan["inputs"][t] for t in targets}, rules={}, accounts={},
             allow_switch=body.get("allow_switch") is True)
    for key, options in rules.items():
        route = plan["routes"].get(key)
        require(route and route["available"] and isinstance(options, dict), "通道不可用，请核对站点和密钥。")
        require(set(options) <= {"limit", "cap"}, "未知的授权条件。")
        rule = dict(route, limit=count(options.get("limit")))
        if "cap" in options:
            rule["cap"] = count(options["cap"], 100000000)
        if not rule["web"]:
            provider = rule["provider"]
            g["accounts"][provider] = digest([g["id"], accounts[provider]])
        g["rules"][key] = rule
    require(len({r["provider"].split("_")[-1] for r in g["rules"].values()}) == 1, "一次授权只限同一站点。")
    grants.append(g)
    save(root, grants)
    return public(g)


def api_request(service, project, operation, provider, target, body, handler, options=None):
    """Construct a single request using existing Stage 1–5 workflows."""
    payload = dict(provider=provider, expected_revision=project["revision"], confirmed=False)
    if operation == "image":
        prompt = body.get("prompt")
        require(options is not None or (isinstance(prompt, str) and 0 < len(prompt.strip()) <= 4000), "请提供参考图提示词。")
        sources = ["concept_three_view"] if body.get("use_concept") is True else []
        payload.update(target_slot=target, source_slots=sources, prompt=prompt,
                       mode="image_to_image" if sources else "text_to_image",
                       aspect_ratio="4:3" if target == "concept_three_view" else "3:4")

        def run(j, pid, data):
            return references.generate_image(j, pid, data, handler.server.openai_image_submit_lock,
                                             **handler.image_client_factories)
    elif operation == "candidate":
        payload.update(role=target, **candidates.APPROVAL_PRESET)
        run = candidates.generate_candidate
    elif operation == "segment":
        payload.update(role=target, input_mode="upload_file", segmentation_granularity="balanced",
                       split_by_connectivity=True)
        if body.get("copy_id"):
            payload["copy_id"] = body["copy_id"]
        run = parts.segment_parts
    elif operation in ("texture", "uv"):
        payload.update(stage=operation, group=target, require_uv=True, reuse_uv=False, texture_quality="detailed")
        run = jobs.run_texture_api
    else:
        run = jobs.run_rig_api
    if options is not None:
        if operation == "candidate" and provider == "tokenhub":
            payload.pop("model")
        if operation == "image" and options.get("source_slots"):
            payload["mode"] = "image_to_image"
        payload.update(options)
    preview = run(service, project["id"], payload)
    require(preview["provider_configured"], "请先配置对应通道的 API 密钥。")
    if operation == "segment":
        payload["expected_input"] = preview["input_check"]
    return preview, lambda: run(service, project["id"], dict(payload, confirmed=True))


def matches_job(job, op, target):
    """Use the same logical target for direct jobs, legacy grants and conversation grants."""
    if JOB_OPERATIONS.get(job["stage"]) != op:
        return False
    params = job["params"]
    slot = params.get("target_slot")
    if op == "rig":
        return target == "rig"
    if op == "image":
        return slot == target
    if op in ("uv", "texture"):
        if not params.get("group") and slot:
            return slot == f"{op}_{target}_01"
        return str(params.get("group") or "head").strip() == target
    if not params.get("role") and slot:
        if op == "candidate":
            return slot.startswith(f"candidate_{target}_")
        return slot == f"parts_{target}_segmented"
    return str(params.get("role") or "head").strip().lower() == target


def reconcile_batch(entry, body, ids, note):
    """Cumulative order IDs and verified non-orders. Unresolved tasks stay reserved."""
    previous = entry.get("no_order_tasks", 0)
    released = body.get("no_order_tasks", previous)
    require(type(released) is int and previous <= released <= entry["tasks"], "请核对累计未下单次数。")
    require(released == previous or body.get("no_charge") is True, "请确认退回部分未下单且未扣费。")
    require(set(entry.get("task_ids", [])) <= set(ids), "请保留已登记的订单号。")
    require(len(ids) + released <= entry["outputs"] and (ids or released), "请核对任务编号和未下单次数。")
    # For partial receipts count paid orders only. An order can produce multiple outputs.
    require(not released or len(ids) + released <= entry["tasks"], "部分退回时每笔订单只填一个编号。")
    remaining = max(0, entry["tasks"] - released - len(ids))
    status = "pending" if remaining else ("submitted" if ids else "no_order")
    entry.update(task_ids=ids, no_order_tasks=released, pending_tasks=remaining, status=status)
    entry.setdefault("receipts", []).append(dict(task_ids=ids, no_order_tasks=released,
                                                  recorded=_now_iso(), evidence=note))


def receipt(grants, g, body, project):
    entry = next((e for e in g["events"] if e["request_id"] == body.get("request_id")), None)
    require(entry and entry["status"] == "pending", "没有对应的待核实记录。")
    note = body.get("evidence")
    require(isinstance(note, str) and 0 < len(note.strip()) <= 300, "请填写核对依据。")
    op, provider = entry["route"].split(".", 1)
    web = provider in WEB
    batch = web and op == "candidate" and entry["tasks"] > 1
    matches = [] if web else [
        j for j in project["jobs"].values()
        if j["input_revision"] == entry["revision"] and j["provider"] == provider
        and matches_job(j, op, entry["target"])
    ]
    require(len(matches) <= 1, "同一输入有多个任务，请先核对订单。")
    job = matches[0] if matches else None
    require("no_order_tasks" not in body or (batch and not body.get("no_order")), "仅网页多笔候选支持分批核账。")
    if body.get("no_order") is True:
        require(not entry.get("task_ids") and not body.get("task_ids"), "已有订单，不能整批退回。")
        require(not job or (provider == "openai" and job["status"] in ("failed", "unknown")),
                "已有任务记录，请先同步，不能退回次数。")
        require(body.get("no_charge") is True, "仅确认未下单且未扣费才可退回次数。")
        if batch:
            reconcile_batch(entry, dict(body, no_order_tasks=entry["tasks"]), [], note)
        else:
            entry.update(status="no_order")
    else:
        ids = body.get("task_ids")
        require(isinstance(ids, list) and (batch or len(ids) >= entry["tasks"]) and len(ids) <= entry["outputs"]
                and all(isinstance(x, str) and 0 < len(x.strip()) <= 160 for x in ids), "请登记实际任务编号。")
        ids = [x.strip() for x in ids]
        require(len(set(ids)) == len(ids), "任务编号重复。")
        claimed = {task_id for grant in grants for other in grant["events"]
                   if other is not entry and other["route"].split(".", 1)[1] == provider
                   for task_id in other.get("task_ids", [])}
        require(claimed.isdisjoint(ids), "任务编号已登记在其他记录中。")
        if job:
            expected = job["provider_task_id"] or job["params"].get("client_request_id")
            require(ids == [expected], "请核对已登记的任务编号。")
        elif not web:
            require(not any(j["provider"] == provider and (j["provider_task_id"] in ids
                            or j["params"].get("client_request_id") in ids)
                            for j in project["jobs"].values()), "该订单属于其他项目任务。")
        if batch:
            reconcile_batch(entry, body, ids, note)
        else:
            entry.update(status="submitted", task_ids=ids)
    if job:
        entry["job_id"] = job["job_id"]
    entry.update(recorded=_now_iso(), evidence=note)


def spend(root, project, body, handler, grants, g):
    key, target = body.get("route"), body.get("target")
    require(isinstance(key, str) and key in g["rules"] and isinstance(target, str) and target in g["inputs"],
            "任务或输入不在授权范围内。")
    rule = g["rules"][key]
    op, provider, web = rule["operation"], rule["provider"], rule["web"]
    allowed = {"action", "stage", "expected_revision", "grant_id", "route", "target", "request_id",
               "tasks", "outputs", "confirmed", "preview_token", "repeat_reason"}
    if op == "segment":
        allowed.add("copy_id")
    if op == "image":
        allowed.update(("prompt", "use_concept"))
    if "cap" in rule:
        allowed.update(("cost", "cost_source", "upper_bound"))
    require(set(body) <= allowed, "本次参数超出预授权模板。")
    balance = public(g)["balances"][key]
    require(not balance["locked"], "当前授权不允许切换通道。")
    from server.services.permissions import check_prior
    check_prior(grants, body, op, target, body.get("request_id"), project)
    settings = handler.settings_store
    live = catalog(g["stage"], settings)[key]
    require(live["available"] and all(rule[k] == v for k, v in live.items()), "通道或参数已变化，请重新授权。")
    if not web:
        service = copy.copy(handler.provider_jobs)
        service.settings = SubmissionSettings(settings, provider, g)
    current = inputs(root, project, g["stage"]).get(target)
    saved = g["inputs"][target]
    require(current is not None, "授权输入已缺失，请重新检查。")
    if op == "image" and body.get("use_concept") is not True:
        current = {}
    if op == "uv":
        current = {"model": current["model"]}
    if op == "texture":
        require(current["uv"] and current["front"], "贴图需要该组本地 UV 和正面参考图。")
    for name, value in current.items():
        # Stage 4 may create UVs and reference images after approval. Pin on first use.
        if saved.get(name) is not None or op != "texture":
            require(value == saved.get(name), "授权输入已改变，请重新核对版本。")
    if op == "image" and body.get("use_concept") is True:
        require(saved.get("concept"), "原画未包含在授权输入中。")

    tasks = count(body.get("tasks", 1), 4 if web and op == "candidate" else 1)
    outputs = count(body.get("outputs", tasks), 4 if web and op == "candidate" else 1)
    require(tasks <= outputs, "每个付费任务至少对应一个产物。")
    require(tasks <= balance["remaining"], "本项剩余次数不足。")
    request_id = body.get("request_id")
    require(isinstance(request_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", request_id), "请提供唯一 request_id。")
    event = dict(route=key, target=target, tasks=tasks, outputs=outputs, request_id=request_id,
                 revision=project["revision"], inputs=current, status="pending")
    if body.get("repeat_reason"):
        reason = body["repeat_reason"]
        require(isinstance(reason, str) and 0 < len(reason.strip()) <= 300, "请核对重做原因。")
        event["repeat_reason"] = reason
    if "cap" in rule:
        cost = count(body.get("cost"), 100000000)
        source = body.get("cost_source")
        require(isinstance(source, str) and 0 < len(source.strip()) <= 200 and body.get("upper_bound") is True,
                "设有费用上限，需有可核实的本批费用上界和来源。")
        require(cost + balance["spent"] <= rule["cap"], "本次会超过费用上限。")
        event.update(cost=cost, cost_source=source)

    if web:
        preview = dict(provider=provider, files=current, tasks=tasks, outputs=outputs,
                       endpoint=rule["endpoint"], params=rule["params"])
        if op == "segment" and body.get("copy_id"):
            _, preview["copy"] = segment_input(root, project, target, provider, {"copy_id": body["copy_id"]})
    else:
        preview, submit = api_request(service, project, op, provider, target, body, handler)
    if body.get("copy_id") and op == "segment":
        event["copy_id"] = body["copy_id"]
        source = preview["copy"] if web else preview["input_check"]
        event["upload"] = dict(path=source["input"], sha256=source["input_sha256"])
    token = digest([g["id"], len(g["events"]), event, preview])
    if body["action"] == "preview":
        return dict(preview=preview, preview_token=token, remaining=balance["remaining"])
    require(body.get("confirmed") is True and body.get("preview_token") == token, "请用相同参数重新预检。")
    if op == "texture":
        saved.update(current)
    event["created"] = _now_iso()
    g["events"].append(event)
    save(root, grants)  # durable before any upload. A lost response remains pending.
    if not web:
        result = submit()
        fields = result.fields if isinstance(result, ProjectResult) else result
        job = fields["job"]
        event.update(status="submitted", job_id=job["job_id"], task_ids=[job["provider_task_id"] or job["params"]["client_request_id"]])
        save(root, grants)
    return dict(event=event, grant=public(g))


def execute(handler, pid, body):
    from server.services import permissions
    store = handler.store
    action, stage = body.get("action"), body.get("stage")
    require(type(body.get("expected_revision")) is int, "请提供当前 expected_revision。")
    require(isinstance(action, str), "请指定操作。")
    if action == "list":
        stage = "project"
    require(isinstance(stage, str) and (stage in STAGES or (stage == "project" and action in permissions.ACTIONS)),
            "请选择阶段或角色范围。")
    try:
        with project_access(store, pid, exclusive=action not in ("list", "status", "check")):
            project = checked_project(store, pid, body)
            root = store.project_dir(pid)
            require(project["id"] == pid and root.resolve() == root, "授权仅适用于本地项目。")
            grants = read(root)
            revision = project["revision"]
            if action in permissions.ACTIONS:
                result = permissions.execute(handler, root, project, grants, body)
                return dict(result, revision=store.get_project(pid)["revision"])
            if action in ("status", "grant"):
                # Missing or modified inputs must never prevent inspection or revocation.
                current = [g for g in grants if "provider" not in g and g["stage"] == stage]
                if any(blocks(g) for g in current):
                    require(action == "status", "本阶段有预授权或待核实的任务，请先核对。")
                    return status(grants, stage, revision, None)
                settings = handler.settings_store
                routes = catalog(stage, settings)
                providers = {r["provider"] for r in routes.values() if not r["web"] and r["available"]}
                accounts = {p: settings.resolve_provider_key(p) for p in providers}
                labels = {}
                plan = dict(inputs=inputs(root, project, stage, labels), routes=routes, labels=labels,
                            preferred=project.get("default_provider", "tripo_cn"))
                if stage == "rig" and not plan["inputs"]:
                    plan["can_prepare_rig"] = (root / "work/character.blend").is_file()
                plan["token"] = digest([pid, revision, stage, plan, len(current), accounts])
                if action == "status":
                    return status(grants, stage, revision, plan)
                return dict(revision=revision, grant=grant(root, project, body, accounts, grants, plan))
            g = next((g for g in grants if "provider" not in g and g["id"] == body.get("grant_id") and g["stage"] == stage), None)
            require(g, "授权与当前项目或阶段不匹配。")
            if action == "record":
                receipt(grants, g, body, project)
                save(root, grants)
                return dict(grant=public(g), revision=revision)
            require(not g.get("closed"), "授权已结束。")
            if action == "revoke":
                g.update(closed=_now_iso(), reason="已撤销")
                save(root, grants)
                return dict(revision=revision)
            require(action in ("preview", "submit"), "未知授权操作。")
            result = spend(root, project, body, handler, grants, g)
            return dict(result, revision=store.get_project(pid)["revision"])
    except BlockingIOError as exc:
        raise InvalidInput("项目正在读写，请稍后重试。") from exc
    except (OSError, KeyError, TypeError) as exc:
        raise InvalidInput("授权操作未完成，请检查记录和输入。") from exc


def agent_note(root, stage):
    grants = read(root)
    from server.services import permissions
    current = [g for g in grants if "provider" in g and permissions.applies(g, stage)
               and (not g.get("closed") or pending(g))]
    lines = []
    for item in current:
        balance = permissions.usage(item)
        state = "已结束" if item.get("closed") else f'余 {balance["remaining"]}/{balance["total"]} 次'
        lines.append(f'- {item["stage"]} · {item["provider"]} · {state} · {item["preference"]}')
    note = ""
    if lines:
        note = ("## 对话授权（快照）\n" + "\n".join(lines) +
                "\n按 docs/stage-approval.md 查 approvals list。按制作偏好和实时范围执行，"
                "不要重复提问。只对缺口异步提问。使用 run，网页先占次再 settle。\n\n")
    return note + legacy_note([g for g in grants if "provider" not in g], stage)


def legacy_note(grants, stage):
    g = next((x for x in grants if x["stage"] == stage and not x.get("closed")), None)
    if not g:
        if any(pending(x) for x in grants if x["stage"] == stage):
            return "上次授权已结束，仍有待核实任务。先按 docs/stage-approval.md 核账，勿重复提交。\n\n"
        return ""
    balances = public(g)["balances"]
    lines = [f"## 用户已确认的阶段预授权 · {stage} · {g['id']} · rev {g['revision']}",
             "仅限目标 " + "、".join(g["inputs"]) + ("。可在所选通道间切换。" if g["allow_switch"] else "。同一操作固定首选通道。")]
    for key, rule in g["rules"].items():
        available = "未允许切换" if balances[key]["locked"] else f"剩余 {balances[key]['remaining']} / {rule['limit']} 次"
        lines.append(f"- {key} · {rule['params']} · {available}")
    if any("cap" in r for r in g["rules"].values()):
        lines.append("已设单项费用上限，先核对各项剩余预算和本批上界。")
    if pending(g):
        lines.append("有待核实任务，先核账，不重复提交同一项。")
    lines.append("此份为旧版固定授权。先读 docs/stage-approval.md，向本项目 POST approvals 查 status，以实时范围和余额为准。"
                 "范围内已获上传与付费授权，无需再问。用 approvals 的 preview 和 submit，网页操作前先占次，完成后 record。"
                 "避免用普通付费接口重复下单。遇到范围外需求只询问新增决定。")
    return "\n".join(lines) + "\n\n"


def check_job(root, job, provider, model, params):
    operation = JOB_OPERATIONS.get(job)
    # TokenHub routes by model on a shared endpoint. Keep the project-wide
    # guard for ambiguous custom overrides and unmapped operations.
    extra = params.get("extra") if isinstance(params, dict) else None
    if provider == "tokenhub" and (
        (operation == "candidate" and model not in ("tripo3d-v3.1-fast", "tripo-3d", "tripo-3d-p2"))
        or (extra and (not isinstance(extra, dict) or "model" in extra))
    ):
        operation = None
    check_direct(root, next((stage for stage, ops in STAGES.items() if operation in ops), None))


def check_direct(root, stage):
    """Keep old confirmation paths available only outside a managed stage."""
    for g in read(root):
        if "provider" in g:
            from server.services import permissions
            if not stage or permissions.covers_stage(g, stage):
                raise InvalidInput("请用对应制作接口或 approvals run 核对授权和计次。")
            continue
        if stage and stage != g["stage"]:
            continue
        if blocks(g):
            if stage is None:
                raise InvalidInput("无法确定该任务所属阶段，项目中有预授权或待核实任务。请使用对应阶段的标准入口。")
            raise InvalidInput("本阶段有旧版预授权或待核实任务。可用原额度，或按对话授权单独执行。")
