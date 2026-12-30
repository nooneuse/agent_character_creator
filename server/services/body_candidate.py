# SPDX-License-Identifier: Apache-2.0
"""Verify a fresh, scoped field trial before and after a Blender round trip."""
from __future__ import annotations

import math

from server.services.pose_candidate import require
from server.services.skirt_weights import _at
from server.services.weight_candidate import _row_ids

ARMS = {"leftElbow": "left", "rightElbow": "right"}
TRUNK = {"hips", "spine", "chest", "upperChest"}


def allowed_roles(region):
    if region == "chest":
        return TRUNK
    require(region in ARMS, "仅支持胸前或单侧肘部试验")
    return {ARMS[region]+key for key in ("UpperArm", "LowerArm")}


def prepare_trial(m, data, sha, target, requested):
    source = data["source"]
    region = source["region"]
    require(data["kind"] == ("order" if region == "chest" else "width"), "试验信号与部位不符")
    require(source["sha"] == sha and target == ":".join([source["mode"], region, str(source["frame"])])
            and data["restored"] and data["status"] == "candidate", "试验版本、部位或回退状态不符")
    choice = data["choice"]
    variant = _at(data["variants"], choice["index"])
    require(isinstance(requested, str) and data.get("request") == {"variant": requested}
            and choice.get("id") == variant.get("id") == requested
            and sum(v.get("id") == requested for v in data["variants"]) == 1 and not variant.get("blocked"),
            "未明确指定唯一的可执行试稿")
    require(choice["size"] == variant["size"] and 0 < choice["size"] <= 4096
            and choice["maxStep"] == variant["maxStep"] and 0 < choice["maxStep"] <= .65, "试验范围不符")
    controls = [t for t in variant["checks"] if t["target"]]
    require(len(controls) == 1 and not controls[0]["physics"]
            and all(controls[0][k] == source[k] for k in ("mode", "region", "frame"))
            and all(isinstance(controls[0].get(stage), dict)
                    and type(controls[0][stage].get("value")) in (int, float)
                    and math.isfinite(controls[0][stage]["value"]) for stage in ("before", "after")),
            "试验目标证据不足")
    allowed = allowed_roles(region)
    bones = m.groups["skeleton"]["humanoid"]
    require(allowed <= bones.keys() and len(set(bones.values())) == len(bones), "人形骨映射缺失或重复")
    commands, changes = {}, {}
    maximum = 0.
    witnesses = {p["part"] for p in controls[0]["before"]["points"]}
    require(1 <= len(choice["parts"]) <= (1 if region == "chest" else 4), "涉及未支持的图元数量")
    for patch in choice["parts"]:
        part = patch["part"]
        name = part["name"]
        require(patch["edits"] and name in m.weights, "缺少试验顶点或蒙皮分件")
        if region == "chest":
            require(witnesses == {str(part["node"])+":"+str(part["primitive"])}, "胸前试验必须来自同一衣片")
        indices = _row_ids(m, part)
        for row in patch["edits"]:
            i, bind = indices[row["vertex"]]
            require(i not in changes.get(name, {}) and math.dist(bind, row["bindM"]) <= 1e-6,
                    "试验绑定位置不符或重复")
            before, after = row["before"], row["after"]
            roles = before.keys() | after.keys()
            require(roles <= bones.keys() and 1 <= len(after) <= 4
                    and all(math.isfinite(v) and 0 < v <= 1 for v in after.values())
                    and abs(sum(after.values()) - 1) <= 1e-6, "权重无效或影响骨过多")
            if region in ARMS:
                require(before.keys() == after.keys() == allowed, "手臂试验涉及其他骨骼")
            else:
                fixed = roles - allowed
                require(len(fixed) <= 1 and all(
                    before.get(k) == after.get(k) and (
                        k in {"leftShoulder", "rightShoulder", "leftUpperArm", "rightUpperArm"} or
                        (k in {"leftUpperLeg", "rightUpperLeg"} and before[k] < .005))
                    for k in fixed), "胸前试验不得改动肩袖、腿或其他骨骼")
            step = max(abs(before.get(k, 0)-after.get(k, 0)) for k in roles)
            maximum = max(maximum, step)
            old = {bones[k]: v for k, v in before.items()}
            new = {bones[k]: v for k, v in after.items()}
            # GLTFLoader normalises Float32 skin weights on import.
            raw = dict(m.weights[name][i])
            require(raw.keys() == old.keys() and all(abs(v-old[k]) <= 1.2e-7 for k, v in raw.items())
                    and 0 < step <= .65, "原权重不符或试验过大")
            changes.setdefault(name, {})[i] = new
            commands.setdefault(name, []).append(dict(bindM=row["bindM"], before=old, after=new))
    require(sum(map(len, changes.values())) == choice["size"] and abs(maximum-choice["maxStep"]) < 1e-7,
            "顶点计数或变化幅度不符")
    return {"allowed": sorted(bones[k] for k in allowed), "parts": commands}, changes


