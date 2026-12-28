# SPDX-License-Identifier: Apache-2.0
"""Resolve release inputs and verify the model independently of VRM metadata."""
from contextlib import contextmanager
from server.project_store import _sha256_file
from server.services import InvalidInput
from server.services.avatar_reduction import BLEND


def resolve(root, project, request):
    if "geometry" not in request:
        return root, {"kind": "master"}
    from server.services.rework import release_candidate
    trial = release_candidate(root, project, request["geometry"])
    return root / ".rework" / trial["workspace"] / "files", dict(kind="candidate", **trial)


@contextmanager
def unchanged(root, project, request, source):
    """Run after registration staging, immediately before the transaction swaps files."""
    if source["kind"] == "candidate":
        if resolve(root, project, request)[1] != source:
            raise InvalidInput("导出期间所选候选变化，请重新核对。")
    elif _sha256_file(root / BLEND) != source["files"][BLEND]:
        raise InvalidInput("导出期间母版变化，请重新核对。")
    yield
