# SPDX-License-Identifier: Apache-2.0
"""Describe read-only pairs using files already verified by rework or history."""
import hashlib
import json
from urllib.parse import urlencode

ASSEMBLY = {
    "head": "work/preview_head.glb", "body": "work/preview_body.glb",
    "state": "work/proportion_state.json", "styles": "work/material_styles.json",
}


def comparison(project, stage, original, current, *, workspace=None, snapshot=None, baseline=False):
    """Rework overlays only the selected files. A checkpoint never inherits live files."""
    def sources(files, archive=False, copy=False):
        result = {}
        for path, meta in files.items():
            digest = meta["sha256"]
            source = path
            if archive:
                source = ".history/objects/" + digest
            elif baseline and not copy:
                source = f".rework/{workspace}/baseline/{path}"
            elif copy:
                source = f".rework/{workspace}/files/{path}"
            result[path] = dict(path=source, sha256=digest)
        return result

    left = sources(original, archive=bool(snapshot))
    right = sources(current, copy=bool(workspace))
    if workspace:
        right = {**left, **right}
    pairs = []

    def add(label, paths):
        before = {k: left[p] for k, p in paths.items() if p in left}
        after = {k: right[p] for k, p in paths.items() if p in right}
        changed = {k: v["sha256"] for k, v in before.items()} != {k: v["sha256"] for k, v in after.items()}
        if changed or not workspace:
            pairs.append(dict(label=label, before=before, after=after, changed=changed))

    common = left.keys() & right.keys()
    if all(ASSEMBLY[k] in common for k in ("head", "body", "state")):
        add("头身组装", ASSEMBLY)
    for path in sorted(common - set(ASSEMBLY.values())):
        if path.lower().endswith((".glb", ".vrm")) and (not workspace or path in current):
            add(path, {"model": path})
    if not pairs:
        return None
    pairs.sort(key=lambda pair: not pair["changed"])
    return pair_links(project, stage, pairs, **(dict(workspace=workspace) if workspace else dict(snapshot=snapshot)))


def pair_links(project, stage, pairs, **params):
    # The public link pins the displayed bytes, never an accept or restore token.
    fingerprint = hashlib.sha256(json.dumps(pairs, sort_keys=True).encode()).hexdigest()
    query = dict(project=project["id"], revision=project["revision"], stage=stage, pair=fingerprint)
    query.update(params)
    result = dict(url="/compare.html?" + urlencode(query), fingerprint=fingerprint, pairs=pairs)
    if not any(pair["changed"] for pair in pairs):
        result["warning"] = "两版预览文件相同。如果改过模型，请确认预览已更新。"
    return result