def verify_scene_parts(groups, names):
    changes = [(g["key"], c["name"], c["state"], c["fields"]) for g in groups for c in g["changes"]]
    expected = [("skin", n, "changed", ["weights"]) for n in names]
    require(sorted(changes) == sorted(expected), "场景有范围外修改或未命中")


def follow_up(comparison, unmeasured=(), shape_issues=(), guards=()):
    """Index concrete replay locations. Keep the individual readings in each action."""
    groups = {}

    def add(job, row, reason, kind=None):
        frame = row.get("frame")
        if frame is None:
            return
        key = (reason, row["region"], kind or row.get("kind"), job)
        if key not in groups:
            groups[key] = dict(reason=reason, region=row["region"], kind=key[2], job=job, frames=[])
        if frame not in groups[key]["frames"]:
            groups[key]["frames"].append(frame)
        return groups[key]

    for item in unmeasured:
        add(item["job"], item, "未能确认", "view")
    for item in shape_issues:
        add(item["job"], item, "未能确认" if item["state"] == "unknown" else "可能退步")
    for row in comparison["reports"]:
        job = row["id"]
        for c in row.get("contact", []):
            if (c.get("stretch") or {}).get("count"):
                add(job, c, "过渡区拉伸", "transition")
            if c.get("more") or c.get("missing"):
                add(job, c, "相交待查", "contact")
        for c in row["concerns"]:
            if c.get("stops"):
                add(job, c, "原结构提示待查")
            elif c.get("after") == "urgent" or 2 in c.get("levels", [])[1:]:
                add(job, c, "优先复查")
            elif c["state"] in ("risk", "unknown"):
                add(job, c, "可能退步" if c["state"] == "risk" else "未能确认")
    order = ["过渡区拉伸", "原结构提示待查", "优先复查", "可能退步", "相交待查", "未能确认", "试算保护项"]
    # Share a navigation location, never infer that an export peak verified
    # the same material points or the structural parent of a refinement.
    locations = {(g["job"], g["region"], g["kind"], f): g for g in groups.values() for f in g["frames"]}
    for index, guard in enumerate(guards):
        job, frame = guard["job"], guard["frame"]
        region, kind = guard["after"]["region"], guard["after"]["kind"]
        group = locations.get((job, region, kind, frame))
        if group is None:
            group = add(job, dict(frame=frame, region=region, kind=kind), "试算保护项")
        group.setdefault("guardIndices", []).append(index)
    return sorted(groups.values(), key=lambda g: order.index(g["reason"]))


def shape_checks(data):
    chosen = _at(data["variants"], data["choice"]["index"])
    return [t for t in chosen["checks"] if t["target"] or t.get("pinned") or t.get("shapeRequired")]


def curves_reproduced(a, b, chest):
    """Compare the same directed arc, including the neutral reference for a panel."""
    tolerances = {"spanMm": .25, "bowMm": .25, "hollowMm": .15, "crestMm": .15,
                  "jumpDeg": 3, "entryDeg": 3, "exitDeg": 3, "turnDeg": 6,
                  "reversals": 1, "concentration": .12}

    def close(u, v):
        if not isinstance(u, dict) or not isinstance(v, dict) or u.get("missing") or v.get("missing"):
            return False
        return all(type(u.get(k)) in (int, float) and type(v.get(k)) in (int, float)
                   and abs(u[k]-v[k]) <= tolerance for k, tolerance in tolerances.items())

    return (isinstance(a, list) and isinstance(b, list) and len(a) == len(b) == (1 if chest else 4)
            and all(close(u, v) and (not chest or close(u.get("reference"), v.get("reference")))
                    for u, v in zip(a, b)))


