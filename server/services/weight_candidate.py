# SPDX-License-Identifier: Apache-2.0
"""Limit a fresh weight probe to its original rig and verify the round trip."""
from __future__ import annotations

import math

from server.services import InvalidInput, pose_candidate
from server.services.pose_candidate import require
from server.services.skirt_weights import _at, _vertices
from server.services.vrm_diff import Model


def model(data):
    m = Model(data)
    require(not m.unreadable and m.vrm.get("specVersion") == "1.0", "无法完整读取 VRM 1.0")
    return m


def _row_ids(m, part):
    """Model.weights concatenates referenced vertices in primitive order."""
    node = _at(m.nodes, part["node"])
    require(part["node"] in m.active and node["name"] == part["name"] and node["mesh"] == part["meshIndex"],
            "预览分件已变化")
    mesh = _at(m.doc["meshes"], node["mesh"])
    offset = 0
    for index, prim in enumerate(mesh["primitives"]):
        xyz, _, _, used = _vertices(m.doc, m.binary, node, prim)
        if index == part["primitive"]:
            return {v: (offset+i, xyz[i]) for i, v in enumerate(used)}
        offset += len(used)
    raise InvalidInput("原图元缺失")


def prepare(c, m, requested_sign):
    """Translate VRM roles to the actual bone names, never to Blender indices."""
    s, trial = c["structure"], c["weightTrial"]
    plan = trial["plan"]
    require(plan["status"] == "candidate" and trial["restored"]
            and trial["source"] == plan["source"] == s["source"] and not s["source"]["physics"]
            and type(requested_sign) is int and requested_sign in (-1, 1)
            and plan["direction"]["sign"] == requested_sign and plan["point"] == trial["point"],
            "试验来源、还原或指定方向不一致")
    p = _at(s["points"], trial["point"])
    trial_patch, experiment = trial["patch"], p["experiment"]
    proposal, direction = plan["proposal"], plan["direction"]
    # In a coordinated trial each fraction already includes the signed mix.
    # The write axes are fixed even when vertices move in opposite directions.
    coordinated = "poseMatrix" in c
    sign = direction["sign"]
    roles = trial_patch["roles"][::-1] if sign > 0 else trial_patch["roles"]
    site = trial.get("site", {})
    require(not p["limits"] and experiment and site.get("point") == trial["point"]
            and site.get("bones") == trial_patch["roles"]
            and len(roles) == 2 and sign in (-1, 1)
            and (sign == 1 if coordinated else roles == [direction.get("from"), direction.get("to")])
            and roles[0] != roles[1] and all(k in s["expected"] for k in roles), "试验骨对与允许范围不符")
    part, edits = proposal["part"], proposal["edits"]
    require(part == s["parts"][p["part"]] and len(trial_patch["edits"]) == len(edits)
            and 2 <= len(edits) <= 128, "部位或试调范围不符")
    ids = {q["id"] for q in trial_patch["edits"]}
    seeds = set(experiment["seeds"])
    if coordinated:
        # Recheck the actual requested pair and orientation for each site.
        vertices = pose_candidate.checked_vertices(c)
    else:
        require(any(set(q["roles"]) == set(trial_patch["roles"]) for q in experiment["transfers"]), "试验骨对与允许范围不符")
        require(len(ids) == len(edits) and len(seeds) == 2 and seeds <= ids <= seeds.union(experiment["context"])
                and not ids.intersection(experiment["boundary"]), "编辑超出原始端点和第一圈")
        vertices = s["vertices"]
    bones = m.groups["skeleton"]["humanoid"]
    require(len(set(bones.values())) == len(bones), "人形骨骼映射不唯一")
    source, dest = [bones[k] for k in roles]
    indices = _row_ids(m, part)
    rows = m.weights[part["name"]]
    targets, changed = [], {}
    for applied, edit in zip(trial_patch["edits"], edits):
        r = vertices[str(applied["id"])]
        vertex, step = edit["vertex"], edit["fraction"]
        require(r["id"] == p["part"] and vertex == applied["vertex"] == r["vertex"] and vertex in indices
                and step == applied["fraction"] and (coordinated or step > 0)
                and 0 < abs(step) <= trial_patch["step"] <= trial["limit"] <= .02, "试调步长或顶点不符")
        index, xyz = indices[vertex]
        require(index not in changed and edit["bindM"] == r["bindM"] and math.dist(xyz, r["bindM"]) <= 1e-6,
                "只支持原始绑定坐标与预览世界坐标相符的独立顶点")
        old = dict(rows[index])
        require(old == {bones[k]: w for k, w in edit["before"].items()} and 2 <= len(old) <= 4
                and abs(sum(old.values())-1) < 1e-6 and 2*abs(step) <= min(old[source], old[dest]), "预览原权重或余量不符")
        changed[index] = {**old, source: old[source]-step, dest: old[dest]+step}
        targets.append(dict(edit, before=old))
    command = {"part": part["name"], "from": source, "to": dest, "edits": targets}
    if coordinated:
        # Verify the human-readable summary against the proposed weights.
        forward = sum(new[source] < dict(rows[i])[source] for i, new in changed.items())
        transfers = [{"from": a, "to": b, "vertices": n}
                     for (a, b), n in [(roles, forward), (roles[::-1], len(changed)-forward)] if n]
        require(direction == {"sign": sign, "transfers": transfers}, "实际权重转移与方向摘要不一致")
        command["coordinate"] = True
    return command, changed


