# SPDX-License-Identifier: Apache-2.0
"""Trial one supported anatomical transition on an isolated copy. No adoption."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from server.blender_runner import BLENDER_SCRIPTS, REPO_ROOT, BlenderRunner
from server.joint_candidate import render, write
from server.project_store import ProjectStore, _sha256_file
from server.release_service import find_blender_bin
from server.services import poses
from server.services.body_candidate import prepare_trial, require, review_trial, shape_checks, verify_scene_parts
from server.services.rework_diff import compare_blend
from server.services.weight_candidate import model, verify_parts

TIMELINES = {**poses.LAST, **dict.fromkeys(("Thumb", "Index", "Middle", "Ring", "Little"), 120)}


def evidence(folder, manifest, names):
    jobs = manifest["jobs"]
    require(manifest["schema"] == 1 and manifest["fps"] == 60, "快查版本或动作帧率不符")
    require(not manifest["excluded"] and len(jobs) == len(manifest["reports"]) == len(manifest["files"]),
            "动作清单不完整")
    complete = [j for j in jobs if "clip" not in j]
    require(len(complete) == len(TIMELINES) and {j["id"] for j in complete} == TIMELINES.keys()
            and all(j["mode"] == j["id"] and not j["physics"] and j["start"] == 0 and
                    j["end"] == TIMELINES[j["id"]] for j in complete), "未测完全部内置动作")
    versions = [m["sha"] for m in manifest["models"]]
    require(versions == ([manifest["sha"]] if len(versions) == 1 else manifest["sha"]), "载入版本不一致")
    located = set()
    for job, row, item in zip(jobs, manifest["reports"], manifest["files"]):
        name = row["id"]
        path = folder / item["file"]
        require(job["id"] == name and item["file"] == name+".json" and path.parent == folder
                and _sha256_file(path) == item["sha256"], "动作报告摘要不符")
        raw = json.loads(path.read_bytes())
        require(raw["job"] == job and raw["stats"] == row["stats"] and raw["contact"] == row["contact"]
                and [v["sha"] for v in raw["versions"]] == versions
                and [v["shapes"] for v in raw["versions"]] == row["shapes"]
                and all(v["job"] == job and v["tracks"] for v in raw["versions"]), "动作报告与清单不符")
        require(all(s["frames"] == job["end"]-job["start"]+1 and
                    all(t["measured"]+sum(t["missing"].values()) == s["frames"] for t in v["tracks"])
                    for s, v in zip(raw["stats"], raw["versions"])), "帧段覆盖不完整")
        for t in row["focus"]:
            located.add(":".join([name, t["region"], str(t["frame"])]))
    require(set(names) <= located, "没有复查全部目标帧")
    for sheet in manifest["sheets"]:
        path = folder / sheet["image"]
        require(path.parent == folder and sheet["sha"] == versions[sheet["model"]]
                and _sha256_file(path) == sheet["imageSha256"], "复看图版本或摘要不符")


def run(blend, vrm, output, target, watch=(), clip=None, project=None, revision=None, *, seed=None, variant=None):
    require(seed is None or (variant is None and type(seed) is int and seed >= 0), "请选择一个试验起点或一份试稿")
    request = {"seed": seed} if seed is not None else ({"variant": variant} if variant is not None else {})
    trial_args = [flag for key, value in request.items() for flag in ("--" + key, str(value))]
    names = [target, *watch]
    require(all(k and not k.startswith("-") for k in names) and len(set(names)) == len(names), "请指定不同的复查帧")
    require((not project and revision is None) or (project and revision is not None and revision >= 0),
            "项目与版本需要同时指定")
    blend, vrm = blend.resolve(strict=True), vrm.resolve(strict=True)
    require(blend.suffix.lower() == ".blend" and vrm.suffix.lower() == ".vrm", "请指定匹配的 Blend 和 VRM")
    args = [flag for name in watch for flag in ("--focus", name)]
    if project:
        args += ["--project", project, "--expected-revision", str(revision)]
    if clip:
        clip = clip.resolve(strict=True)
        args += ["--clip", str(clip)]
    out = output.absolute()

    def inputs():
        if project:
            poses.execute(ProjectStore(REPO_ROOT / "projects"), project, dict(action="list", expected_revision=revision))
        return dict(blend=_sha256_file(blend), vrm=_sha256_file(vrm), clip=_sha256_file(clip) if clip else None)

    source = inputs()
    out.mkdir(mode=0o700)
    folder = out / "probe"
    probe = render(vrm, folder, "--body", "--try", target, "--no-images", *trial_args, *args)
    evidence(folder, probe, names)
    require(probe["projectRevision"] == revision, "项目版本不符")
    trial = probe["trial"]
    require(inputs() == source and source["vrm"] == probe["sha"] and trial["file"] == "trial.json" and
            _sha256_file(folder / "trial.json") == trial["sha256"], "试验期间输入或试验版本变化")
    data = json.loads((folder / "trial.json").read_bytes())
    require(data["source"] == trial["source"] and data["status"] == trial["status"], "试验来源不一致")
    if data["status"] == "unsupported":
        require(data.get("choice") is None and trial.get("selected") is None, "无法试验时不得返回改动")
    else:
        expected = "candidate" if variant is not None else "review"
        require(data["status"] == expected and data.get("request") == trial.get("request") == request
                and (variant is not None) == (data.get("choice") is not None)
                and trial.get("selected") == variant, "指定试稿与实测回执不符")
    report = dict(schema=1, source=source, target=target, watch=list(watch), projectRevision=revision,
                  status="review" if trial["status"] == "review" else "unsupported", trial=trial, probe=_sha256_file(folder / "manifest.json"),
                  missing=probe["missing"], variants=[{k: v[k] for k in
                      ("id", "field", "parent", "size", "maxStep", "blocked", "reasons") if k in v}
                      for v in data.get("variants", [])])
    if variant is not None and trial["status"] == "candidate":
        original = model(vrm.read_bytes())
        command, changes = prepare_trial(original, data, source["vrm"], target, variant)
        runner = BlenderRunner(find_blender_bin)
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            stage = Path(tmp)
            write(stage / "request.json", command)
            result = runner.run(BLENDER_SCRIPTS / "body_candidate.py", [str(blend), str(stage)], timeout=600)
            if result.returncode:
                (out / "blender.log").write_text(result.stdout+result.stderr, encoding="utf-8")
                raise ValueError("场景试验未完成，请查看本地 blender.log")
            saved = stage / "work/character_vrm_ready.blend"
            preview = stage / "exports/avatar_preview.vrm"
            control = stage / "control.vrm"
            hashes = dict(blend=_sha256_file(saved), vrm=_sha256_file(preview))
            verify_parts(original, model(control.read_bytes()), model(preview.read_bytes()), changes)
            verify_scene_parts(compare_blend([blend, saved], {"skin": list(changes)}, runner), changes)
            report.update(controlSha=_sha256_file(control), parts=list(changes), rows=sum(map(len, changes.values())),
                          originalIssues=dict(original.issues), candidate=hashes)
            control.unlink()
            require(inputs() == source, "回导期间原件变化")
            folder = out / "comparison"
            replay = stage / "shape-replay.json"
            write(replay, [{k: t[k] for k in ("job", "mode", "physics", "region", "frame")}
                           for t in shape_checks(data)])
            comparison = render(vrm, folder, "--body-diff", str(preview), "--focus", target,
                                "--shape-replay", str(replay), *args)
            evidence(folder, comparison, names)
            require(comparison["sheets"], "没有获得复查图")
            check = review_trial(probe, comparison, report, data)
            report.update(status=check["status"], review=check, comparison=_sha256_file(folder / "manifest.json"))
            require(inputs() == source and hashes == dict(blend=_sha256_file(saved), vrm=_sha256_file(preview)),
                    "复查期间版本变化")
            stage.rename(out / "candidate")
    write(out / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description="在独立副本试调单侧肘或胸前，回导并逐帧复查，不接回。")
    parser.add_argument("blend", type=Path)
    parser.add_argument("vrm", type=Path)
    parser.add_argument("new_dir", type=Path)
    parser.add_argument("--target", metavar="MODE:REGION:FRAME", required=True)
    parser.add_argument("--watch", action="append", default=[], metavar="MODE:REGION:FRAME")
    parser.add_argument("--clip", type=Path, help="指定原取景、物理和帧段，见 docs/body-motion.md")
    pick = parser.add_mutually_exclusive_group()
    pick.add_argument("--seed", type=int, help="仅展开这份结构稿的细调对照，不导出")
    pick.add_argument("--variant", metavar="N[:M]", help="仅回导指定结构稿 N 或其细调 N:M，编号从 0 开始")
    parser.add_argument("--project")
    parser.add_argument("--expected-revision", type=int)
    args = parser.parse_args()
    try:
        r = run(args.blend, args.vrm, args.new_dir, args.target, args.watch, args.clip, args.project,
                args.expected_revision, seed=args.seed, variant=args.variant)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    review = r.get("review", {})
    print(json.dumps(dict(status=r["status"], trial=r["trial"]["status"], selected=r["trial"].get("selected"), missing=r["missing"],
                          target=review.get("target"), reasons=review.get("reasons", []),
                          first=review.get("followUp", [])[:5], report=str(args.new_dir / "report.json")),
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
