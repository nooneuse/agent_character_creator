# SPDX-License-Identifier: Apache-2.0
"""Reconcile one fresh multi-pose result with both source surfaces."""
from __future__ import annotations

import math

from server.services import InvalidInput, poses
from server.services.skirt_weights import _at


def require(ok, message):
    if not ok:
        raise InvalidInput(message)


def targets(target, partner, protect):
    names = [target] + ([] if partner is None else [partner]) + list(protect)
    require(len(set(names)) == len(names), "目标与保护帧需分别指定，不能重复")
    for key in names:
        fields = key.split(":")
        require(len(fields) == 4 and fields[:3] == names[0].split(":")[:3]
                and fields[0] in poses.LAST and fields[1] in ("left", "right")
                and fields[2] in ("hip", "knee", "shoulder", "elbow")
                and fields[3].isascii() and fields[3].isdigit() and len(fields[3]) <= 3
                and str(int(fields[3])) == fields[3] and int(fields[3]) <= poses.LAST[fields[0]],
                "请提供同动作、同侧、同关节的有效帧，其他动作请用 --watch")
    return names


def next_checks(names, watch, risks):
    """List replay discoveries for another run, never retry automatically."""
    queued = set(names)
    prefix = names[0].rsplit(":", 1)[0]
    result = dict(protect=[], watch=[])
    for row in risks:
        target = ":".join(str(row[k]) for k in ("mode", "side", "zone", "frame"))
        if target in queued:
            continue
        queued.add(target)
        if target.rsplit(":", 1)[0] == prefix:
            result["protect"].append(target)
        elif target not in watch:
            result["watch"].append(target)
    return result


def requested_trial(cases, names, paired, limit, request):
    """Bind the one explicitly replayed vector to the requested controls."""
    items = {q["frame"]: q for q in cases}
    frames = [int(q.split(":")[-1]) for q in names]
    require(len(items) == len(cases) and set(items) == set(frames), "试验取样不完整")
    c = items[frames[0]]
    m = c["poseMatrix"]
    require(m["source"] == c["structure"]["source"], "组合来源不一致")
    if m["status"] == "blocked" or request is None:
        require(m["status"] in ("blocked", "review") and not m.get("request"), "未指定组合，不可执行")
        c["weightTrial"] = dict(limit=limit, plan=dict(status=m["status"], reasons=m.get("blocked") or []))
        return c
    require(m["status"] == "candidate" and m.get("request") == request and len(m["trials"]) == 1
            and m["protect"] == frames[1:] and paired == ("partner" in m), "组合或保护帧与本次请求不一致")

    def validate(row, t, readings, mix):
        plan = t["plan"]
        require(plan["status"] == "candidate" and plan["direction"]["sign"] == 1 and t["restored"]
                and t["limit"] == limit and t["source"] == plan["source"] == row["structure"]["source"]
                and t["source"]["frame"] == row["frame"] and t["patch"]["mix"] == t["mix"] == mix
                and bool(t.get("wide")) == request["wide"] and bool(t["patch"].get("paired")) == paired
                and all(r["index"] == 0 and r["wide"] == request["wide"] for r in readings)
                and [r["sign"] for r in readings] == [-1, 1]
                and [r["mix"] for r in readings] == [[-x for x in mix], mix], "组合未按指定系数独立实测")
        controls = t["controls"]
        require([q["sign"] for q in controls] == [0, -1, 1, 0] and controls[0]["frames"] == controls[-1]["frames"]
                and all(set(frames) <= {f["frame"] for f in q["frames"]} for q in controls),
                "组合缺少保护帧或还原对照")
        row["weightTrial"] = t

    t, = m["trials"]
    validate(c, t, m["readings"], request["mix"])
    if paired:
        b = items[frames[1]]
        require(len(m["paired"]) == 1 and m["paired"][0]["index"] == 0
                and m["partner"] == b["structure"]["source"], "缺少第二处独立取样")
        peer, = m["paired"]
        other = peer["trial"]
        validate(b, other, peer["readings"], request["mix"][::-1])
        require(t["patch"]["roles"] == other["patch"]["roles"] and t["patch"]["edits"] == other["patch"]["edits"]
                and t["plan"]["proposal"] == other["plan"]["proposal"]
                and t["plan"]["direction"] == other["plan"]["direction"], "两处未复现同一改动")
        c["partner"] = b
    return c


def _field(c, roles, wide):
    s, t = c["structure"], c["weightTrial"]
    p = _at(s["points"], t["point"])
    e = p["experiment"]
    site = t.get("site", {})
    require(not p["limits"] and e and all(k in s["expected"] for k in roles)
            and site.get("point", t["point"]) == t["point"], "原始选区不允许试调")
    pairs = [r for r in e["transfers"] if sorted(r["roles"]) == sorted(roles)]
    require(len(pairs) == 1 and len(set(roles)) == 2, "指定骨对不在两端的共同影响内")
    transfer = pairs[0]
    step = min(t["limit"], transfer["maxSymmetricFraction"]/2)
    # Explicit probes preserve the order across sites. Legacy paired controls
    # use canonical ordering because each seed may list the roles differently.
    default = sorted(transfer["roles"]) if t["patch"].get("paired") else transfer["roles"]
    require(site.get("bones", default) == roles and .001 <= step <= .02, "两处的骨对或余量不一致")
    seeds, allowed = e["seeds"], e["seeds"] + e["context"]
    require(len(set(seeds)) == 2 and len(set(allowed)) == len(allowed)
            and not set(allowed).intersection(e["boundary"]), "第一圈与冻结边界重合")
    vertices = {i: s["vertices"][str(i)] for i in allowed}
    a, b = [vertices[k]["bindM"] for k in seeds]
    radius = min(22, .08*c["scaleMm"])
    require(radius > 0 and math.dist(a, b) > 1e-6, "原始支撑边无效")
    caps = {}
    for k, r in vertices.items():
        point = r["bindM"]
        d = 1000*min(math.dist(point, a), math.dist(point, b))/radius
        weights = {w["role"]: w["value"] for w in r["weights"]}
        room = min(weights.get(bone, 0)/2 for bone in roles)
        cap = min(step*max(0, 1-d)**2, room)
        # A wide pass redistributes only over the initial footprint. At
        # the edge of the radius, the narrow pass can discard a tiny step.
        if cap > 1e-6:
            caps[k] = min(step*max(0, 1-d*d), room) if wide else cap
    require(set(seeds) <= caps.keys(), "原始端点缺少双向余量")
    return p, vertices, caps, step


