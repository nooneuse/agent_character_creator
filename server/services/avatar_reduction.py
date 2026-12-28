# SPDX-License-Identifier: Apache-2.0
"""Budget the visible, exported avatar. No bpy or project writes here."""
from server.services import InvalidInput, history, morph_reduction
from server.services.vrm_diff import LOOK, Model

BLEND = "work/character_vrm_ready.blend"
VRM = "exports/avatar_preview.vrm"
VERSION = 2


def _surface_protection(node, slots):
    """Use the material role before the atlas. Hair atlases also carry bows and flowers."""
    extras = node.get("extras", {})
    role = extras.get("acc_material_group")
    atlas = extras.get("acc_texture_group")
    if not role and len(slots) == 1:
        material = slots[0]["material"] or ""
        if material.startswith("acc_mat_"):
            group, _, suffix = material.removeprefix("acc_mat_").partition("__")
            atlas = atlas or group
            role = suffix.split(".")[0]
    if role == "hair":
        return "头发"
    if role in ("head", "face"):
        return "面部"
    if role in ("accessories", "head_accessories"):
        return ""
    if atlas == "hair" or extras.get("acc_physics_group") == "swing_hair":
        return "头发"
    if atlas == "head" or extras.get("acc_source") == "head" or node["name"].startswith("head__"):
        return "面部"
    return ""


def inventory(model):
    if model.unreadable:
        raise InvalidInput("无法完整核对 VRM · " + "、".join(sorted(model.unreadable)))
    parts = {}
    for i in sorted(model.active):
        node = model.nodes[i]
        if "mesh" not in node:
            continue
        name = node["name"]
        primitives = model.groups["mesh"][name]["primitives"]
        mesh = model.doc["meshes"][node["mesh"]]
        count = sum(p["triangles"] for p in primitives)
        if not count:
            raise InvalidInput("无法核算空网格 · " + name)
        morph = any(p.get("targets") for p in mesh["primitives"])
        reason = ("多图元" if len(primitives) != 1 else "形态键" if morph else
                  "小件" if count <= 12 else "")
        mapping = morph_reduction.bindings(model, i) if morph and count >= 14 else {}
        parts[name] = dict(eligible=bool(mapping), keys=mapping.get("names", []),
                           roles=sorted(mapping.get("presets", {})),
                           triangles=count, vertices=sum(p["vertices"] for p in primitives),
                           primitives=len(primitives), skin="skin" in node, morph=morph,
                           protected=reason, physics=node.get("extras", {}).get("acc_physics_group"))
    if not parts:
        raise InvalidInput("没有可计数的网格。")
    return parts


def expected_changes(selection, parts):
    expected = dict(mesh=selection, skin=selection, material=["slots/" + k for k in selection])
    roles = sorted({role for k in selection for role in parts[k]["roles"]})
    if roles:
        expected["expression"] = ([k + "/" + key for k in selection for key in parts[k]["keys"]]
                                  + ["preset/" + role for role in roles])
    if set(roles).intersection(LOOK):
        expected["gaze"] = sorted(set(roles).intersection(LOOK))
    return expected


def source(root, project):
    files = {}
    for rel, slot in ((BLEND, "work_character_vrm_ready"), (VRM, "export_avatar_preview")):
        digest = project["assets"].get(slot, {}).get("sha256")
        history._check(history._path(root, rel), digest)
        files[rel] = digest
    return dict(project=project["id"], revision=project["revision"], files=files,
                version=VERSION)


def inspect(root, project):
    identity = source(root, project)
    raw = history._path(root, VRM).read_bytes()
    model = Model(raw)
    parts = with_roles(model)
    meta = project["assets"]["export_avatar_preview"].get("source_meta") or {}
    previous = meta.get("expression_reduction") or {}
    optimized = set(previous["parts"]) if previous.get("files") == identity["files"] else set()
    for name, part in parts.items():
        part["optimized"] = name in optimized
    images = {image["bufferView"] for image in model.doc.get("images", []) if "bufferView" in image}
    return dict(source=identity, token=history._hash(identity), parts=parts, size=len(raw),
                textures=sum(model.doc["bufferViews"][i]["byteLength"] for i in images),
                total=sum(p["triangles"] for p in parts.values()))


