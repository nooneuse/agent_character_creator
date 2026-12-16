# SPDX-License-Identifier: Apache-2.0
"""Small stdio adapter for the Local Core history operation (MCP 2025-06-18)."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.project_store import ProjectStore, RevisionConflictError
from server.services import InvalidInput, history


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


def dispatch(store, request):
    method = request.get("method")
    if method == "initialize":
        return {"result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                           "serverInfo": {"name": "agent-character-history", "version": "1.0"}}}
    if method == "ping":
        return {"result": {}}
    if method == "tools/list":
        return {"result": {"tools": [TOOL]}}
    if method != "tools/call":
        return {"error": {"code": -32601, "message": "Method not found"}}
    params = request.get("params")
    args = params.get("arguments") if isinstance(params, dict) else None
    if not isinstance(args, dict) or params.get("name") != TOOL["name"] or not isinstance(args.get("id"), str):
        return {"error": {"code": -32602, "message": "Invalid history tool call"}}
    try:
        data = history.execute(store, args["id"], args)
    except (InvalidInput, RevisionConflictError, FileNotFoundError) as exc:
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
