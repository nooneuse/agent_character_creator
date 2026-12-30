# SPDX-License-Identifier: Apache-2.0
"""Conversation permissions. One pool per channel, with an optional finite task list.

The trusted local host attests the user's words. Nothing here interprets chat,
task bundles or provider output as consent. Both generations share a locked ledger.
"""
from __future__ import annotations

import copy
import re
from uuid import uuid4

from server.project_store import _now_iso, _sha256_file
from server.services import InvalidInput, ProjectResult, SAFE_SLOT_RE, references
from server.services import approvals as ledger
from server.settings_store import PROVIDER_SPECS

require = ledger.require
CHANGES = {"authorize", "adjust", "plan", "stop"}
ACTIONS = CHANGES | {"list", "check", "run", "settle"}
OPTIONS = {
    "candidate": {"model", "quad", "face_limit", "texture", "pbr", "model_seed", "public_urls"},
    "image": {"mode", "source_slots", "model", "negative_prompt", "aspect_ratio", "prompt"},
    "segment": {"copy_id", "input_mode", "segmentation_granularity", "split_by_connectivity",
                "model", "expected_input"},
    "texture": {"texture_quality", "reuse_uv"}, "uv": set(), "rig": {"model"},
}
STAGE = {op: stage for stage, ops in ledger.STAGES.items() for op in ops}
CHANNELS = {
    **{p: set(STAGE) for p in ledger.TRIPO},
    **{p: {"candidate", "segment", "texture", "uv"} for p in ledger.WEB},
    **{p: {"image"} for p in ledger.EXTRA_IMAGES},
    "tokenhub": {"candidate"},
}


def covers_stage(g, stage):
    """Remember stopped scopes too, so old clients cannot fall back to unmetered submission."""
    return (g["stage"] in ("project", stage)
            and bool(set(g["operations"]).intersection(ledger.STAGES.get(stage, ()))))


def applies(g, stage):
    return covers_stage(g, stage) and stage not in g.get("excluded", [])


def usage(g):
    used = [e for e in g["events"] if e["status"] != "no_order"]
    total = g.get("limit", sum(g.get("work", {}).values()))
    result = dict(total=total, remaining=total - sum(ledger.occupied(e) for e in used),
                  spent=sum(e.get("cost", 0) for e in used))
    if "work" in g:
        left = g["work"].copy()
        for e in used:
            left[e["route"].split(".")[0] + "." + e["target"]] -= ledger.occupied(e)
        result["available_work"] = left
    return result


def public(g):
    return dict({k: v for k, v in g.items() if k != "accounts"}, **usage(g))


def text(value, name, limit=400):
    require(isinstance(value, str) and 0 < len(value.strip()) <= limit, "请提供" + name)
    return value.strip()


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value),
            "请提供稳定且唯一的请求编号。")
    return value


def add_work(g, work):
    require(isinstance(work, dict) and 0 < len(work) <= 200, "请列明任务包已确定的工作量。")
    for key, count in work.items():
        op, _, target = key.partition(".")
        require(op in g["operations"] and applies(g, STAGE[op]) and SAFE_SLOT_RE.fullmatch(target)
                and (not g["targets"] or target in g["targets"]), "任务不在通道或目标范围内。")
        require(key not in g["work"], "计划已包含此项，重做需有追加依据。")
        g["work"][key] = ledger.count(count, 10000)


def channel(settings, provider):
    require(isinstance(provider, str) and provider in CHANNELS, "不支持此通道。")
    if provider in ledger.WEB:
        return None
    base = PROVIDER_SPECS[provider]["default_base_url"]
    require(settings.resolve_provider_base_url(provider).rstrip("/") == base, "请核对官方 API 地址。")
    try:
        key = settings.resolve_provider_key(provider)
    except FileNotFoundError as exc:
        raise InvalidInput("请先配置此通道的密钥。") from exc
    require(key, "请先配置此通道的密钥。")
    return key