def with_roles(model):
    parts = inventory(model)
    nodes = {n["name"]: n for n in model.nodes}
    human = {name: role for role, name in model.groups["skeleton"].get("humanoid", {}).items()}
    for name, part in parts.items():
        surface = _surface_protection(nodes[name], model.groups["material"]["slots/" + name])
        if surface:
            part["protected"] = surface
            if surface == "头发":
                part["eligible"] = False
        part["bones"] = sorted({human[j] for row in model.weights.get(name, [])
                                for j, weight in row if j in human and weight > 0})
    return parts


def checks(parts, rows):
    # Compare with both the master and the last trial, including restored parts.
    touched = [parts[k] for k, r in rows.items() if r["before"] != r["actual"] or r.get("delta")]
    bones = {bone.lower() for p in touched for bone in p["bones"]}
    actions = []
    if "head" in bones or any(p["morph"] for p in touched):
        actions += ["face", "gaze"]
    if any(b in ("head", "neck") for b in bones):
        actions += ["head"]
    if any(word in b for b in bones for word in ("arm", "hand", "shoulder", "chest", "thumb", "index", "little", "middle", "ring")):
        actions += ["raise", "grasp", "hands"]
    if any(b == "hips" or b.endswith(("leg", "foot", "toes")) for b in bones):
        actions += ["squat", "crouch", "run", "pickup"]
    if any(p["physics"] == "swing_skirt" for p in touched):
        actions += ["recover"]
    # Older exporters may omit the physics group even on skirt meshes.
    return actions + ["walk", "drag", "brake", "stop"]


def _names(values, choices):
    if (not isinstance(values, list) or any(not isinstance(k, str) or k not in choices for k in values)
            or len(set(values)) != len(values)):
        raise InvalidInput("请核对分件编号，不能重复或选择范围外的零件。")
    return set(values)


