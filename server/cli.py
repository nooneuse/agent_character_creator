# SPDX-License-Identifier: Apache-2.0
"""CLI entrypoint for Local Core project state and provider task ledger."""

from __future__ import annotations

import argparse
import base64
import json
import time
from functools import partial
from pathlib import Path
from typing import Any, Dict, List, Tuple

from server.project_access import project_access
from server.project_store import ProjectStore, RevisionConflictError
from server.providers.tokenhub import TokenHubClient
from server.providers.tripo_v3 import TripoV3Client
from server.blender_runner import BlenderRunner
from server.release_service import find_blender_bin, run_release_export
from server.services import BlenderStepError, InvalidInput, StaleRevision, candidate_checks, expression_art, history, impact, notebook, parts, poses, review_policy, rework, rigging, skirt_weights, texture_check
from server.services.pricing import lookup_enabled
from server.services.approvals import check_direct, check_job
from server.services import permissions
from server.settings_store import SettingsStore
from server.services.jobs import ProviderJobs, download_to_slot


DEFAULT_PROJECTS_ROOT = str(Path(__file__).resolve().parent.parent / "projects")


def _print_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_project_create(store: ProjectStore, args: argparse.Namespace) -> None:
    res = store.create_project(args.id, name=args.name, default_provider=args.provider)
    _print_json(res)


def cmd_project_list(store: ProjectStore, _args: argparse.Namespace) -> None:
    _print_json(store.list_projects())


def cmd_project_get(store: ProjectStore, args: argparse.Namespace) -> None:
    _print_json(store.get_project(args.id))


def cmd_asset_register(store: ProjectStore, args: argparse.Namespace) -> None:
    meta = json.loads(args.meta) if args.meta else {}
    res = store.register_asset(
        args.id,
        args.slot,
        args.file,
        source_meta=meta,
        expected_revision=args.expected_revision,
    )
    _print_json({"id": res["id"], "revision": res["revision"], "slot": args.slot, "asset": res["assets"][args.slot]})


def _provider_jobs(store: ProjectStore) -> ProviderJobs:
    return ProviderJobs(store, tokenhub=TokenHubClient, tripo=TripoV3Client)


def cmd_job_submit(store: ProjectStore, args: argparse.Namespace) -> None:
    project = store.get_project(args.id)
    params: Dict[str, Any] = json.loads(args.params) if args.params else {}
    if args.expected_revision is not None and args.expected_revision != project["revision"]:
        raise SystemExit(
            f"Revision conflict: expected {args.expected_revision}, current is {project['revision']}"
        )

    preview = {
        "confirmed": False,
        "project_id": args.id,
        "input_revision": project["revision"],
        "stage": args.stage,
        "provider": args.provider,
        "model": args.model,
        "params": params,
    }
    if not args.confirmed:
        preview["agent_price_lookup"] = lookup_enabled(SettingsStore())
        _print_json(preview)
        return

    try:
        check_job(store.project_dir(args.id), args.stage, args.provider, args.model, params)
    except InvalidInput as exc:
        raise SystemExit(str(exc)) from exc
    request_params = params
    if args.provider in ("tripo_cn", "tripo_global") and (
        args.stage in ("candidates", "generation", "segment", "texture", "rig")
    ):
        request_params = dict(params)
        if args.stage in ("candidates", "generation") or args.model:
            request_params.setdefault("model", args.model)
    jobs = _provider_jobs(store)
    job, resp = jobs.submit_confirmed(
        project, args.stage, args.provider, args.model, params,
        partial(jobs.submit_task, args.provider, args.stage, args.model, request_params),
        missing_id="Provider response missing task id: {response}",
    )
    _print_json({"confirmed": True, "job": job, "raw_response": resp})


