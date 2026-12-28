# SPDX-License-Identifier: Apache-2.0
"""Resolve release inputs and verify the model independently of VRM metadata."""
from server.services import InvalidInput


def resolve(root, project, request):
    if "geometry" not in request:
        return root, {"kind": "master"}
    from server.services.rework import release_candidate
    trial = release_candidate(root, project, request["geometry"])
    return root / ".rework" / trial["workspace"] / "files", dict(kind="candidate", **trial)