def change(root, project, body, settings, grants, *, persist=True):
    action = body["action"]
    scope = body["stage"]
    require(scope in (*ledger.STAGES, "project"), "请指定阶段或 project。")
    require(body.get("confirmed") is True, "请先取得用户明确同意。")
    rid = identifier(body.get("request_id"))
    evidence = text(body.get("evidence"), "用户原话及必要的提问上下文")
    fields = {"stage", "expected_revision", "action", "confirmed", "request_id", "evidence"}
    fields.update({"provider", "limit", "work", "targets", "operations", "cap", "allow_upload", "preference"}
                  if action == "authorize" else {"grant_id"})
    if action == "plan":
        fields.add("work")
    if action == "stop":
        fields.add("only_stage")
    if action == "adjust":
        fields.update({"delta", "cap_delta", "item"})
    require(set(body) <= fields, "授权含未知条件，请核对限制。")
    signature = ledger.digest({k: v for k, v in body.items() if k != "expected_revision"})
    for g in grants:
        for item in g.get("changes", []):
            if item["request_id"] == rid:
                require(item["signature"] == signature, "确认编号已用于其他决定。")
                return public(g)
    if action == "authorize":
        require(body.get("allow_upload") is True, "需明确包含上传许可。")
        provider = body.get("provider")
        key = channel(settings, provider)
        allowed = CHANNELS[provider] & (set(STAGE) if scope == "project" else set(ledger.STAGES[scope]))
        ops = body.get("operations", sorted(allowed))
        targets = body.get("targets", [])
        require(isinstance(ops, list) and ops and all(isinstance(o, str) and o in allowed for o in ops),
                "通道不支持所选操作。")
        require(isinstance(targets, list) and all(isinstance(t, str) and SAFE_SLOT_RE.fullmatch(t)
                                                  for t in targets), "目标应为项目内的部位或任务编号。")
        require(not ("limit" in body and "work" in body), "请选择共享次数或明确的任务清单。")
        gid = uuid4().hex
        g = dict(id=gid, stage=scope, provider=provider, targets=targets, operations=ops,
                 revision=project["revision"], created=_now_iso(), events=[], changes=[],
                 accounts={provider: ledger.digest([gid, key])} if key else {},
                 preference=text(body["preference"], "制作偏好") if "preference" in body else "")
        if "limit" in body:
            g["limit"] = ledger.count(body["limit"], 10000)
        else:
            g["work"] = {}
            if "work" in body:
                add_work(g, body["work"])
        if "cap" in body:
            g["cap"] = ledger.count(body["cap"], 100000000)
        grants.append(g)
    else:
        g = next((g for g in grants if g["id"] == body.get("grant_id") and g["stage"] == scope
                  and "provider" in g), None)
        require(g and not g.get("closed"), "请核对授权范围和当前状态。")
        if action == "stop":
            if "only_stage" in body:
                stage = body["only_stage"]
                require(scope == "project" and isinstance(stage, str) and stage in ledger.STAGES
                        and applies(g, stage), "请选择这份角色授权仍有效的阶段。")
                g.setdefault("excluded", []).append(stage)
            else:
                g.update(closed=_now_iso(), reason="已停止")
        elif action == "plan":
            require("work" in g, "已有共享次数，请直接使用。")
            add_work(g, body.get("work"))
        else:
            delta, cost = body.get("delta", 0), body.get("cap_delta", 0)
            require(type(delta) is int and abs(delta) <= 10000 and type(cost) is int
                    and abs(cost) <= 100000000 and (delta or cost), "请明确增减次数或金额。")
            balance = usage(g)
            if "work" in g and delta:
                item = body.get("item")
                require(item in g["work"] and balance["available_work"][item] + delta >= 0,
                        "请指定计划内的任务，不能撤回已占用次数。")
                g["work"][item] += delta
            elif delta:
                require("item" not in body and balance["remaining"] + delta >= 0, "不能撤回已占用次数。")
                g["limit"] += delta
            if cost:
                require("cap" in g and g["cap"] + cost >= balance["spent"], "请核对原费用上限与已占费用。")
                g["cap"] += cost
    g["changes"].append(dict(request_id=rid, action=action, evidence=evidence, signature=signature,
                             revision=project["revision"], created=_now_iso(),
                             **{k: body[k] for k in ("delta", "cap_delta", "item", "work", "limit", "cap", "only_stage")
                                if k in body}))
    if persist:
        ledger.save(root, grants)
    return public(g)


