# SPDX-License-Identifier: Apache-2.0
"""Modeling intent and read-only PR97 camera handoff for a Stage 3 hair task."""
from __future__ import annotations

import json
import math
import shlex

from server.services import InvalidInput, history

METHODS = {"pieces": "拆件重建", "reference": "看图独立建发", "hybrid": "分区混合"}
ZONES = {"front": "刘海与鬓发", "crown": "头顶", "back": "后发", "braid": "编发"}
FORMS = {"auto": "按造型判断", "lock": "立体发束", "sheet": "连续发片", "keep": "保留原件"}
DEFAULTS = dict(front="lock", crown="sheet", back="sheet", braid="auto")
APPROACH = {
    "pieces": "先看完整头型，再拆看原件的分叉、厚度、遮挡与根部。逐件决定保留、修补或重建，装回后协调邻束。",
    "reference": "按图设计，保留头模、五官、饰品锚点及范围外零件。连片时先保护脸并记录切界。"
                 "不可用旧发描形、投射或复用。先在 scratch 另存自检后的独立稿与自评，"
                 "再看原发、候选备注和旧制作记录。对照后有调整另存，续改保留独立稿。",
    "hybrid": "按分区决定每处使用拆件、看图新建或复用。协调发根到发梢的流向、接缝和活动边界。"
              "发片要有横向起伏，编发先定正侧两条投影的弧线。"
}


def prepare(value, parts):
    if not isinstance(value, dict) or set(value) - {"method", "regions", "match", "free", "locked"}:
        raise InvalidInput("头发建模方案格式有误。")
    method = value.get("method")
    if not isinstance(method, str) or method not in METHODS:
        raise InvalidInput("请选择拆件重建、看图独立建发或分区混合。")
    regions = value.get("regions", {})
    if (not isinstance(regions, dict) or (regions and method != "hybrid")
            or any(k not in ZONES or not isinstance(v, str) or v not in FORMS for k, v in regions.items())):
        raise InvalidInput("仅分区混合可指定各区的建模方式，请核对分区和方式。")
    result = dict(method=method, regions={**DEFAULTS, **regions} if method == "hybrid" else {})
    for key in ("match", "free"):
        text = value.get(key, "")
        if not isinstance(text, str) or len(text) > 800:
            raise InvalidInput("尽量接近和可自由设计各限 800 字。")
        result[key] = text.strip()
    locked = value.get("locked", [])
    names = set(parts)
    if (not isinstance(locked, list) or len(locked) > len(parts)
            or any(not isinstance(p, str) or p not in names for p in locked) or len(set(locked)) != len(locked)):
        raise InvalidInput("几何锁需要原头部分件全名（含 head__），请核对名称并去重。")
    result["locked"] = sorted(locked)
    return result


