# SPDX-License-Identifier: Apache-2.0
"""CLI entrypoint for Local Core project state and provider task ledger."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from server.project_store import ProjectStore
from server.providers.tokenhub import TokenHubClient
from server.providers.tripo_v3 import TripoV3Client
from server.release_service import run_release_export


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
        _print_json(preview)
        return

    if args.provider == "tokenhub":
        client = TokenHubClient()
        if args.stage in ("candidates", "generation"):
            resp = client.submit_generation(model=args.model, **params)
        elif args.stage == "retopology":
            resp = client.submit_retopology(**params)
        elif args.stage == "texture":
            resp = client.submit_texture(**params)
        elif args.stage == "format":
            resp = client.submit_format(**params)
        elif args.stage == "rig_check":
            resp = client.submit_rig_check(**params)
        elif args.stage == "rig":
            resp = client.submit_rig(**params)
        else:
            raise ValueError(f"Unsupported TokenHub stage: {args.stage}")
        task_id = str(resp.get("id") or (resp.get("data") or {}).get("task_id") or resp.get("task_id") or "")
    elif args.provider in ("tripo_cn", "tripo_global"):
        region = "global" if args.provider == "tripo_global" else "cn"
        client_v3 = TripoV3Client(region=region)
        if args.stage in ("candidates", "generation"):
            mv_params = dict(params)
            mv_params.setdefault("model", args.model)
            resp = client_v3.submit_multiview(**mv_params)
        elif args.stage == "segment":
            seg_params = dict(params)
            if args.model:
                seg_params.setdefault("model", args.model)
            resp = client_v3.submit_segment(**seg_params)
        elif args.stage == "uv":
            resp = client_v3.submit_uv(**params)
        elif args.stage == "texture":
            tex_params = dict(params)
            if args.model:
                tex_params.setdefault("model", args.model)
            resp = client_v3.submit_texture(**tex_params)
        elif args.stage == "rig_check":
            resp = client_v3.submit_rig_check(**params)
        elif args.stage == "rig":
            rig_params = dict(params)
            if args.model:
                rig_params.setdefault("model", args.model)
            resp = client_v3.submit_rig(**rig_params)
        else:
            raise ValueError(f"Unsupported Tripo v3 stage: {args.stage}")
        task_id = str((resp.get("data") or {}).get("task_id") or resp.get("task_id") or "")
    else:
        raise ValueError(f"Unknown provider: {args.provider}")

    if not task_id:
        raise RuntimeError(f"Provider response missing task id: {resp}")

    job = store.record_job_submitted(
        project_id=args.id,
        stage=args.stage,
        provider=args.provider,
        model=args.model,
        provider_task_id=task_id,
        input_revision=project["revision"],
        params=params,
        expected_revision=project["revision"],
    )
    _print_json({"confirmed": True, "job": job, "raw_response": resp})


def _sync_single_job(store: ProjectStore, project_id: str, job_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    project = store.get_project(project_id)
    if job_id not in project["jobs"]:
        raise SystemExit(f"Job {job_id!r} not found")
    job = project["jobs"][job_id]
    provider = job["provider"]
    task_id = job["provider_task_id"]

    if provider == "tokenhub":
        client = TokenHubClient()
        resp = client.query_task(job["model"], task_id)
        status = str(resp.get("status") or (resp.get("data") or {}).get("status") or "unknown")
        output = resp.get("output") or (resp.get("data") or {}).get("output") or {}
    elif provider in ("tripo_cn", "tripo_global"):
        region = "global" if provider == "tripo_global" else "cn"
        client_v3 = TripoV3Client(region=region)
        resp = client_v3.query_task(task_id)
        data = resp.get("data") or {}
        status = str(data.get("status") or resp.get("status") or "unknown")
        output = data.get("output") or {}
    else:
        raise ValueError(f"Unknown provider: {provider}")

    updated = store.update_job(project_id, job_id, status=status, output=output)
    return updated, resp


def cmd_job_sync(store: ProjectStore, args: argparse.Namespace) -> None:
    updated, resp = _sync_single_job(store, args.id, args.job_id)
    _print_json({"job": updated, "raw_response": resp})


def cmd_file_upload(store: ProjectStore, args: argparse.Namespace) -> None:
    del store  # unused
    region = "global" if args.provider == "tripo_global" else "cn"
    token = TripoV3Client(region=region).upload_file(args.file)
    _print_json({"provider": args.provider, "file": args.file, "file_token": token})


def _extract_url(output: Dict[str, Any], keys: Tuple[str, ...]) -> Optional[str]:
    for key in keys:
        val = output.get(key)
        if isinstance(val, str) and val.startswith("http"):
            return val
        if isinstance(val, dict):
            nested = val.get("url")
            if isinstance(nested, str) and nested.startswith("http"):
                return nested
    return None


def _detect_model_ext(downloaded_path: Path, url: str, params: Dict[str, Any]) -> str:
    head = downloaded_path.read_bytes()[:24]
    if head.startswith(b"Kaydara FBX Binary"):
        return ".fbx"
    if head.startswith(b"glTF"):
        return ".glb"
    url_ext = Path(urlparse(url).path).suffix.lower()
    if url_ext in (".fbx", ".glb", ".gltf", ".obj"):
        return url_ext
    return ".fbx" if params.get("quad") else ".glb"


def _download_job_outputs(
    store: ProjectStore,
    project_id: str,
    job: Dict[str, Any],
    slot: str,
) -> Dict[str, Any]:
    output = job.get("output") or {}
    model_url = _extract_url(output, ("model_url", "rigged_model_url", "pbr_model", "model", "base_model", "fbx_url", "glb_url"))
    if not model_url:
        raise RuntimeError(f"Job {job['job_id']} succeeded but output missing model URL: {output}")

    preview_url = _extract_url(output, ("rendered_image_url", "rendered_image"))
    uv_render_url = _extract_url(output, ("uv_render_url",))
    registered: Dict[str, Any] = {"job_id": job["job_id"], "status": job["status"]}

    with tempfile.TemporaryDirectory() as tmp:
        raw_path = Path(tmp) / "model.bin"
        TripoV3Client.download_file(model_url, raw_path)
        ext = _detect_model_ext(raw_path, model_url, job.get("params") or {})
        final_tmp = Path(tmp) / f"{slot}{ext}"
        raw_path.rename(final_tmp)
        proj = store.register_asset(
            project_id,
            slot,
            final_tmp,
            source_meta={
                "job_id": job["job_id"],
                "provider_task_id": job["provider_task_id"],
                "model_url_ext": ext,
            },
        )
        registered["model_asset"] = proj["assets"][slot]

        if preview_url:
            prev_tmp = Path(tmp) / f"{slot}_preview.png"
            TripoV3Client.download_file(preview_url, prev_tmp)
            prev_slot = f"{slot}_tripo_preview"
            proj2 = store.register_asset(
                project_id,
                prev_slot,
                prev_tmp,
                source_meta={"job_id": job["job_id"], "provider_task_id": job["provider_task_id"]},
            )
            registered["preview_asset"] = proj2["assets"][prev_slot]

        if uv_render_url:
            uv_tmp = Path(tmp) / f"{slot}_uv_atlas.png"
            TripoV3Client.download_file(uv_render_url, uv_tmp)
            uv_slot = f"{slot}_uv_atlas"
            proj3 = store.register_asset(
                project_id,
                uv_slot,
                uv_tmp,
                source_meta={"job_id": job["job_id"], "provider_task_id": job["provider_task_id"]},
            )
            registered["uv_atlas_asset"] = proj3["assets"][uv_slot]

    return registered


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
                results[job_id] = _download_job_outputs(store, args.id, updated, slot)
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
        material_groups=data.get("material_groups") if isinstance(data.get("material_groups"), dict) else None,
    )
    _print_json({"id": res["id"], "revision": res["revision"], "groups": res["groups"]})


def cmd_export_release(store: ProjectStore, args: argparse.Namespace) -> None:
    if args.meta_file:
        raw_meta = json.loads(Path(args.meta_file).read_text(encoding="utf-8"))
    elif args.meta:
        raw_meta = json.loads(args.meta)
    else:
        raise SystemExit("Provide --meta-file JSON_PATH or --meta JSON_STRING")
    res = run_release_export(
        store,
        args.id,
        raw_meta,
        expected_revision=args.expected_revision,
        blender_bin=args.blender or None,
    )
    _print_json(res)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Agent Character Creator Local Core CLI")
    parser.add_argument("--projects-root", default=DEFAULT_PROJECTS_ROOT, help="Projects root directory")
    sub = parser.add_subparsers(dest="command", required=True)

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

    p_rel = sub.add_parser("export-release")
    p_rel.add_argument("--id", required=True)
    p_rel.add_argument("--meta-file", default="")
    p_rel.add_argument("--meta", default="")
    p_rel.add_argument("--blender", default="")
    p_rel.add_argument("--expected-revision", type=int, default=None)
    p_rel.set_defaults(func=cmd_export_release)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    store = ProjectStore(args.projects_root)
    args.func(store, args)


if __name__ == "__main__":
    main()
