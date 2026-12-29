# SPDX-License-Identifier: Apache-2.0
"""One isolated weight experiment, with no import, overwrite or adoption path."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from server.blender_runner import BLENDER_SCRIPTS, REPO_ROOT, BlenderRunner
from server.project_store import ProjectStore, _sha256_file
from server.release_service import find_blender_bin
from server.services import poses
from server.services.rework_diff import compare_blend
from server.services.weight_candidate import model, prepare, require, review, verify_models, verify_scene


def write(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, allow_nan=False, indent=2)


def render(vrm, folder, *args):
    subprocess.run(["node", str(REPO_ROOT / "server/rig_views.mjs"), str(vrm), str(folder), *args],
                   check=True, cwd=REPO_ROOT, stdout=subprocess.DEVNULL)
    return json.loads((folder / "manifest.json").read_bytes())


def reports(folder, manifest):
    require(manifest["modes"] and len(manifest["modes"]) == len(manifest["sheets"]), "动作清单不完整")
    for mode, item in zip(manifest["modes"], manifest["sheets"]):
        require(mode in poses.LAST and item["file"] == mode+".json", "无效的动作文件")
        path = folder / item["file"]
        require(_sha256_file(path) == item["sha256"], "动作报告摘要不符")
        data = json.loads(path.read_bytes())
        require(data["mode"] == mode and data["fps"] == manifest["fps"] and data["physics"] is False
                and len(data["cases"]) == len(item["cases"]), "动作报告不一致")
        for row in item["cases"]:
            if "image" in row:
                image = folder / row["image"]
                require(image.parent == folder and _sha256_file(image) == row["imageSha256"], "对照图摘要不符")
        yield data


def experiment(vrm, out, target, sha, limit):
    # Do not accept plans or indices from a previous Studio session.
    m = render(vrm, out, "--weight-trial", "--max-step-pp", str(limit), target)
    require(m["sha"] == sha and len(m["sheets"]) == 1, "试验版本不符")
    data, = reports(out, m)
    c, = data["cases"]
    s = c["structure"]["source"]
    require(c["weightTrial"]["limit"] == limit/100, "试验步长上限不符")
    require(data["sha"] == s["sha"] == sha and data["mode"] == s["mode"]
            and target == ":".join(str(s[k]) for k in ("mode", "side", "zone", "frame")), "试验取景不符")
    return m, c


def compare(vrm, out, preview, probe, c, sha, project, revision, watch):
    plan = c["weightTrial"]["plan"]
    s = plan["source"]
    prefix = ":".join(s[k] for k in ("mode", "side", "zone"))
    focus = {row["frame"] for row in plan["near"] + plan["checks"]}
    args = [prefix+":"+str(f) for f in sorted(focus)] + list(watch)
    if project:
        args += ["--project", project, "--expected-revision", str(revision)]
    m = render(vrm, out, "--joint-diff", str(preview), "--risk-images", *args)
    require(m["sha"] == [probe["sha"], sha] and m["projectRevision"] == revision
            and m["fps"] == probe["fps"] and m["phases"] == [probe["phases"]]*2 and m["physics"] is False
            and all(m["banks"].get(k) == v for k, v in probe["banks"].items()), "对照版本或动作库不符")

    def paired():
        for data in reports(out, m):
            require([r["sha"] for r in data["coverage"]] == m["sha"] and not data["correspondence"]["missing"],
                    "两稿无法逐件对应")
            yield data

    manual = {":".join([mode, q["side"], q["zone"], str(q["frame"])])
              for mode, item in zip(m["modes"], m["sheets"]) for q in item["cases"] if q["manual"]}
    require(set(watch) <= manual, "未覆盖指定复查帧")
    result = review(c, paired())
    result["missing"] = m["missing"]
    result["unlocated"] = [r["id"] for r in m["records"] if not r.get("target")]
    return result


def run(blend, vrm, output, target, project=None, revision=None, limit=2, watch=()):
    require(all(q and not q.startswith("-") for q in watch), "请提供完整的复查部位帧")
    require(.1 <= limit <= 2, "端点步长上限须在 0.1 至 2 个百分点之间")
    require((project is None and revision is None) or (project and revision is not None and revision >= 0),
            "项目与版本需要同时指定")
    blend, vrm = blend.resolve(strict=True), vrm.resolve(strict=True)
    require(blend.suffix.lower() == ".blend" and vrm.suffix.lower() == ".vrm", "请指定匹配的 Blend 和 VRM")
    out = output.absolute()

    def inputs():
        if project:
            poses.execute(ProjectStore(REPO_ROOT / "projects"), project, dict(action="list", expected_revision=revision))
        return dict(blend=_sha256_file(blend), vrm=_sha256_file(vrm))

    source = inputs()
    out.mkdir(mode=0o700)
    probe, c = experiment(vrm, out / "probe", target, source["vrm"], limit)
    plan = c["weightTrial"]["plan"]
    report = dict(schema=1, source=source, target=target, maxStepPp=limit, watch=list(watch),
                  projectRevision=revision, status="noCandidate",
                  plan=plan["status"], reasons=plan["reasons"], direction=plan.get("direction"),
                  checks=plan.get("checks", []), probe=_sha256_file(out / "probe/manifest.json"))
    require(inputs() == source, "试验期间原件变化")
    if plan["status"] == "candidate" and not probe["missing"]:
        original = model(vrm.read_bytes())
        command, edits = prepare(c, original)
        part = command["part"]
        runner = BlenderRunner(find_blender_bin)
        # Keep both files private until the control export, saved scene and
        # exported result agree. Rename at the same depth for relative assets.
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            stage = Path(tmp)
            write(stage / "request.json", command)
            result = runner.run(BLENDER_SCRIPTS / "joint_candidate.py", [str(blend), str(stage)], timeout=600)
            if result.returncode:
                (out / "blender.log").write_text(result.stdout+result.stderr, encoding="utf-8")
                raise ValueError("场景试验未完成，请查看本地 blender.log")
            saved = stage / "work/character_vrm_ready.blend"
            preview = stage / "exports/avatar_preview.vrm"
            control = stage / "control.vrm"
            hashes = dict(blend=_sha256_file(saved), vrm=_sha256_file(preview))
            verify_models(original, model(control.read_bytes()), model(preview.read_bytes()), part, edits)
            verify_scene(compare_blend([blend, saved], {"skin": [part]}, runner), part)
            report.update(controlSha=_sha256_file(control), part=part, vertices=len(edits), candidate=hashes,
                          originalIssues=dict(original.issues))
            control.unlink()
            require(inputs() == source, "回导期间原件变化")
            check = compare(vrm, out / "comparison", preview, probe, c, hashes["vrm"], project, revision, watch)
            hold = [key for key in ("risks", "unresolved", "unlocated", "missing") if check[key]]
            if check["target"]["limitations"]:
                hold.append("target")
            report.update(status="hold" if hold else "reviewRequired", review=check, holdReasons=hold,
                          comparison=_sha256_file(out / "comparison/manifest.json"))
            require(inputs() == source and hashes == dict(blend=_sha256_file(saved), vrm=_sha256_file(preview)),
                    "复查期间版本变化")
            stage.rename(out / "candidate")
    elif probe["missing"]:
        report["missing"] = probe["missing"]
    write(out / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description="按一个关节原点试调独立副本，输出回导证据，永不接回。")
    parser.add_argument("blend", type=Path)
    parser.add_argument("vrm", type=Path)
    parser.add_argument("new_dir", type=Path)
    parser.add_argument("target", metavar="MODE:SIDE:ZONE:FRAME")
    parser.add_argument("--max-step-pp", type=float, default=2, help="端点转移上限，单位为百分点，默认 2")
    parser.add_argument("--watch", action="append", default=[], metavar="MODE:SIDE:ZONE:FRAME",
                        help="导出后再查此帧，可重复指定，不参与试调选点")
    parser.add_argument("--project")
    parser.add_argument("--expected-revision", type=int)
    args = parser.parse_args()
    try:
        r = run(args.blend, args.vrm, args.new_dir, args.target, args.project, args.expected_revision, args.max_step_pp, args.watch)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps(dict(status=r["status"], plan=r["plan"], direction=r["direction"], reasons=r["reasons"],
                          risks=len(r.get("review", {}).get("risks", [])), report=str(args.new_dir / "report.json")),
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