def brief(task, directory, head):
    info = task["hair_rebuild"]
    plan = info.get("design") or prepare({"method": "pieces"}, info["parts"])
    method = plan["method"]
    regions = "、".join(ZONES[k] + " · " + FORMS[v] for k, v in plan["regions"].items())
    parts = "、".join(plan["locked"]) or "未指定，仍须复核保护要求"
    text = [f"建模路线 · {METHODS[method]}。{APPROACH[method]}"]
    if regions:
        text.append(f"仅适用于目标范围内已有或明确要求的区域 · {regions}。没有的部件不要额外添加。")
    if method == "reference" and not info["references"]:
        text.append("项目未找到参考图。先核对本次随附图片，仍缺图时请创作者补充，不自行改走拆件路线。")
    text.extend([
        f"几何锁 · {parts}",
        "尽量接近 · " + (plan["match"] or "按目标与参考判断"),
        "可自由设计 · " + (plan["free"] or "未指定，不扩大修改范围"),
        "必须保留优先，局部任务只处理目标部位。动手前在 scratch 记下目标、要守住的优点、可见证据与推测，"
        "留一个能暴露副作用的角度。",
        "结构优先 · 按 docs/hair-structure.md，先问去掉哪处关系会改变整体造型。"
        "从发源、分缝到层间遮挡和留白，按影响排序，分开标注所见和推测。"
        "先存结构计划，最关键的交界有歧义时在同尺度粗稿上试两种解释。"
        "同机位分层复拍，逐项用局部、邻角或截面核实，再加细发。"
        "若两稿共同漏项，回到主体重排或局部重建。证据不足写未验证，勿套用示例发型。",
        "首稿造型 · 按 docs/hair-form.md 先试最难的主束与邻束。逐束从根、初露、最宽、转折追到梢，"
        "分控路径、宽厚、滚转和脊线，纯椭圆说明依据。"
        "先让主体独立成立，再加有来路的碎发。连续发片与保留件按方案处理。",
        "截面选型 · 先看 docs/hair-sections.md 受光对照，按视觉作用选。宽主面试 fan，偏脊试 offset，"
        "尖叶分梢试 dart，细菱试 slim，极细挑丝试 fine。先关切角。宽面折光生硬再比较 transition=True，"
        "dart 看受光，slim 和 fine 默认不切。preserve_size=True 仅恢复切角前的局部宽厚，仍须复查面积、脊线与间隙。"
        "可用 blender/hair_modeling.py 的 strand('Arch', guide, profile='offset', levels=0) 放样，"
        "profile 也可传自定义点列。smooth_passes 控制纵向平滑。"
        "有疑问时同路径换截面看两侧光，再装回邻束。将选择和证据记在自评 sectionChoices。"
        "两边各有约束时试 strand_from_edges，"
        "双尖可比较 fork_from_edges 共干与独立叠层。保留粗稿与自检后首稿。",
        "已有可用的满意稿时，试改前按 docs/hair-review.md 用 node server/hair_review.mjs start 留底。"
        "先匿名看整头，记录初判与换边复判，再查局部、读数和版本。独立首稿完成前只比自己的内部稿。",
        "按 docs/hair-flow.md 留存放样截面，用 node server/hair_flow.mjs 复查可疑转折与换边。"
        "核对邻角，说明接触或造型依据后决定保留或试改。",
        "按 docs/model-observation.md 分色拆看，复拍正面、两侧、后脑及仰视。"
        "先改观察方案中的机位、同名点、选件与测线，再出图。看左右边界和遮挡，恢复完整造型复核。"
        "用预留角度核对目标和退步，主形受损时先回到满意稿。说明取舍、未验证项和动态风险。"
    ])
    scratch = directory / "scratch"
    index = len(task["feedback"]) + 1
    inputs = [directory / "files" / head]
    if method != "reference":
        inputs.insert(0, directory.parents[1] / head)
    refs = [directory.parents[1] / rel for rel in info["references"]
            if rel.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
    inputs += refs
    intent = scratch / f"intent-{index}.json"
    structure = scratch / f"structure-{index}"
    record = structure / "record.json"
    sample = scratch / f"blockout-{index}.glb"
    tool = ["node", "server/hair_structure.mjs"]
    text.extend([
        "放样预算 · 按 docs/hair-budget.md 判断该改纵向采样、横截面还是遮挡。用 python3 -m blender.hair_budget "
        "核对切角收缩。用 --size 全宽 全厚 传入实际尺寸，局部轴宽厚查补偿，chord 对照完整截面的连续性读数。"
        "使用 strand 时先写预算清单，显式填实际 levels，计入保留件，按本次目标分配。"
        "没有指定上限时只报成本。切角增面要能指出同机位的实际改善。",
        shlex.join(["python3", "-m", "blender.hair_budget", str(scratch / f"budget-{index}.json")]),
        "结构检查 · 先写 intent，再仅用允许的参考图留底。无图按可用证据记录。已有留档请续用或换新编号。",
        shlex.join(map(str, [*tool, "plan", intent, structure, *refs])),
        "整组审视 · 两次都先 init，核对图元、填写分层和机位。budget.parts 选同一预算范围的图元，"
        "有预估则填 budget.planned，再 run。先看无标记 group-*.png，"
        "独立写计划外发现，再看透底提示和拆层。另存 assessment.json，填 group 和逐项证据。"
        "查跨束明暗、主次、发根覆盖、梢端来源和受光体量，修后回原机位与邻角。"
        "对照 budget.actual 与预计三角面数，说明差额和取舍。无法独立计数时写未验证。"
    ])
    for label, model, instruction in [
        ("layers", sample, "粗稿 · 先导出不含被隔离旧发的完整低密度头模。主体成立后再加细发。"),
        ("fitted", directory / "files" / head,
         "首稿 · 仅在副本已换成本轮新稿后使用。重新读导出的完整头模，沿用原问题。换稿另编号复拍。"),
    ]:
        shots = scratch / f"{label}-{index}"
        layers = shots.with_suffix(".json")
        text.extend([instruction,
                     f"(set -C; {shlex.join(map(str, [*tool, 'init', record, model]))} > {shlex.quote(str(layers))})",
                     shlex.join(map(str, [*tool, "run", record, layers, shots, model]))])
    text.append("盲评时把 review-fields.json 的 structures 与 qualityReview 一起加入计划，诊断图留到两票后。")
    files = shlex.join([str(p) for p in inputs])
    recipe = shlex.quote(str(scratch / f"views-{index}.json"))
    folder = shlex.quote(str(scratch / f"hair-check-{index}"))
    text.extend(["在仓库根目录对本轮最后导出的 GLB 复拍。手调前留存方案，已有输出先另存，切勿覆盖。",
                 f"(set -C; node server/observe.mjs hair {files} > {recipe})",
                 f"node server/observe.mjs run {recipe} {folder} {files}"])
    return "\n".join(text) + "\n"


def _camera(c):
    # Same bounds and UTF-16 title limit as comparison_core.readViews.
    return (isinstance(c, list) and len(c) == 7
            and isinstance(c[0], str) and c[0].strip() and len(c[0].encode("utf-16-le")) <= 56
            and all(type(x) in (int, float) and abs(x) <= 1e5 and math.isfinite(x) for x in c[1:])
            and c[4] >= .00001 and abs(c[5]) <= 360 and abs(c[6]) <= 89)


def observation(task, directory, original, candidate):
    """An optional local report supplies cameras, never approval or a file to register."""
    index = len(task["feedback"]) + 1
    kind = "face" if "face_topology" in task else "hair"
    rel = f"scratch/{kind}-check-{index}/report.json"
    try:
        path = history._path(directory, rel)
        if not path.exists():
            return dict(status="missing")
        if path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError
        data = json.loads(path.read_bytes())
        sources = data["sources"]
        refs = (task.get("face_topology") or task["hair_rebuild"])["references"].values()
        if (data["version"] != 1 or data["projection"] != "orthographic" or not isinstance(sources, list)
                or any(s["type"] not in ("model", "image") for s in sources)):
            raise ValueError
        models = [s["sha256"] for s in sources if s["type"] == "model"]
        if (models not in ([candidate], [original, candidate])
                or any(s["sha256"] not in refs for s in sources if s["type"] == "image")):
            return dict(status="stale")
        views, results = data["views"], data["results"]
        cameras = [v["camera"] for v in views]
        if (not isinstance(views, list) or not isinstance(results, list)
                or not 1 <= len(cameras) <= 16 or len(cameras) != len(results)
                or any(not _camera(c) or c[0] != r["name"] or not isinstance(r["readings"], list)
                       or len(r["readings"]) != len(models) or any(not isinstance(m, dict) for m in r["readings"])
                       for c, r in zip(cameras, results))):
            raise ValueError
        return dict(status="current", cameras=cameras)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, InvalidInput):
        return dict(status="invalid")