def shape_reproduced(row, planned, only=None):
    """Same side, same pose, both exported contours. Width alone can hide a notch."""
    versions = row.get("shapes", [])
    if len(versions) != 2:
        return False
    chest = planned["region"] == "chest"
    keys = {"drift": .02} if chest else {"inside": .02, "outside": .02, "inset": .05, "tipMm": .5}

    def matches(a, b, tolerance):
        return (isinstance(a, (float, int)) and isinstance(b, (float, int))
                and math.isfinite(a) and math.isfinite(b) and abs(a-b) <= tolerance)

    for rows, stage in zip(versions, ("before", "after")):
        if only is not None and only != stage:
            continue
        match = [r for r in rows if r["region"] == planned["region"] and r["frame"] == planned["frame"]]
        if len(match) != 1 or match[0].get("missing"):
            return False
        a, b = (planned[stage] or {}).get("shape") or {}, match[0].get("shape") or {}
        if any(not matches(a.get(k), b.get(k), t) for k, t in keys.items()):
            return False
        if ("priority" in planned or "curves" in a or "curves" in b) and not curves_reproduced(
                a.get("curves"), b.get("curves"), chest):
            return False
        if not chest:
            left, right = a.get("branches", []), b.get("branches", [])
            if len(left) != 4 or len(right) != 4 or any(
                    not matches(u.get("dentMm"), v.get("dentMm"), .5) for u, v in zip(left, right)):
                return False
            for u, v in zip(left, right):
                if u["dentMm"] <= .02 * planned[stage].get("restMm", 0):
                    continue
                # Normalised chord centres must still cover the original peak.
                window = v.get("window", [])
                if (not matches(u.get("peak"), v.get("peak"), 2) or len(window) != 2 or
                        not window[0] <= u["peak"] <= window[1]):
                    return False
    return True