def _sync_single_job(store: ProjectStore, project_id: str, job_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    project = store.get_project(project_id)
    if job_id not in project["jobs"]:
        raise SystemExit(f"Job {job_id!r} not found")
    remote = _provider_jobs(store).query_job(project["jobs"][job_id])
    updated = store.update_job(
        project_id, job_id, status=remote.status, output=remote.output, expected_revision=project["revision"],
    )
    return updated, remote.response


def cmd_job_sync(store: ProjectStore, args: argparse.Namespace) -> None:
    updated, resp = _sync_single_job(store, args.id, args.job_id)
    _print_json({"job": updated, "raw_response": resp})


def cmd_file_upload(store: ProjectStore, args: argparse.Namespace) -> None:
    del store  # unused
    region = "global" if args.provider == "tripo_global" else "cn"
    token = TripoV3Client(region=region).upload_file(args.file)
    _print_json({"provider": args.provider, "file": args.file, "file_token": token})


def cmd_job_wait_download(store: ProjectStore, args: argparse.Namespace) -> None:
    targets: List[Tuple[str, str]] = []
    if args.job_id and args.slot:
        targets.append((args.job_id, args.slot))
    for item in args.target:
        if ":" not in item:
            raise SystemExit(f"Invalid --target {item!r}; expected JOB_ID:SLOT")
        jid, slot = item.split(":", 1)
        targets.append((jid, slot))
    if not targets:
        raise SystemExit("Provide --job-id and --slot, or one or more --target JOB_ID:SLOT")

    terminal_fail = {"failed", "cancelled", "expired", "unknown_error", "banned"}
    deadline = time.time() + args.timeout_seconds
    pending = dict(targets)
    results: Dict[str, Any] = {}

    while pending:
        for job_id in list(pending.keys()):
            slot = pending[job_id]
            updated, _resp = _sync_single_job(store, args.id, job_id)
            st = updated["status"].lower()
            if st == "success":
                results[job_id] = download_to_slot(_provider_jobs(store), args.id, updated, slot)
                del pending[job_id]
            elif st in terminal_fail:
                results[job_id] = {"job_id": job_id, "status": st, "output": updated.get("output")}
                del pending[job_id]
        if not pending:
            break
        if time.time() >= deadline:
            raise TimeoutError(f"Timed out waiting for jobs: {list(pending.keys())}")
        time.sleep(args.poll_seconds)

    _print_json({"project_id": args.id, "results": results})
    for info in results.values():
        if info.get("status", "").lower() != "success":
            raise SystemExit(1)


def cmd_candidate_select(store: ProjectStore, args: argparse.Namespace) -> None:
    selections: Dict[str, str] = {}
    if args.head:
        selections["head"] = args.head
    if args.body:
        selections["body"] = args.body
    res = store.select_candidates(args.id, selections, expected_revision=args.expected_revision)
    _print_json({"id": res["id"], "revision": res["revision"], "stage": res["stage"], "selected": res["selected"]})


def cmd_groups_set(store: ProjectStore, args: argparse.Namespace) -> None:
    data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    res = store.set_groups(
        args.id,
        texture_groups=data.get("texture_groups") or {},
        physics_groups=data.get("physics_groups") or {},
        expected_revision=args.expected_revision,
        part_nudges=data.get("part_nudges"),
        rig_groups=data.get("rig_groups"),
        material_groups=data.get("material_groups") if isinstance(data.get("material_groups"), dict) else None,
    )
    _print_json({"id": res["id"], "revision": res["revision"], "groups": res["groups"]})


def cmd_inspect_mesh(store: ProjectStore, args: argparse.Namespace) -> None:
    try:
        inspect = parts.compare_parts if args.command == "compare-parts" else candidate_checks.inspect_candidate
        result = inspect(
            store, args.id, vars(args), BlenderRunner(lambda: find_blender_bin(args.blender)),
        )
    except BlenderStepError as exc:
        raise SystemExit(f"{exc}\n{exc.detail or ''}") from exc
    except (InvalidInput, StaleRevision) as exc:
        raise SystemExit(str(exc)) from exc
    _print_json(result)


def cmd_segment_candidate(store: ProjectStore, args: argparse.Namespace) -> None:
    body = vars(args).copy()
    if args.confirmed:
        if not args.preflight:
            raise SystemExit("Use --preflight with the saved dry-run JSON before submitting.")
        preview = json.loads(Path(args.preflight).read_text(encoding="utf-8"))
        if (not preview.get("dry_run") or preview.get("revision") != args.expected_revision
                or preview.get("project_id") != args.id or preview.get("role") != args.role
                or preview.get("provider") != args.provider or not preview.get("input_check")):
            raise SystemExit("Preflight does not match this project, revision, role or provider.")
        body["expected_input"] = preview["input_check"]
    try:
        root = store.project_dir(args.id)
        if args.confirmed and permissions.managed(root, "groups"):
            options = {k: v for k, v in body.items() if k in permissions.OPTIONS["segment"]}
            result = permissions.local(store, args.id, dict(action="run", stage="groups", operation="segment",
                provider=args.provider, target=args.role, expected_revision=args.expected_revision,
                confirmed=True, options=options))
            _print_json(result)
            return
        with project_access(store, args.id):
            if args.confirmed:
                check_direct(root, "groups")
            _print_json(parts.segment_parts(ProviderJobs(store, SettingsStore()), args.id, body))
    except (InvalidInput, StaleRevision) as exc:
        raise SystemExit(str(exc)) from exc


def cmd_inspect_texture(store: ProjectStore, args: argparse.Namespace) -> None:
    if args.out and args.out.exists():
        raise SystemExit("请选择新的输出目录，保留已有检查结果。")
    try:
        report = texture_check.inspect_texture(
            store, args.id, vars(args), BlenderRunner(lambda: find_blender_bin(args.blender)),
        )
    except BlenderStepError as exc:
        raise SystemExit(f"{exc}\n{exc.detail or ''}") from exc
    except (InvalidInput, StaleRevision) as exc:
        raise SystemExit(str(exc)) from exc
    if args.out:
        args.out.mkdir(parents=True)
    for key in ("atlas", "atlas-ids"):
        image = report.get("uv", {}).pop(key, None)
        if args.out and image:
            (args.out / f"{key}.png").write_bytes(base64.b64decode(image))
            report["uv"][key] = f"{key}.png"
    for side, view in report["views"].items():
        images = view.pop("images")
        if args.out:
            view["images"] = {}
            for kind, data in images.items():
                name = f"{side}-{kind}.png"
                (args.out / name).write_bytes(base64.b64decode(data))
                view["images"][kind] = name
    if args.out:
        (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _print_json(report)


def cmd_inspect_skirt(store: ProjectStore, args: argparse.Namespace) -> None:
    try:
        result = skirt_weights.inspect_skirt(store, args.id, vars(args))
    except (InvalidInput, StaleRevision) as exc:
        raise SystemExit(str(exc)) from exc
    _print_json({"report": result["report"], "candidates": result["candidates"]})


def cmd_inspect_rig(store: ProjectStore, args: argparse.Namespace) -> None:
    body = {"expected_revision": args.expected_revision}
    if args.corrections:
        body["corrections"] = json.loads(Path(args.corrections).read_text(encoding="utf-8"))
    if args.enabled is not None:
        body["enabled"] = args.enabled
    try:
        result = rigging.inspect_rig(store, args.id, body, BlenderRunner(lambda: find_blender_bin(args.blender)))
    except BlenderStepError as exc:
        raise SystemExit(f"{exc}\n{exc.detail or ''}") from exc
    _print_json(result.fields)


def cmd_export_release(store: ProjectStore, args: argparse.Namespace) -> None:
    if args.meta_file:
        raw_meta = json.loads(Path(args.meta_file).read_text(encoding="utf-8"))
    elif args.meta:
        raw_meta = json.loads(args.meta)
    else:
        raise SystemExit("Provide --meta-file JSON_PATH or --meta JSON_STRING")
    if args.geometry is not None:
        raw_meta["geometry"] = args.geometry
    if args.texture_compression:
        try:
            raw_meta["texture_compression"] = json.loads(args.texture_compression)
        except json.JSONDecodeError as exc:
            raise SystemExit("--texture-compression 需要 JSON 对象") from exc
    body = dict(raw_meta, expected_revision=args.expected_revision)
    if args.impact_token:
        body["impact_token"] = args.impact_token
    try:
        _print_json(impact.run(store, args.id, body, "export-release", lambda: run_release_export(
            store, args.id, raw_meta, expected_revision=args.expected_revision, blender_bin=args.blender or None)))
    except InvalidInput as exc:
        _print_json({"error": str(exc), **exc.fields})
        raise SystemExit(1) from exc
    except (RevisionConflictError, FileNotFoundError) as exc:
        raise SystemExit(str(exc)) from exc


def cmd_poses(store: ProjectStore, args: argparse.Namespace) -> None:
    try:
        _print_json(poses.execute(store, args.id, vars(args)))
    except (InvalidInput, RevisionConflictError, FileNotFoundError) as exc:
        raise SystemExit(str(exc)) from exc


def cmd_expression_art(store: ProjectStore, args: argparse.Namespace) -> None:
    try:
        _print_json(expression_art.execute(store, args.id, vars(args)))
    except (ValueError, RevisionConflictError, StaleRevision, OSError) as exc:
        raise SystemExit(str(exc)) from exc


def cmd_notebook(store: ProjectStore, args: argparse.Namespace) -> None:
    try:
        _print_json(notebook.execute(store, args.id, vars(args)))
    except (InvalidInput, RevisionConflictError, FileNotFoundError) as exc:
        raise SystemExit(str(exc)) from exc


def cmd_review(store: ProjectStore, args: argparse.Namespace) -> None:
    try:
        _print_json(review_policy.execute(store, args.id, vars(args)))
    except (InvalidInput, RevisionConflictError, FileNotFoundError) as exc:
        raise SystemExit(str(exc)) from exc


def cmd_rework(store: ProjectStore, args: argparse.Namespace) -> None:
    try:
        runner = BlenderRunner(lambda: find_blender_bin(None)) if args.action in ("reduce", "avatar-reduce", "expression-reduce") else None
        _print_json(rework.execute(store, args.id, vars(args), runner))
    except (InvalidInput, RevisionConflictError, FileNotFoundError) as exc:
        raise SystemExit(str(exc)) from exc


def cmd_impact(store: ProjectStore, args: argparse.Namespace) -> None:
    try:
        _print_json(impact.execute(store, args.id, vars(args)))
    except (InvalidInput, RevisionConflictError, FileNotFoundError) as exc:
        raise SystemExit(str(exc)) from exc


def cmd_history(store: ProjectStore, args: argparse.Namespace) -> None:
    try:
        _print_json(history.execute(store, args.id, vars(args)))
    except (InvalidInput, RevisionConflictError, FileNotFoundError) as exc:
        raise SystemExit(str(exc)) from exc


def cmd_approvals(store, args):
    try:
        if not isinstance(args.data, dict) or set(args.data) & {"action", "expected_revision", "id"}:
            raise InvalidInput("请用独立参数指定项目、操作与版本。")
        _print_json(permissions.local(store, args.id, dict(args.data, action=args.action,
                                                          expected_revision=args.expected_revision)))
    except (ValueError, RevisionConflictError, FileNotFoundError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Agent Character Creator Local Core CLI")
    parser.add_argument("--projects-root", default=DEFAULT_PROJECTS_ROOT, help="Projects root directory")
    sub = parser.add_subparsers(dest="command", required=True)

    auth = sub.add_parser("approvals", help="Conversation authorization, usage and task submission")
    auth.add_argument("action", choices=sorted(permissions.ACTIONS))
    auth.add_argument("--id", required=True)
    auth.add_argument("--expected-revision", type=int, required=True)
    auth.add_argument("--data", type=json.loads, default={})
    auth.set_defaults(func=cmd_approvals)

    p_create = sub.add_parser("project-create")
    p_create.add_argument("--id", required=True)
    p_create.add_argument("--name", default="")
    p_create.add_argument("--provider", default="tokenhub")
    p_create.set_defaults(func=cmd_project_create)

    p_list = sub.add_parser("project-list")
    p_list.set_defaults(func=cmd_project_list)

    p_get = sub.add_parser("project-get")
    p_get.add_argument("--id", required=True)
    p_get.set_defaults(func=cmd_project_get)

    p_poses = sub.add_parser("poses", help="Local pose references and repair observations")
    p_poses.add_argument("action", choices=poses.ACTIONS)
    p_poses.add_argument("--id", required=True)
    p_poses.add_argument("--expected-revision", type=int, required=True)
    p_poses.add_argument("--data", type=json.loads, default={})
    p_poses.set_defaults(func=cmd_poses)

    art = sub.add_parser("expression-art", help="Local expression artwork, creator decisions and comparison sheets")
    art.add_argument("action", choices=expression_art.ACTIONS)
    art.add_argument("--id", required=True)
    art.add_argument("--expected-revision", required=True, type=int)
    art.add_argument("--items", type=json.loads, help="JSON object keyed by expression")
    art.add_argument("--decision", help="Creator's explicit selection")
    art.add_argument("--impact-token")
    art.add_argument("--spec", help="Comparison input JSON file")
    art.add_argument("--out", help="New output directory")
    art.set_defaults(func=cmd_expression_art)

    p_notebook = sub.add_parser("notebook", help="Stage handoffs and accepted production history")
    p_notebook.add_argument("action", choices=notebook.ACTIONS)
    p_notebook.add_argument("--id", required=True)
    p_notebook.add_argument("--expected-revision", type=int, required=True)
    p_notebook.add_argument("--stage", choices=notebook.DEFAULTS)
    p_notebook.add_argument("--note", type=json.loads)
    p_notebook.add_argument("--entry")
    p_notebook.set_defaults(func=cmd_notebook)

    policy = sub.add_parser("review", help="Project review preferences, read-only tasks and status")
    policy.add_argument("action", choices=review_policy.ACTIONS)
    policy.add_argument("--id", required=True)
    policy.add_argument("--expected-revision", type=int, required=True)
    policy.add_argument("--mode", choices=review_policy.MODES)
    policy.add_argument("--rig-mode", choices=review_policy.MODES, default=argparse.SUPPRESS)
    policy.add_argument("--preference-version", type=int)
    policy.add_argument("--task", choices=review_policy.CHECKS)
    policy.add_argument("--key")
    policy.add_argument("--new-group", action="store_true", help="Start a separate read-only review group")
    policy.add_argument("--workspace")
    policy.add_argument("--review-mode", choices=review_policy.MODES, default=argparse.SUPPRESS)
    policy.set_defaults(func=cmd_review)

    p_rework = sub.add_parser("rework", help="Isolated edits and reviewed promotion")
    p_rework.add_argument("action", choices=rework.ACTIONS)
    p_rework.add_argument("--id", required=True)
    p_rework.add_argument("--expected-revision", type=int, required=True)
    p_rework.add_argument("--review-mode", choices=review_policy.MODES, default=argparse.SUPPRESS)
    p_rework.add_argument("--stage", choices=rework.STAGES)
    p_rework.add_argument("--rig-art-extra-limit", type=int, default=argparse.SUPPRESS,
                          help="Maximum optional motion references for rig creation or continuation")
    p_rework.add_argument("--path", dest="paths", action="append", help="Repeat for each editable relative path")
    for name in ("goal", "preserve", "workspace", "token", "feedback"):
        p_rework.add_argument("--" + name)
    p_rework.add_argument("--face-reduction", type=json.loads, default=argparse.SUPPRESS)
    p_rework.add_argument("--avatar", type=json.loads, default=argparse.SUPPRESS)
    p_rework.add_argument("--reduction", type=json.loads, default=argparse.SUPPRESS)
    p_rework.add_argument("--face-topology", type=json.loads, default=argparse.SUPPRESS)
    p_rework.add_argument("--hair-design", type=json.loads, default=argparse.SUPPRESS)
    p_rework.add_argument("--hair-rebuild", choices=("whole", "local"), default=argparse.SUPPRESS)
    p_rework.add_argument("--note", type=json.loads, default=argparse.SUPPRESS)
    p_rework.add_argument("--expected", type=json.loads, default=argparse.SUPPRESS, help="Expected changes by category at creation")
    p_rework.add_argument("--blend", action="store_true", help="Inspect trusted .blend pairs in a separate Blender process")
    p_rework.set_defaults(func=cmd_rework)

    p_impact = sub.add_parser("impact", help="Check dependencies or preview a local build")
    p_impact.add_argument("action", choices=("status", "preview", "protect", "review"))
    p_impact.add_argument("--id", required=True)
    p_impact.add_argument("--expected-revision", type=int, required=True)
    p_impact.add_argument("--operation", choices=impact.OPERATIONS)
    p_impact.add_argument("--options", type=json.loads, default={})
    p_impact.add_argument("--step", choices=impact.STEPS)
    p_impact.add_argument("--stage", choices=history.STAGES)
    p_impact.add_argument("--token")
    p_impact.set_defaults(func=cmd_impact)

    p_history = sub.add_parser("history", help="Stage checkpoints and previewed restores")
    p_history.add_argument("action", choices=("list", "save", "compare", "restore"))
    p_history.add_argument("--id", required=True)
    p_history.add_argument("--stage", choices=history.STAGES, required=True)
    p_history.add_argument("--expected-revision", type=int, required=True)
    p_history.add_argument("--note", default="")
    p_history.add_argument("--snapshot")
    p_history.add_argument("--token", help="Token from history compare, required for restore")
    p_history.set_defaults(func=cmd_history)

    p_reg = sub.add_parser("asset-register")
    p_reg.add_argument("--id", required=True)
    p_reg.add_argument("--slot", required=True)
    p_reg.add_argument("--file", required=True)
    p_reg.add_argument("--meta", default="")
    p_reg.add_argument("--expected-revision", type=int, default=None)
    p_reg.set_defaults(func=cmd_asset_register)

    p_up = sub.add_parser("file-upload")
    p_up.add_argument("--provider", default="tripo_cn", choices=("tripo_cn", "tripo_global"))
    p_up.add_argument("--file", required=True)
    p_up.set_defaults(func=cmd_file_upload)

    p_sub = sub.add_parser("job-submit")
    p_sub.add_argument("--id", required=True)
    p_sub.add_argument("--stage", required=True)
    p_sub.add_argument("--provider", required=True)
    p_sub.add_argument("--model", default="tripo-3d-p2")
    p_sub.add_argument("--params", default="{}")
    p_sub.add_argument("--expected-revision", type=int, default=None)
    p_sub.add_argument("--confirmed", action="store_true")
    p_sub.set_defaults(func=cmd_job_submit)

    p_sync = sub.add_parser("job-sync")
    p_sync.add_argument("--id", required=True)
    p_sync.add_argument("--job-id", required=True)
    p_sync.set_defaults(func=cmd_job_sync)

    p_wait = sub.add_parser("job-wait-download")
    p_wait.add_argument("--id", required=True)
    p_wait.add_argument("--job-id", default="")
    p_wait.add_argument("--slot", default="")
    p_wait.add_argument("--target", action="append", default=[], help="Repeatable JOB_ID:SLOT")
    p_wait.add_argument("--poll-seconds", type=int, default=8)
    p_wait.add_argument("--timeout-seconds", type=int, default=420)
    p_wait.set_defaults(func=cmd_job_wait_download)

    p_sel = sub.add_parser("candidate-select")
    p_sel.add_argument("--id", required=True)
    p_sel.add_argument("--head", default="")
    p_sel.add_argument("--body", default="")
    p_sel.add_argument("--expected-revision", type=int, default=None)
    p_sel.set_defaults(func=cmd_candidate_select)

    p_grp = sub.add_parser("groups-set")
    p_grp.add_argument("--id", required=True)
    p_grp.add_argument("--file", required=True)
    p_grp.add_argument("--expected-revision", type=int, default=None)
    p_grp.set_defaults(func=cmd_groups_set)

    p_check = sub.add_parser("inspect-candidate")
    p_check.add_argument("--id", required=True)
    p_check.add_argument("--expected-revision", type=int, required=True)
    p_check.add_argument("--slot", required=True)
    p_check.add_argument("--blender")
    p_check.add_argument("--copy", choices=("triangulated", "joined", "single"))
    p_check.set_defaults(func=cmd_inspect_mesh)

    p_compare = sub.add_parser("compare-parts", help="Compare selected geometry with the current split")
    p_compare.add_argument("--id", required=True)
    p_compare.add_argument("--expected-revision", type=int, required=True)
    p_compare.add_argument("--role", choices=("head", "body"), required=True)
    p_compare.add_argument("--blender")
    p_compare.set_defaults(func=cmd_inspect_mesh)

    p_segment = sub.add_parser("segment-candidate")
    p_segment.add_argument("--id", required=True)
    p_segment.add_argument("--expected-revision", type=int, required=True)
    p_segment.add_argument("--role", choices=("head", "body"), required=True)
    p_segment.add_argument("--provider", required=True)
    p_segment.add_argument("--input-mode", choices=("auto", "task_id", "upload_file"), default="auto")
    p_segment.add_argument("--copy-id")
    p_segment.add_argument("--preflight")
    p_segment.add_argument("--confirmed", action="store_true")
    p_segment.set_defaults(func=cmd_segment_candidate)

    p_texture = sub.add_parser("inspect-texture", help="Check Stage 4 reference alignment and visible parts")
    p_texture.add_argument("--id", required=True)
    p_texture.add_argument("--expected-revision", type=int, required=True)
    p_texture.add_argument("--group", required=True)
    p_texture.add_argument("--out", type=Path, help="New directory for comparison PNGs and report.json")
    p_texture.add_argument("--uv-source", choices=("model", "uv", "texture"),
                           help="Also inspect surface allocation, unwrapped UVs or returned textures")
    p_texture.add_argument("--blender")
    p_texture.set_defaults(func=cmd_inspect_texture)

    p_skirt = sub.add_parser("inspect-skirt")
    p_skirt.add_argument("--id", required=True)
    p_skirt.add_argument("--expected-revision", required=True, type=int)
    p_skirt.add_argument("--node", type=int, help="Additionally inspect a skinned mesh node by VRM node index")
    p_skirt.set_defaults(func=cmd_inspect_skirt)

    p_inspect = sub.add_parser("inspect-rig")
    p_inspect.add_argument("--id", required=True)
    p_inspect.add_argument("--expected-revision", type=int, required=True)
    p_inspect.add_argument("--blender")
    change = p_inspect.add_mutually_exclusive_group()
    change.add_argument("--corrections", help="Validate and save a complete replacement correction file")
    change.add_argument("--disable", dest="enabled", action="store_false", default=None)
    change.add_argument("--enable", dest="enabled", action="store_true", default=None)
    p_inspect.set_defaults(func=cmd_inspect_rig)

    p_rel = sub.add_parser("export-release")
    p_rel.add_argument("--id", required=True)
    p_rel.add_argument("--meta-file", default="")
    p_rel.add_argument("--meta", default="")
    p_rel.add_argument("--blender", default="")
    p_rel.add_argument("--expected-revision", type=int, required=True)
    p_rel.add_argument("--impact-token")
    p_rel.add_argument("--geometry", help="已达标整身候选的完整工作区 ID，省略使用母版")
    p_rel.add_argument("--texture-compression", help='JSON profile, e.g. {"mode":"lossless"}')
    p_rel.set_defaults(func=cmd_export_release)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    store = ProjectStore(args.projects_root)
    project_id = None if args.func in (cmd_expression_art, cmd_approvals, cmd_segment_candidate, cmd_history, cmd_impact, cmd_notebook, cmd_poses, cmd_review, cmd_rework, cmd_export_release) else getattr(args, "id", None)
    with project_access(store, project_id):
        args.func(store, args)


if __name__ == "__main__":
    main()