def verify_models(before, control, after, part, changed):
    verify_parts(before, control, after, {part: changed})


def verify_parts(before, control, after, edits):
    """A single checked export, even when the target crosses a sewn seam."""
    require(edits and edits.keys() <= before.weights.keys(), "试验分件不完整")
    require(before.groups == control.groups, "未改动的场景回导与原预览不一致，请核对母版及导出环境")
    require(before.bindings == after.bindings and before.weights.keys() == after.weights.keys()
            and all(before.groups[k] == after.groups[k] for k in before.groups if k != "skin"),
            "导出后的网格、绑定或非权重通道发生变化")
    for name, old in before.weights.items():
        new = after.weights[name]
        require(len(old) == len(new), "蒙皮顶点数量变化")
        if name not in edits:
            require(old == new, "其他分件权重发生变化")
            continue
        hits, changed = set(), edits[name]
        for i, (a, b) in enumerate(zip(old, new)):
            if i not in changed:
                require(a == b, "范围外顶点权重发生变化")
                continue
            want, got = changed[i], dict(b)
            require(a != b and want.keys() == got.keys() and all(abs(got[k]-v) < 1e-6 for k, v in want.items()),
                    "导出权重与试验份额不符")
            hits.add(i)
        require(hits and hits == changed.keys(), "试验顶点未完整导出")


def verify_scene(groups, part):
    changes = [(g["key"], c["name"], c["state"], c["fields"]) for g in groups for c in g["changes"]]
    require(changes == [("skin", part, "changed", ["weights"])], "试验场景发生范围外变化或未命中")