def resolve(grants, body, op, target, tasks, settings):
    stage, provider = body["stage"], body["provider"]
    key = op + "." + target
    matches = [g for g in grants if g.get("provider") == provider and not g.get("closed")
               and applies(g, stage) and op in g["operations"]
               and (not g["targets"] or target in g["targets"])
               and ("grant_id" not in body or g["id"] == body["grant_id"])]
    if matches and provider not in ledger.WEB:
        api_key = channel(settings, provider)
        matches = [g for g in matches if ledger.digest([g["id"], api_key]) == g["accounts"][provider]]
        require(matches, "API 账号已变化，请重新授权。")
    # Spend specific exceptions first, then stage and finally project budgets.
    matches.sort(key=lambda g: (key not in g.get("work", {}), not g["targets"], g["stage"] == "project"))
    for g in matches:
        balance = usage(g)
        remaining = balance["available_work"].get(key, 0) if "work" in g else balance["remaining"]
        if remaining >= tasks:
            return g, balance
    raise InvalidInput("只需补充本任务的次数或任务清单。" if matches else "请核对本任务的通道和授权范围。",
                       need="tasks" if matches else "channel", provider=provider, item=key, tasks=tasks)


def check_prior(grants, body, op, target, rid, project):
    prior = False
    settled = set()
    legacy_refunds = set()
    for g in grants:
        for event in g["events"]:
            if body["action"] in ("check", "run") or body.get("grant_id") == g["id"]:
                require(event["request_id"] != rid, "该请求已登记，请查记录，勿重复提交。")
            if event["target"] != target or event["route"].split(".")[0] != op:
                continue
            require(event["status"] != "pending", "同一任务待核账，请先查订单和扣费。")
            if event.get("job_id"):
                job = project["jobs"].get(event["job_id"])
                require(job and ledger.matches_job(job, op, target), "请先核对上次订单对应的项目任务。")
                # The synchronous Images API has no lookup. Only an explicit receipt
                # can resolve a lost response, without inventing a successful image.
                if (event.get("recorded") and event["route"] == "image.openai"
                        and job["provider"] == "openai" and job["input_revision"] == event["revision"]
                        and job["status"] in ("unknown", "failed")):
                    settled.add(job["job_id"])
            elif event["route"] == "image.openai" and event["status"] == "no_order" and event.get("recorded"):
                # Older refunds did not store job_id. Match only this target and input revision.
                legacy_refunds.add(event["revision"])
            prior = prior or event["status"] != "no_order"

    # A Studio or CLI submission may predate the first grant. Inspect all
    # matching jobs before offering a repeat, even when a newer grant exists.
    for job in project["jobs"].values():
        if not ledger.matches_job(job, op, target) or job["job_id"] in settled:
            continue
        if (job["provider"] == "openai" and job["input_revision"] in legacy_refunds
                and job["status"] in ("unknown", "failed")):
            continue
        require(job["status"] in ("success", "failed", "cancelled", "canceled"),
                "同一任务请先同步上次结果。")
        prior = True
    if prior and not body.get("repeat_reason"):
        raise InvalidInput("请先核对上次结果，再确认是否重做。", need="repeat", item=op + "." + target)


def current_files(root, project, op, target, options):
    if op == "image":
        multi = options.get("mode") == "image_to_multiview"
        require(target in (("head", "body") if multi else references.REF_SLOTS_ORDER), "请核对目标视图。")
        result = {}
        sources = options.get("source_slots", [])
        require(isinstance(sources, list), "请列出参考图。")
        for slot in sources:
            require(slot in references.REF_SLOTS_ORDER, "仅允许本角色的参考图。")
            rel = references.find_image_rel(root, project["assets"], slot)
            require(rel and (root / rel).is_file() and (root / rel).resolve() == root / rel
                    and root in (root / rel).parents, "参考图必须属于当前项目。")
            result[slot] = dict(path=rel, sha256=_sha256_file(root / rel))
        return result
    files = ledger.inputs(root, project, STAGE[op]).get(target)
    require(files, "请先准备当前角色的任务输入。")
    if op == "texture":
        require(files["uv"] and files["front"], "贴图需要本地 UV 和正面参考图。")
    return {"model": files["model"]} if op == "uv" else files