def resolve(snapshot, request):
    """Resolve an immutable brief and a sparse, editable allocation separately."""
    from server.services.reduction import bounded

    if not isinstance(request, dict) or request.keys() - {"token", "brief", "edits", "previous"}:
        raise InvalidInput("请使用当前的整身减面模板。")
    brief = request.get("brief")
    if not isinstance(brief, dict) or brief.keys() - {"mode", "target", "locked", "editable", "focus", "morphs"}:
        raise InvalidInput("请检查预算和可编辑范围。")
    parts, total = snapshot["parts"], snapshot["total"]
    mode, target = brief.get("mode", "exact"), brief.get("target")
    if (mode not in ("exact", "limit", "percent") or type(target) is not int or
            not 0 < target <= (100 if mode == "percent" else total)):
        raise InvalidInput("请指定有效的整数面数或保留百分比。")
    if mode == "percent":
        target = max(1, (target * total + 50) // 100)
    locked = _names(brief.get("locked", []), parts)
    allowed = _names(brief.get("editable", list(parts)), parts)
    morphs = _names(brief.get("morphs", []), allowed - locked)
    if any(not parts[k].get("eligible") for k in morphs):
        raise InvalidInput("请只选择全部形态键可映射到已知 VRM 预设的分件。")
    movable = {k for k in allowed - locked if not parts[k]["protected"]} | morphs
    focus = _names(brief.get("focus", []), parts)
    token = history._hash([snapshot["token"], brief, request.get("previous")])
    if "token" in request and request["token"] != token:
        raise InvalidInput("来源或预算限制已变化，请重新试算。")
    edits = request.get("edits", [])
    if not isinstance(edits, list) or any(not isinstance(r, dict) for r in edits):
        raise InvalidInput("需要提供分件调整列表。")
    _names([r.get("part") for r in edits], movable)
    pins, fixed, notes = {}, {}, {}
    for r in edits:
        k = r["part"]
        if (r.keys() - {"part", "quota", "focus", "pins", "reason"} or type(r.get("focus", False)) is not bool
                or not isinstance(r.get("reason", ""), str) or len(r.get("reason", "")) > 800):
            raise InvalidInput("请只填写配额、重点、保护顶点和原因。")
        if "quota" in r:
            q = r["quota"]
            if type(q) is not int or not 12 <= q <= parts[k]["triangles"]:
                raise InvalidInput("指定配额越界 · " + k)
            fixed[k] = q
        if r.get("focus"):
            focus.add(k)
        ids = r.get("pins", [])
        if (not isinstance(ids, list) or any(type(i) is not int or i < 0 for i in ids)
                or len(ids) != len(set(ids)) or len(ids) > parts[k]["vertices"]):
            raise InvalidInput("请核对保护顶点编号。")
        if ids:
            pins[k] = sorted(ids)
        notes[k] = r.get("reason", "")

    # Interior collapses remove two triangles. Never round a hard quota.
    counts = {k: p["triangles"] for k, p in sorted(parts.items())}
    reserved = {k: n for k, n in counts.items() if k not in movable}
    reserved.update(fixed)
    auto = {k: n for k, n in counts.items() if k not in reserved}
    deficit = sum(auto.values()) + sum(reserved.values()) - target
    if any((counts[k] - q) % 2 for k, q in fixed.items()):
        raise InvalidInput("保护边界时每次移除两面，指定配额与原件奇偶性不同。")
    if mode != "limit" and (deficit < 0 or deficit % 2):
        raise InvalidInput("精确预算与已指定配额或边界保护冲突。")
    pairs = {k: (n - 12) // 2 for k, n in auto.items()}
    remove = (max(0, deficit) + 1) // 2
    def importance(k):
        views = parts[k].get("views", [])
        signal = max((.6 + v["outline"] + .4*v["visible"] + .5*v["bend"] for v in views), default=1)
        return signal * (2.8 if k in focus else 1)

    weights = {k: n ** .9 * importance(k) for k, n in auto.items()}
    retained = bounded(pairs, dict.fromkeys(auto, 0), weights, sum(pairs.values()) - remove)
    budgets = dict(reserved, **{k: n - 2*(pairs[k] - retained[k]) for k, n in auto.items()})
    return dict(token=token, target=target, mode=mode, before=total, planned=sum(budgets.values()),
                budgets=budgets, auto=sorted(auto), fixed=fixed, pins=pins, reasons=notes,
                source=snapshot["source"], brief=brief, edits=edits)


def verify(original, candidate, plan, report):
    parts = inventory(candidate)
    if (parts.keys() != plan["budgets"].keys() or parts.keys() != report.keys()
            or parts.keys() != inventory(original).keys()):
        raise InvalidInput("试减后分件对应关系变化。")
    changed = set()
    for name, row in report.items():
        before = plan["counts"][name]
        n = parts[name]["triangles"]
        if (row["before"] != before or row["actual"] != n or n > before or
                (n < before and name not in plan["auto"] and name not in plan["fixed"])):
            raise InvalidInput("回读与试减报告不符 · " + name)
        if n < before:
            changed.add(name)
    if not changed:
        raise InvalidInput("没有可安全移除的面。")
    if original.bindings != candidate.bindings:
        raise InvalidInput("蒙皮骨架或逆绑定矩阵变化。")
    morphs = changed.intersection(plan["brief"].get("morphs", []))
    allowed = morph_reduction.verify(original, candidate, morphs)
    for group, old in original.groups.items():
        new = candidate.groups[group]
        if old.keys() != new.keys():
            raise InvalidInput("试减前后清单不符 · " + group)
        for key in old:
            if new[key] == old[key]:
                continue
            if group == "expression" and key in allowed:
                continue
            if group in ("expression", "gaze") and allowed:
                signature = morph_reduction.binding_signature
                if signature(old[key], allowed) == signature(new[key], allowed):
                    continue
            if group == "skin" and key in changed:
                continue
            if group == "mesh" and key in changed and old[key]["transform"] == new[key]["transform"]:
                continue
            if group == "material" and key.startswith("slots/") and key[6:] in changed:
                def slot_signature(items):
                    return [(s["material"], sorted(s["uv"])) for s in items]
                if slot_signature(old[key]) == slot_signature(new[key]):
                    continue
            raise InvalidInput(f"试减意外改变 {group} · {key}")
    actual = sum(r["actual"] for r in report.values())
    missed = [k for k, q in plan["fixed"].items() if report[k]["actual"] != q]
    met = actual <= plan["target"] if plan["mode"] == "limit" else actual == plan["target"]
    return dict(actual=actual, difference=actual-plan["target"], missed=missed,
                met=met and not missed, parts=report)


def build(directory, plan, runner):
    import json
    import subprocess
    from server.blender_runner import BLENDER_SCRIPTS
    from server.project_store import _sha256_file

    if runner is None:
        raise InvalidInput("试减需要本机 Blender。")
    files, scratch = directory / "files", directory / "scratch"
    for rel, digest in plan["source"]["files"].items():
        history._check(files / rel, digest)
    original = Model((files / VRM).read_bytes())
    source_parts = with_roles(original)
    plan = dict(plan, counts={k: p["triangles"] for k, p in source_parts.items()})
    requested = plan["brief"].get("morphs", [])
    recipes = {original.nodes[i]["name"]: morph_reduction.samples(morph_reduction.bindings(original, i))
               for i in original.active if original.nodes[i]["name"] in requested}
    (scratch / "request.json").write_text(json.dumps(dict(plan, morphs=recipes)), encoding="utf-8")
    try:
        proc = runner.run(BLENDER_SCRIPTS / "reduce_avatar.py", [str(directory)], factory_startup=True, timeout=900)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InvalidInput("Blender 未完成试减，母版保留。") from exc
    if proc.returncode or not (scratch / "result.json").is_file():
        raise InvalidInput("试减中止，请检查场景、VRM 插件及保护范围。" + (proc.stderr or proc.stdout)[-320:])
    report = json.loads((scratch / "result.json").read_bytes())
    result = verify(original, Model((files / VRM).read_bytes()), plan, report)
    if "prior_counts" in plan:
        for k, row in report.items():
            row["delta"] = row["actual"] - plan["prior_counts"][k]
    digests = {k: _sha256_file(files / k) for k in (BLEND, VRM)}
    return dict(plan=plan, files=digests, checks=checks(source_parts, report), **result)


def observe(root, snapshot, directory):
    import json
    import shutil
    import subprocess
    from server.blender_runner import REPO_ROOT

    node = shutil.which("node")
    if not node:
        return "未安装 Node，按基础面数分配。"
    try:
        proc = subprocess.run([node, str(REPO_ROOT / "server/avatar_views.mjs"),
                               str(root / VRM), str(directory)], capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return "观察超时或不可用，按基础面数分配。"
    if proc.returncode:
        return "当前模型不支持静态采样或 Node 版本过低，按基础面数分配。"
    for row in json.loads((directory / "views.json").read_bytes()):
        part = snapshot["parts"][row.pop("name")]
        part.setdefault("views", []).append(row)
    return ""


def prepare(root, project, request, *, preview):
    import tempfile
    from pathlib import Path

    snapshot = inspect(root, project)
    base = root / "work"
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        directory = Path(tmp)
        warning = observe(root, snapshot, directory)
        snapshot["token"] = history._hash([snapshot["source"], snapshot["parts"]])
        plan = resolve(snapshot, request)
        editable = sorted(set(plan["auto"]) | {k for k, n in plan["fixed"].items()
                                                if n < snapshot["parts"][k]["triangles"]})
        if editable:
            plan["expected"] = expected_changes(editable, snapshot["parts"])
        if source(root, project) != snapshot["source"]:
            raise InvalidInput("观察期间来源变化。")
        if not preview:
            if request.get("token") != plan["token"]:
                raise InvalidInput("请先获取 avatar-plan 模板。")
            return plan
        template = dict(token=plan["token"], brief=plan["brief"], edits=plan["edits"])
        if "previous" in request:
            template["previous"] = request["previous"]
        (directory / "template.json").write_bytes(history._encode(template))
        (directory / "parts.json").write_bytes(history._encode(snapshot["parts"]))
        output = base / ("avatar-plan-" + history._hash([template, snapshot["token"]]))
        if not output.exists():
            directory.rename(output)
        if output.resolve() != output:
            raise InvalidInput("试算文件夹路径异常。")
        history._check(output / "template.json", history._hash(template))
        history._check(output / "parts.json", history._hash(snapshot["parts"]))
        return dict(plan=plan, template=template, directory=str(output), warning=warning,
                    views=[] if warning else ["shape.png", "ids.png"],
                    agent_instruction="查看分件表、原材质与动作，再填 edits。仅试算，未验证实际几何。")


def retry(request, prior, identity):
    last = prior["plan"]
    if last["source"] != identity:
        raise InvalidInput("前稿和当前母版不同，请重新试算。")
    brief = dict(last["brief"], mode="exact", target=prior["actual"])
    # A new trial may add protection or focus, never expand the editable set.
    proposed = request.get("brief", brief)
    if not isinstance(proposed, dict):
        raise InvalidInput("同预算重试需要有效预算。")
    for key in ("locked", "focus"):
        values = proposed.get(key, [])
        if not isinstance(values, list) or not all(k in values for k in brief.get(key, [])):
            raise InvalidInput("同预算重试须保留原有保护与重点。")
        if key in proposed:
            brief[key] = values
    if "morphs" in brief:
        brief["morphs"] = [k for k in brief["morphs"] if k not in brief.get("locked", [])]
    if proposed != brief:
        raise InvalidInput("同预算重试应继承前稿实得面数和用户限制。")
    return dict(request, brief=brief, edits=request.get("edits", last["edits"]))
