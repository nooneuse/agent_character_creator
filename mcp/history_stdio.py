# SPDX-License-Identifier: Apache-2.0
"""Small stdio adapter for the Local Core history operation (MCP 2025-06-18)."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.project_store import ProjectStore, RevisionConflictError
from server.blender_runner import BlenderRunner
from server.release_service import find_blender_bin
from server.services import hair_design, history, impact, notebook, permissions, poses, review_policy, rework, workflow


TOOL = {
    "name": "history",
    "description": ("List or save a stage checkpoint, compare a snapshot, or restore after reviewing the "
                    "comparison. Pass the exact token from compare and the same expected_revision to restore."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "action": {"type": "string", "enum": ["list", "save", "compare", "restore"]},
            "stage": {"type": "string", "enum": list(history.STAGES)},
            "expected_revision": {"type": "integer"},
            "note": {"type": "string", "maxLength": 240},
            "snapshot": {"type": "string"},
            "token": {"type": "string"},
        },
        "required": ["id", "action", "stage", "expected_revision"],
        "additionalProperties": False,
    },
}


IMPACT = {
    "name": "impact",
    "description": ("Read status, preview a local operation with its exact options, protect before manual edits, "
                    "or acknowledge a checked step using its current review token. Never runs a build."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "action": {"type": "string", "enum": ["status", "preview", "protect", "review"]},
            "expected_revision": {"type": "integer"},
            "operation": {"type": "string", "enum": list(impact.OPERATIONS)},
            "options": {"type": "object"},
            "stage": {"type": "string", "enum": list(history.STAGES)},
            "step": {"type": "string", "enum": list(impact.STEPS)},
            "token": {"type": "string"},
        },
        "required": ["id", "action", "expected_revision"],
        "additionalProperties": False,
    },
}


NOTE = {
    "type": "object",
    "properties": {
        **{key: {"type": "string", "maxLength": limit} for key, limit in notebook.LIMITS.items()},
        "targets": {"type": "array", "items": {"type": "string", "enum": list(notebook.DEFAULTS)}},
    },
    "additionalProperties": False,
}
NOTEBOOK = {
    "name": "notebook",
    "description": "List project notes, add a visual goal or check, archive or restore an entry. For trials use rework handoff.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "id": {"type": "string"}, "expected_revision": {"type": "integer"},
            "action": {"type": "string", "enum": list(notebook.ACTIONS)},
            "stage": {"type": "string", "enum": list(notebook.DEFAULTS)},
            "entry": {"type": "string"}, "note": NOTE,
        },
        "required": ["id", "action", "expected_revision"], "additionalProperties": False,
    },
}


REWORK = {
    "name": "rework",
    "description": ("List a stage's editable files, create isolated copies, inspect, diff model internals or continue. "
                    "Only accept or discard after explicit user approval using the current inspect token. "
                    "Stage 6 expression-plan lists meshes. expression-reduce creates a read-only trial for Studio adoption."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "action": {"type": "string", "enum": list(rework.ACTIONS)},
            "expected_revision": {"type": "integer"},
            "review_mode": {"type": "string", "enum": list(review_policy.MODES)},
            "stage": {"type": "string", "enum": list(rework.STAGES)},
            "paths": {"type": "array", "items": {"type": "string"}},
            "note": NOTE,
            "goal": {"type": "string"},
            "preserve": {"type": "string"},
            "expected": {"type": "object", "description": "create only: category -> exact item names or [*]",
                         "additionalProperties": {"type": "array", "items": {"type": "string"}}},
            "hair_rebuild": {"enum": ["whole", "local"]},
            "hair_design": {"type": "object", "required": ["method"], "additionalProperties": False,
                            "properties": {
                                "method": {"enum": list(hair_design.METHODS)},
                                "match": {"type": "string", "maxLength": 800},
                                "free": {"type": "string", "maxLength": 800},
                                "locked": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
                                "regions": {"type": "object", "additionalProperties": False,
                                            "properties": {k: {"enum": list(hair_design.FORMS)}
                                                           for k in hair_design.ZONES}}}},
            "face_reduction": {"type": "object", "description": "expression-reduce only. Target counts selected parts.",
                               "properties": {"token": {"type": "string"}, "parts": {"type": "array", "items": {"type": "string"}},
                                              "target": {"type": "integer"}, "automatic": {"const": True}},
                               "additionalProperties": False},
            "avatar": {"type": "object", "description": "Stage 7 avatar-list needs no payload. For avatar-plan / avatar-reduce use the returned template. Keep previous for same-count retries.",
                       "properties": {"token": {"type": "string"}, "brief": {"type": "object"},
                                      "edits": {"type": "array", "items": {"type": "object"}},
                                      "previous": {"type": "string"}}, "additionalProperties": False},
            "reduction": {"type": "object", "description": "reduce only, using a fresh reduction-plan",
                          "properties": {"token": {"type": "string"}, "group": {"type": "string"},
                                         "mode": {"enum": ["uv", "target", "ratio"]},
                                         "value": {"type": "integer"},
                                         "strategy": {"enum": ["balanced", "adaptive"]},
                                         "observation": {"type": "object", "description": "PR97 recipe for opening probes"},
                                         "priority": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
                                         "protected": {"type": "array", "items": {"type": "string"}}},
                          "required": ["token", "group", "mode"], "additionalProperties": False},
            "blend": {"type": "boolean", "description": "diff only: also inspect trusted Blender scenes"},
            "workspace": {"type": "string"},
            "feedback": {"type": "string"},
            "token": {"type": "string"},
        },
        "required": ["id", "action", "expected_revision"],
        "additionalProperties": False,
    },
}
REVIEW = {
    "name": "review",
    "description": "Inspect local review status or prepare a read-only task. Change preferences only by user request.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "id": {"type": "string"}, "expected_revision": {"type": "integer"},
            "action": {"type": "string", "enum": list(review_policy.ACTIONS)},
            "task": {"type": "string", "enum": list(review_policy.CHECKS)},
            "key": {"type": "string"}, "workspace": {"type": "string"},
            "mode": {"type": "string", "enum": list(review_policy.MODES)},
            "review_mode": {"type": "string", "enum": list(review_policy.MODES)},
            "rig_mode": {"type": "string", "enum": list(review_policy.MODES)},
            "new_group": {"type": "boolean", "description": "For plan, start a separate review. Resume with key instead."},
            "preference_version": {"type": "integer"},
        },
        "required": ["id", "action", "expected_revision"],
        "additionalProperties": False,
    },
}
POSES = {
    "name": "poses",
    "description": "Local pose references, see docs/pose-references.md. List before repairs, capture before edits, "
                   "add scoped feedback, compare matching frames. Praise or adoption never implies a pin.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "id": {"type": "string"}, "expected_revision": {"type": "integer"},
            "action": {"type": "string", "enum": list(poses.ACTIONS)},
            "data": {"type": "object", "properties": {
                **{key: {"type": "string"} for key in ("sha", "against", "area", "note", "evidence", "method",
                                                      "check", "entry", "workspace", "trial", "mode", "token")},
                "archived": {"type": "boolean"}, "version": {"enum": ["sha", "against"]},
                "kind": {"enum": list(poses.KINDS)}, "source": {"enum": ["agent", "user"]},
                "priority": {"enum": ["P00", "P0", "P1", "P2"]},
                "shot": {"type": "object", "description": "mode, frame, start/end, angle, tilt, physics, region, crop"},
                "verification": {
                    "type": "object",
                    "description": "Only for verified. Include evidence and a second view covering the shot interval.",
                    "properties": {
                        "angle": {"type": "number", "minimum": -180, "maximum": 180},
                        "tilt": {"type": "number", "minimum": -90, "maximum": 90, "default": 0},
                        "start": {"type": "integer", "minimum": 0},
                        "end": {"type": "integer", "minimum": 0},
                    },
                    "required": ["angle", "start", "end"], "additionalProperties": False,
                },
            }, "additionalProperties": False},
        },
        "required": ["id", "action", "expected_revision"], "additionalProperties": False,
    },
}
APPROVALS = {
    "name": "approvals",
    "description": ("List project and stage grants. Record only explicit user consent with the user's words "
                    "and stable decision ID. See docs/stage-approval.md. check previews, run pays once "
                    "or reserves web use, settle records the receipt. Never retry an uncertain order."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "id": {"type": "string"}, "expected_revision": {"type": "integer"},
            "action": {"type": "string", "enum": sorted(permissions.ACTIONS)},
            "stage": {"type": "string", "enum": ["project", *permissions.ledger.STAGES]},
            "only_stage": {"type": "string", "enum": list(permissions.ledger.STAGES)},
            "provider": {"type": "string", "enum": list(permissions.CHANNELS)},
            **{k: {"type": "string"} for k in ("evidence", "request_id", "grant_id", "preference",
                                               "operation", "target", "cost_source", "item", "repeat_reason", "preview_token")},
            **{k: {"type": "boolean"} for k in ("confirmed", "allow_upload", "upper_bound", "no_order", "no_charge")},
            **{k: {"type": "integer"} for k in ("limit", "cap", "delta", "cap_delta", "tasks", "outputs", "cost", "no_order_tasks")},
            **{k: {"type": "array", "items": {"type": "string"}} for k in ("targets", "operations", "task_ids")},
            "work": {"type": "object"}, "options": {"type": "object"},
        },
        "required": ["id", "expected_revision", "action"], "additionalProperties": False,
    },
}


WORKFLOW = {
    "name": "workflow",
    "description": ("Read character progress with status. Use its sequence for each write. Prepare an internal "
                    "brief, delegate in the host, assign, deliver actual files, track feedback and resume. "
                    "Never grants permission, submits orders or promotes files. See docs/conversation.md."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "id": {"type": "string"}, "expected_revision": {"type": "integer"},
            "action": {"type": "string", "enum": list(workflow.ACTIONS)},
            "sequence": {"type": "integer"}, "options": {"type": "object"},
            "operation": {"enum": list(workflow.workflow_briefs.OPERATIONS)},
            "files": {"type": "array", "items": {"type": "string"}},
            **{k: {"type": "string"} for k in (*workflow.MEMORY, *workflow.REPORT, "task", "worker",
                                               "parent", "workspace", "review_mode", "comment", "decision", "reason")},
        },
        "required": ["id", "expected_revision", "action"], "additionalProperties": False,
    },
}


SERVICES = {"workflow": workflow, "approvals": permissions, "poses": poses, "review": review_policy, "history": history, "impact": impact, "rework": rework, "notebook": notebook}


def dispatch(store, request):
    method = request.get("method")
    if method == "initialize":
        return {"result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                           "serverInfo": {"name": "agent-character-history", "version": "1.0"}}}
    if method == "ping":
        return {"result": {}}
    if method == "tools/list":
        return {"result": {"tools": [TOOL, IMPACT, REWORK, NOTEBOOK, REVIEW, POSES, APPROVALS, WORKFLOW]}}
    if method != "tools/call":
        return {"error": {"code": -32601, "message": "Method not found"}}
    params = request.get("params")
    args = params.get("arguments") if isinstance(params, dict) else None
    if not isinstance(args, dict) or not isinstance(params.get("name"), str) or params["name"] not in SERVICES or not isinstance(args.get("id"), str):
        return {"error": {"code": -32602, "message": "Invalid tool call"}}
    try:
        service = SERVICES[params["name"]]
        if service is permissions:
            data = permissions.local(store, args["id"], {k: v for k, v in args.items() if k != "id"})
        elif service is rework and args.get("action") in ("reduce", "avatar-reduce", "expression-reduce"):
            data = service.execute(store, args["id"], args, BlenderRunner(lambda: find_blender_bin(None)))
        else:
            data = service.execute(store, args["id"], args)
    except (ValueError, RevisionConflictError, FileNotFoundError, RuntimeError) as exc:
        return {"result": {"isError": True, "content": [{"type": "text", "text": str(exc)}]}}
    return {"result": {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--projects-root", default=ROOT / "projects")
    store = ProjectStore(parser.parse_args().projects_root)
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            response = {"id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            if not isinstance(request, dict) or "id" not in request:
                continue
            response = {"id": request["id"], **dispatch(store, request)}
        print(json.dumps({"jsonrpc": "2.0", **response}), flush=True)


if __name__ == "__main__":
    main()