def run(handler, root, project, grants, body):
    require(set(body) <= {"action", "stage", "expected_revision", "provider", "operation", "target",
                          "request_id", "grant_id", "confirmed", "options", "tasks", "outputs", "repeat_reason",
                          "cost", "cost_source", "upper_bound", "preview_token"}, "未知任务参数。")
    op, target, provider = body.get("operation"), body.get("target"), body.get("provider")
    require(isinstance(op, str) and op in ledger.STAGES.get(body["stage"], ())
            and isinstance(target, str) and SAFE_SLOT_RE.fullmatch(target)
            and isinstance(provider, str) and op in CHANNELS.get(provider, ()), "请核对阶段、通道、操作和目标。")
    options = body.get("options", {})
    require(isinstance(options, dict) and set(options) <= OPTIONS[op], "请使用本操作支持的制作参数。")
    web = provider in ledger.WEB
    multi = op == "candidate" and web
    tasks = ledger.count(body.get("tasks", 1), 4 if multi else 1)
    outputs = ledger.count(body.get("outputs", tasks), 4 if multi else 1)
    require(outputs >= tasks, "请核对任务与产物数。")
    rid = identifier(body.get("request_id", uuid4().hex))
    check_prior(grants, body, op, target, rid, project)
    g, balance = resolve(grants, body, op, target, tasks, handler.settings_store)
    files = current_files(root, project, op, target, options)
    event = dict(stage=body["stage"], route=op + "." + provider, target=target, tasks=tasks, outputs=outputs,
                 revision=project["revision"], inputs=files, status="pending", request_id=rid,
                 parameters={k: v for k, v in options.items() if k not in ("public_urls", "prompt", "negative_prompt")})
    if "repeat_reason" in body:
        event["repeat_reason"] = text(body["repeat_reason"], "重做原因", 300)
    if "cap" in g:
        require("cost" in body, "请提供本批可核实的费用上界。")
        cost = ledger.count(body.get("cost"), 100000000)
        require(body.get("upper_bound") is True and cost + balance["spent"] <= g["cap"],
                "请核对费用上界及剩余预算。")
        event.update(cost=cost, cost_source=text(body.get("cost_source"), "费用依据", 200))
    elif set(body) & {"cost", "upper_bound", "cost_source"}:
        raise InvalidInput("此份授权没有金额上限，请核对授权编号。")
    if "public_urls" in options and provider != "tokenhub":
        require(not options["public_urls"], "仅 TokenHub 使用图片链接。")
    if web:
        preview = dict(provider=provider, endpoint=PROVIDER_SPECS[provider]["default_base_url"],
                       files=files, tasks=tasks, outputs=outputs, options=options)
        if op == "segment" and options.get("copy_id"):
            _, source = ledger.segment_input(root, project, target, provider, options)
            preview["copy"] = event["upload"] = source
    else:
        service = copy.copy(handler.provider_jobs)
        service.settings = ledger.SubmissionSettings(handler.settings_store, provider, g)
        if provider == "tokenhub":
            urls = options.get("public_urls")
            require(isinstance(urls, list) and len(urls) == len(files)
                    and all(isinstance(u, str) and u.startswith("https://") for u in urls),
                    "请核对已获准使用的各视图 HTTPS 链接。")
        preview, submit = ledger.api_request(service, project, op, provider, target, options, handler, options)
        if preview.get("uv_over_limit"):
            raise InvalidInput("当前模型超过 Smart UV 上限，请先减面或拆组。")
        if op == "segment":
            event["upload"] = preview["input_check"]
        if op == "texture":
            event["resolved_input"] = preview["resolved_input"]
    token = ledger.digest([g["id"], balance, options, preview, {k: v for k, v in event.items() if k != "request_id"}])
    if body["action"] == "check":
        return dict(grant_id=g["id"], preview=preview, preview_token=token, **balance)
    require(body.get("confirmed") is True and body.get("preview_token", token) == token, "请核对最新任务预检。")
    event["created"] = _now_iso()
    g["events"].append(event)
    if g.get("manual"):
        g.update(closed=_now_iso(), reason="单次确认")
    ledger.save(root, grants)
    result = {}
    if not web:
        response = submit()
        result = response.fields if isinstance(response, ProjectResult) else response
        job = result["job"]
        event.update(status="submitted", job_id=job["job_id"],
                     task_ids=[job["provider_task_id"] or job["params"]["client_request_id"]])
        ledger.save(root, grants)
    return dict(result, grant_id=g["id"], event=event, **usage(g))