def review_trial(probe, comparison, report, data):
    """Keep all regressions and missing checks separate from target relief."""
    source = data["source"]
    require(comparison["sha"] == [probe["sha"], report["candidate"]["vrm"]]
            and comparison.get("projectRevision") == probe.get("projectRevision")
            and comparison.get("history") == probe.get("history") and comparison["jobs"] == probe["jobs"] and not comparison["excluded"]
            and comparison["banks"] == probe["banks"] and not comparison["pairing"]["missing"],
            "复测动作、版本、骨架或网格不一致")
    require(report["rows"] == comparison["pairing"]["changed"], "回放识别的顶点变化数量不符")
    risks, checks, persistent = [], [], []
    for row in comparison["reports"]:
        for c in row["concerns"]:
            entry = dict(c, job=row["id"])
            if c["state"] in ("risk", "unknown"):
                risks.append(entry)
            if c["region"] == source["region"] and c["kind"] == data["kind"]:
                if row["id"] == source["mode"] and c["frame"] == source["frame"]:
                    checks.append(entry)
                if c["state"] == "persists" or c.get("stops"):
                    persistent.append(entry)
    require(len(checks) == 1, "没有复测原始目标")
    reports = {r["id"]: r for r in comparison["reports"]}
    views = [dict(v, job=r["id"]) for r in comparison["reports"] for v in r.get("view", [])
             if v["region"] == source["region"]]
    hold = []
    # Match per shot, not just by region. A result on one camera cannot
    # stand in for a missing second projection, even at the same frame.
    unmeasured = []
    for job in comparison["jobs"]:
        clip = job.get("clip")
        if not clip:
            continue
        region = clip.get("focus") or source["region"]
        row = reports.get(job["id"], {})
        view = next((v for v in row.get("view", []) if v["region"] == region), None)
        needs_pick = clip.get("xy") is not None or region == source["region"] == "chest"
        if (not view or (region in ARMS and not view.get("status")) or
                (needs_pick and not view.get("pick", {}).get("status"))):
            unmeasured.append(dict(job=job["id"], frame=clip["frame"], region=region))
    if unmeasured:
        hold.append("指定机位缺测，请核对部位或补充画面点位")
    target = checks[0]
    if target["state"] not in ("replay", "observe") or persistent:
        hold.append("原目标仍待处理")
    chosen = _at(data["variants"], data["choice"]["index"])
    if chosen["reasons"]:
        hold.append("所选试稿有测量提示，按帧复看")
    if any(r.get("stops") for r in reports[source["mode"]].get("shapes", [[], []])[1]
           if r["region"] == source["region"] and r["frame"] == source["frame"]):
        hold.append("回导目标仍有形态提示")
    # Index every trial observation, independently of escalation thresholds.
    # Keep the original and structural baselines separate even at one frame.
    guard_review = [dict(item, baseline=baseline)
                    for field, baseline in (("risks", "original"), ("guardChanges", "structural"))
                    for item in chosen.get(field, [])]
    if any(item.get("reviewOnly") for item in guard_review):
        hold.append("保护项有跨件、附加层或取样点变化，单独复看")
    planned = next(t for t in chosen["checks"] if t["target"])
    shape_issues = []
    jobs = {job["id"]: job for job in comparison["jobs"]}
    recorded = {(r["job"], r["region"], r["frame"], r["state"]) for r in risks if r["kind"] == "shape"}
    warnings = {(r["job"], r["frame"]): r for r in chosen.get("shapeRisks", [])}
    arcs = []
    for t in shape_checks(data):
        name, frame = t["job"], t["frame"]
        job = jobs.get(name, {})
        same_pose = (job.get("mode") == t["mode"] and job.get("physics") == t["physics"]
                     and t["region"] == source["region"] and (not t["target"] or name == source["mode"]))
        key = (name, source["region"], frame)
        stages = {k: same_pose and shape_reproduced(reports.get(name, {}), t, only=k)
                  for k in ("before", "after")}
        replayed = all(stages.values())
        if "priority" in t:
            arcs.append(dict(job=name, frame=frame, priority=t["priority"], region=t["region"],
                             reproduced=replayed, target=t["target"], **stages))
        if not replayed:
            state, reason = "unknown", "回导形态缺测或与试验不符"
        elif (name, frame) in warnings:
            # A small export drift can move a trial warning below threshold.
            if (*key, "unknown") in recorded:
                continue
            warning = warnings[name, frame]
            state, reason = warning.get("state", "risk"), "、".join(warning["flags"])
        else:
            continue
        if (*key, state) not in recorded:
            shape_issues.append(dict(job=name, frame=frame, region=source["region"], kind="shape",
                                     state=state, sideIssue=reason))
    if shape_issues:
        hold.append("回导目标、邻帧或保护帧的轮廓仍需复查")
        risks.extend(shape_issues)
    values = target.get("values", [])
    if (target.get("levels") != [planned[k]["level"] for k in ("before", "after")] or len(values) != 2 or
            not math.isclose(values[0], planned["before"]["value"], abs_tol=1e-5) or
            not math.isclose(values[1], planned["after"]["value"], abs_tol=.02)):
        hold.append("回导后主测量未复现试验结果，复查实际截线与蒙皮")
    if any(v.get("status") != "changed" or not v.get("deltaMm", 0) > 0
           for v in views if source["region"] in ARMS):
        hold.append("指定机位变化不足或有遮挡、裁切")
    if any(v["pick"]["status"] != "changed" for v in views if "pick" in v):
        hold.append("定点变化不明显或前景未确认，另看轮廓")
    contact = [dict(t, job=r["id"]) for r in comparison["reports"] for t in r.get("contact", [])
               if t.get("more") or t.get("missing")]
    if contact:
        hold.append("有新增局部相交或缺测，复看接触与结构")
    stretched = [dict(t["stretch"], job=r["id"], region=t["region"], frame=t["frame"])
                 for r in comparison["reports"] for t in r.get("contact", [])
                 if (t.get("stretch") or {}).get("count")]
    if stretched:
        hold.append("复查过渡区新拉伸和局部尖折")
    if risks:
        hold.append("有新风险或缺测")
    if any(t.get("missing") for t in comparison.get("history", [])):
        hold.append("姿态参照有待定位项")
    if probe.get("missing") or comparison["missing"]:
        hold.append("覆盖不全")
    # A repeated critical-pose defect may have no edge/width signal or
    # negative delta. A shared defect remains an independent reason to hold.
    if any(r["stats"][1]["urgent"] or
           any(c.get("kind") == "posture" and c.get("after") == "urgent" for c in r["concerns"])
           for r in comparison["reports"]):
        hold.append("新稿仍有优先复查项")
    arcs.sort(key=lambda t: ("P00", "P0", "P1", "P2").index(t["priority"]))
    return dict(status="hold" if hold else "reviewRequired", reasons=hold, risks=risks, curveReplay=arcs,
                trialWarnings=chosen["reasons"], target=checks[0], views=views, contact=contact, stretch=stretched, guardReview=guard_review,
                persistent=persistent, missing=comparison["missing"], unmeasuredViews=unmeasured,
                followUp=follow_up(comparison, unmeasured, shape_issues, guard_review))
