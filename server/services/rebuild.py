# SPDX-License-Identifier: Apache-2.0
"""Join a local operation's file sets to the project notebook, without opening models."""
from server.services import history


def preview(root, pid, records, *, inputs, overwrite, downstream, stages):
    from server.services import notebook

    checks = []
    for entry in notebook._entries(root, pid, records):
        if entry["archived"]:
            continue
        files = set(entry.get("files", ()))
        direct = sorted(files.intersection(overwrite))
        later = sorted(files.intersection(downstream))
        note = entry["note"] or {}
        if direct:
            kind = "overwrite"
        elif later:
            kind = "downstream"
        elif stages.intersection(entry["targets"]) and (note or entry.get("original_goal")):
            kind = "reference"
        else:
            continue
        checks.append(dict(entry=entry["id"], revision=entry["revision"], stage=entry["stage"],
                           kind=kind, files=direct or later, inputs=sorted(files.intersection(inputs)),
                           subject=note.get("subject"), original_goal=entry.get("original_goal", ""),
                           goal=note.get("goal"), check=note.get("check"), evidence=note.get("evidence")))
    return checks


def after_build(plan, changes, observed, snapshots):
    """Only report actual changed targets. Keep the receipt tied to their exact state."""
    # Changes follow dependency order. Attach each item once, to the last
    # changed output it concerns (e.g. the preview rather than its base).
    touched = {step: set(paths).intersection(plan["targets"]) for step, paths in changes.items()}
    touched = {key: paths for key, paths in touched.items() if paths and observed[key]["outputs"]}
    if not touched or not plan["checks"]:
        return {}
    changed = set.union(*touched.values())
    grouped = {}
    for check in plan["checks"]:
        if check["kind"] == "overwrite":
            actual = sorted(changed.intersection(check["files"]))
            if not actual:
                continue
            check = dict(check, files=actual)
            step = next(k for k in reversed(touched) if touched[k].intersection(actual))
        else:
            # New outputs and incidental config saves do not replace a model.
            if not any(p.endswith((".blend", ".glb", ".vrm")) for p in changed.intersection(plan["overwrite"])):
                continue
            step = next(reversed(touched))
        grouped.setdefault(step, []).append(check)
    recovery = [dict(id=s["id"], stage=s["stage"], sequence=s["sequence"],
                     version=s["version"], revision=s["revision"]) for s in snapshots]
    return {step: dict(state=history._hash(observed[step]), operation=plan["operation"],
                       label=plan["label"], checks=items, changed=sorted(changed), recovery=recovery)
            for step, items in grouped.items()}


def pending(records, observed):
    """Resolve reminders for these bytes even after a restore or a later unrelated build."""
    states = {key: history._hash(row) for key, row in observed.items()}
    active = {}
    archived = set()
    for event in records:
        if event["operation"] == "notebook-archive":
            archived.add(event["entry"])
        elif event["operation"] == "notebook-restore":
            archived.discard(event["entry"])
        elif event["operation"] == "review":
            for key, row in event["updates"].items():
                if all(row[name] == observed[key][name] for name in ("inputs", "outputs")):
                    active.pop(key, None)
        for key, receipt in event.get("rechecks", {}).items():
            if receipt["state"] == states[key]:
                active[key] = receipt
    result = {}
    for key, receipt in active.items():
        checks = [c for c in receipt["checks"] if c["entry"] not in archived]
        if checks:
            result[key] = dict(receipt, checks=checks)
    return result