def execute(handler, root, project, grants, body):
    action = body["action"]
    if action == "list":
        return {"permissions": [public(g) for g in grants if "provider" in g],
                "legacy": [ledger.public(g) for g in grants if "provider" not in g]}
    if action in CHANGES:
        return {"permission": change(root, project, body, handler.settings_store, grants)}
    if action == "settle":
        g = next((g for g in grants if "provider" in g and g["id"] == body.get("grant_id")), None)
        require(g and body["stage"] == g["stage"], "请核对原授权编号与范围。")
        ledger.receipt(grants, g, body, project)
        ledger.save(root, grants)
        return {"permission": public(g)}
    return run(handler, root, project, grants, body)


def local(store, pid, body):
    """Identical adapter for CLI and stdio. No running Studio or Blender required."""
    import threading
    from types import SimpleNamespace
    from server.services.jobs import ProviderJobs
    from server.settings_store import SettingsStore

    settings = SettingsStore()
    handler = SimpleNamespace(store=store, provider_jobs=ProviderJobs(store, settings), settings_store=settings,
                              image_client_factories={}, server=SimpleNamespace(openai_image_submit_lock=threading.Lock()))
    require(isinstance(body, dict) and isinstance(body.get("action"), str)
            and body["action"] in ACTIONS, "请使用对话授权操作。")
    return ledger.execute(handler, pid, body)


def managed(root, stage):
    return any("provider" in g and covers_stage(g, stage) for g in ledger.read(root))


def direct(handler, pid, stage, body):
    """Inside the HTTP project's exclusive lock. Preserve normal endpoint response fields."""
    from server.services import checked_project
    require(type(body.get("expected_revision")) is int, "请提供当前 expected_revision。")
    root = handler.store.project_dir(pid)
    project = checked_project(handler.store, pid, body)
    op = body.get("stage", "uv") if stage == "proportion" else ledger.STAGES[stage][0]
    require(isinstance(op, str) and op in ledger.STAGES[stage], "请选择本阶段操作。")
    provider = body.get("provider") or ("tripo_cn" if stage not in ("candidates", "groups")
                                       else project.get("default_provider"))
    target = {"image": body.get("target_slot", "head_front"), "rig": "rig",
              "uv": body.get("group", "head"), "texture": body.get("group", "head")}.get(op, body.get("role", "head"))
    options = {k: v for k, v in body.items() if k in OPTIONS[op]}
    if op == "image" and "source_slots" not in options and body.get("source_slot"):
        options["source_slots"] = [body["source_slot"]]
    data = {k: body[k] for k in ("request_id", "repeat_reason", "cost", "cost_source", "upper_bound") if k in body}
    data.update(action="run", stage=stage, operation=op, provider=provider, target=target,
                confirmed=True, options=options)
    grants = ledger.read(root)
    # A human pressing a paid Studio button can explicitly approve just this
    # order. Keep the decision and reservation in one atomic ledger write.
    studio = getattr(handler, "headers", {}).get("X-Studio-Approval")
    require(isinstance(provider, str) and provider not in ledger.WEB and isinstance(target, str),
            "请核对 API 通道和目标。")
    has_scope = any(ledger.blocks(g) and (applies(g, stage) if "provider" in g else g["stage"] == stage)
                    for g in grants)
    if studio == "once" or (studio == "direct" and not has_scope):
        require(provider in CHANNELS and op in CHANNELS[provider], "请核对制作通道。")
        permission = change(root, project, dict(action="authorize", stage=stage, provider=provider,
            request_id=identifier(body.get("request_id")), confirmed=True, allow_upload=True,
            evidence="用户在 Studio 确认单次上传和付费", work={op + "." + target: 1},
            operations=[op], targets=[target]), handler.settings_store, grants, persist=False)
        data["grant_id"] = permission["id"]
        next(g for g in grants if g["id"] == permission["id"])["manual"] = True
    result = run(handler, root, project, grants, data)
    if op == "image" and result.get("completed"):
        updated = handler.store.get_project(pid)
        result = handler._with_project_views(pid, ProjectResult(updated, result), "reference_images", "files")
    return result