def reproduction(c, pair):
    """A changed peak alone does not establish that the tested point moved."""
    t = c["weightTrial"]
    p = c["structure"]["points"][t["point"]]
    frame = c["frame"]
    shots = t["source"]["shots"]
    angle = shots[p["view"]]["angle"]
    where = f'{t["source"]["mode"]} {c["side"]} {c["zone"]} F{frame} {angle}° {p["metric"]}'
    require(pair["samePose"] and not pair["limitReason"]
            and [v["shot"] for v in pair["views"]] == shots, f"{where} 试验姿态或机位未复现")
    view = pair["views"][p["view"]]
    found = [q for q in view.get("metrics", []) if q["metric"] == p["metric"]]
    require(len(found) == 1, f"{where} 追踪记录缺失或重复")
    metric = found[0]
    groups = metric.get("anchors")
    require(groups and len(groups) == 2, f"{where} 缺少双向支撑点追踪")
    for group in groups:
        require(group and len(group) == len(groups[0]) and p["index"] < len(group), f"{where} 缺少支撑点")
        for anchor in group:
            states = anchor.get("states", [])
            require(len(states) == 2 and all(s.get("visibility", {}).get("status") and not s.get("missing")
                                             for s in states), f"{where} 缺少支撑点可见性或追踪")
    anchors = groups[0]
    base = anchors[p["index"]]
    require((base["part"], base["edge"], base["t"]) == (p["part"], p["edge"], p["t"]),
            "原始测量点发生变化")
    decision = t["plan"]["direction"]
    inward, common, limitations = [], [], list(metric["reasons"])

    def matches(a, b):
        return all(type(x) in (int, float) and math.isfinite(x) for x in (a, b)) and abs(a-b) <= .005

    for i, control in enumerate([t["controls"][0], t["controls"][2 if decision["sign"] > 0 else 1]]):
        f, = [r for r in control["frames"] if r["frame"] == frame]
        v = f["views"][p["view"]]
        at, = [j for j, h in enumerate(pair["rigs"][i]["history"]) if h["frame"] == frame]
        require(len(v["fixed"]) == len(anchors)
                and matches(metric["mm"][i], v["metrics"].get(p["metric"])), "轮廓响应与试验不符")
        for point, a in zip(v["fixed"], anchors):
            state = a["states"][i]
            visibility = state.get("visibility", {}).get("status")
            require((visibility == "visible" or (i == 1 and visibility == "blocked"))
                    and visibility == point.get("visibility")
                    and math.dist(point["worldM"], state["worldM"]) <= .000005
                    and matches(point.get("inwardMm"), state["inwardMm"][at]), "原测量点或支撑响应与试验不符")
            # The material point can be reproduced behind the silhouette.
            # Preserve the draft and hold it for a different view.
            if visibility == "blocked" and "visibility" not in limitations:
                limitations.append("visibility")
        # Studio uses each rig's own T pose. The experiment also measures
        # both versions relative to the unedited rig's original T pose.
        state = base["states"][i]
        inward.append(state["inwardMm"][at])
        common.append(round(inward[-1]+base["states"][0]["restRadiusMm"]-state["restRadiusMm"], 3))
        require(matches(common[-1], v["fixed"][p["index"]].get("fromBaselineMm")), "共同参照下的内收量不符")
    return dict(metric=p["metric"], angle=view["shot"]["angle"], mm=metric["mm"], inwardMm=inward,
                fromBaselineMm=common,
                change=metric["change"], limitations=limitations)


def review(c, reports):
    """Keep each structural cue and every adverse observation, including transitions."""
    target = partner = None
    guards = {}
    frames = {q["frame"] for q in c["weightTrial"]["controls"][0]["frames"]} if "poseMatrix" in c else set()
    risks, unresolved, modes = [], [], {}
    for report in reports:
        mode = report["mode"]
        cases = report["cases"]
        modes[mode] = dict(cases=len(cases), uncertain=sum("unknown" in r["tags"] for r in cases),
                           switched=sum("switched" in r["tags"] for r in cases))
        for row in cases:
            where = {k: row[k] for k in ("side", "zone", "frame")}
            if mode == c["structure"]["source"]["mode"] and all(c[k] == where[k] for k in ("side", "zone")):
                frame = row["frame"]
                if frame == c["frame"]:
                    require(target is None and row["manual"], "未唯一定位试验帧")
                    target = reproduction(c, row)
                if "partner" in c and frame == c["partner"]["frame"]:
                    require(partner is None and row["manual"], "未唯一定位第二处试验帧")
                    partner = reproduction(c["partner"], row)
                if frame in frames:
                    require(frame not in guards, "试验帧有重复")
                    guards[frame] = row
            where.update(mode=mode, priority=row["priority"], tags=row["tags"])
            added = [s for s in row["signals"] if s["change"] == "added"]
            alerts = [s["key"] for s in added]
            structural = [s for s in added if s["key"] in ("selfIntersection", "section", "contact")]
            rises = [dict(angle=v["shot"]["angle"], metric=m["metric"], mm=m["mm"],
                          **({"reference": m["reference"]} if "reference" in m else {}))
                     for v in row["views"] for m in v["metrics"] if m["change"] in ("added", "stronger")]
            if alerts or rises:
                if structural:
                    where["structuralChanges"] = structural
                risks.append(dict(where, newSignals=alerts, increases=rises))
            if row["priority"] == "P00" or row["rigs"][1]["outcome"] == "urgent":
                unresolved.append(where)
    require(target, "同帧对照缺少试验部位")
    priority = {"P00": 0, "P0": 1, "P1": 2, "P2": 3}
    risks.sort(key=lambda r: (priority.get(r["priority"], 4), not r["newSignals"]))
    result = dict(target=target, risks=risks, unresolved=unresolved, modes=modes)
    if "partner" in c:
        require(partner, "同帧对照缺少第二处试验")
        result["partner"] = partner
    if frames:
        result["guards"] = pose_candidate.verify_guards(c["weightTrial"], guards, c["poseMatrix"]["protect"])
    return result