def checked_vertices(c):
    """Rebuild signed fractions from the unedited bind-space samples."""
    t = c["weightTrial"]
    patch, mix = t["patch"], t["mix"]
    require(len(mix) == 2 and all(math.isfinite(x) and abs(x) <= 1 for x in mix) and any(mix)
            and mix == patch["mix"] and bool(patch.get("paired")) == ("partner" in c)
            and bool(patch.get("wide")) == bool(t.get("wide")), "组合系数不符")
    wide = bool(t.get("wide"))
    p, rows, a, step = _field(c, patch["roles"], wide)
    if "partner" in c:
        q, other, b, second = _field(c["partner"], patch["roles"], False)
        require(not wide and p["part"] == q["part"] and rows.keys() & other.keys()
                and not set(p["experiment"]["seeds"]).intersection(q["experiment"]["seeds"])
                and all(rows[i] == other[i] for i in rows.keys() & other.keys()), "两处的编辑邻域不匹配")
        rows.update(other)
        step = max(step, second)
        fractions = {}
        for k in a.keys() | b.keys():
            x, y = a.get(k, 0), b.get(k, 0)
            fractions[k] = max(x, y)*(mix[0]*x + mix[1]*y)/(x+y)
    else:
        start, end = [rows[k]["bindM"] for k in p["experiment"]["seeds"]]
        axis = [y-x for x, y in zip(start, end)]
        length2 = sum(x*x for x in axis)
        fractions = {}
        for i, cap in a.items():
            along = sum(d*(x-y) for d, x, y in zip(axis, rows[i]["bindM"], start))/length2
            u = min(1, max(0, along))
            fractions[i] = cap*((1-u)*mix[0] + u*mix[1])
    want = {k: x for k, x in fractions.items() if abs(x) > 1e-6}
    require(patch["step"] == step and len(patch["edits"]) == len(want)
            and {r["id"] for r in patch["edits"]} == want.keys()
            and all(abs(want[r["id"]]-r["fraction"]) < 1e-10 for r in patch["edits"]),
            "组合与原始选区的可用份额不一致")
    return {str(k): r for k, r in rows.items()}


def verify_guards(t, poses_by_frame, protect=()):
    """Round-trip both views, including the readings below cue thresholds."""
    rows = t["controls"]
    sign = t["plan"]["direction"]["sign"]
    original, changed = rows[0]["frames"], rows[2 if sign > 0 else 1]["frames"]
    require(len(original) == len(changed) == len(poses_by_frame), "回导保护帧缺失或重复")
    unconfirmed = []
    for a, b in zip(original, changed):
        frame = a["frame"]
        pair = poses_by_frame.get(frame)
        require(frame == b["frame"] and pair and pair["manual"], "未回导指定试验帧")
        if not pair["samePose"] or pair["limitReason"] or len(pair["views"]) != 2:
            unconfirmed.append(dict(frame=frame, reason=pair["limitReason"] or "pose"))
            continue
        for j, v in enumerate(pair["views"]):
            old, new = a["views"][j], b["views"][j]
            if v["shot"] != old["shot"] or v["shot"] != new["shot"]:
                unconfirmed.append(dict(frame=frame, angle=v["shot"]["angle"], reason="framing"))
                continue
            if frame in protect or any(q.get("priority") in ("P00", "P0") for q in (a, pair)):
                # Joint diff tracks each support in both directions, including
                # occlusion and the reference pose behind width changes.
                active = set(old.get("active", ())) | set(new.get("active", ()))
                observed = {m["metric"]: m for m in v["metrics"]}
                active.update(k for k, m in observed.items() if any(m["active"]))
                for key in sorted(active):
                    reasons = observed[key]["reasons"] if key in observed else ["reading"]
                    if reasons:
                        unconfirmed.append(dict(frame=frame, angle=v["shot"]["angle"], reason="support",
                                                metric=key, reasons=reasons))
            for i, want in enumerate([old["metrics"], new["metrics"]]):
                actual = v["readingsMm"][i]
                require(actual.keys() == want.keys(), "回导读数不完整")
                for key, x in want.items():
                    y = actual[key]
                    if x != y and (x is None or y is None or not abs(x-y) <= .005):
                        unconfirmed.append(dict(frame=frame, angle=v["shot"]["angle"], reason="reading",
                                                 metric=key, rig=i, expected=x, measured=y))
    return dict(frames=sorted(poses_by_frame), unconfirmed=unconfirmed)
