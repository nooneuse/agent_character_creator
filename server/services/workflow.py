# SPDX-License-Identifier: Apache-2.0
"""Local handoff journal. The chat host owns delegation and creative decisions."""
import json
import tempfile
from pathlib import Path
from uuid import uuid4

from server.project_store import SUBDIRS, _now_iso, _sha256_file
from server.services import InvalidInput, history, impact, review_policy, workflow_briefs
from server.services.workflow_status import link, progress

DIRECTORY = ".workflow"
MEMORY = ("goal", "preferences", "decisions", "pending")
REPORT = ("changes", "checks", "issues", "recommendation")
ACTIONS = {
    "status": (), "remember": MEMORY,
    "prepare": ("operation", "goal", "options", "workspace", "review_mode", "parent"),
    "resume": ("task",), "assign": ("task", "worker"),
    "deliver": ("task", "files", *REPORT), "cancel": ("task", "reason"),
    "feedback": ("task", "comment"), "resolve": ("task", "decision"),
}
READ = ("status", "resume")


def _text(body, key, *, optional=False):
    value = body.get(key)
    if not isinstance(value, str) or len(value) > 1200 or (not optional and not value.strip()):
        raise InvalidInput(f"请核对 {key}，最多 1200 字。")
    return value.strip()


def _read(root, pid):
    path = history._path(root, DIRECTORY + "/journal.json")
    if not path.exists():
        return dict(schema=1, project=pid, sequence=0, memory={}, tasks=[])
    record = json.loads(path.read_bytes())
    journal = record["journal"]
    if (journal["project"] != pid or journal["schema"] != 1 or history._hash(journal) != record["digest"]
            or type(journal["sequence"]) is not int or not isinstance(journal["tasks"], list)):
        raise InvalidInput("主持记录与项目不符或已损坏，请核对备份。")
    return journal


def _write(root, journal):
    path = history._path(root, DIRECTORY + "/journal.json")
    path.parent.mkdir(exist_ok=True)
    journal["sequence"] += 1
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        pending = Path(tmp) / "journal"
        pending.write_bytes(history._encode(dict(journal=journal, digest=history._hash(journal))))
        pending.replace(path)


def _task(journal, key):
    for task in reversed(journal["tasks"]):
        if task["id"] == key:
            return task
    raise InvalidInput("请选择当前项目的制作任务。")


def _files(root, paths):
    if not isinstance(paths, list) or not 1 <= len(paths) <= 64:
        raise InvalidInput("请提供本次交付的项目相对路径。")
    result = {}
    for rel in paths:
        if not isinstance(rel, str) or not rel or "\\" in rel or len(rel) > 512:
            raise InvalidInput("请核对成果路径。")
        path = Path(rel)
        if (len(path.parts) < 2 or path.parts[0] not in SUBDIRS or path.as_posix() != rel
                or any(p.startswith(".") for p in path.parts)):
            raise InvalidInput("只允许项目内的制作成果。")
        file = history._path(root, rel)
        if not file.is_file():
            raise InvalidInput(f"交付文件不存在 · {rel}")
        result[rel] = _sha256_file(file)
    return result


def _artifacts(store, root, project, task, paths):
    if not task.get("workspace"):
        return _files(root, paths), {}
    if paths is not None and (not isinstance(paths, list) or not all(isinstance(p, str) for p in paths)):
        raise InvalidInput("请核对返工文件路径。")
    key = task["workspace"]
    report = workflow_briefs.workspace_report(store, root, project, key)
    if not report["can_accept"] or paths and set(paths) != set(report["changed"]):
        raise InvalidInput("请核对完整的返工变更清单。")
    links = {}
    if "viewer" in report:
        links["viewer"] = report["viewer"]
    if "static_comparison" in report:
        links["comparison"] = report["static_comparison"]["url"]
    return _files(root / ".rework" / key / "files", report["changed"]), links


def _summary(store, root, project, task):
    result = {k: v for k, v in task.items() if k != "instruction"}
    if task["state"] in ("prepared", "assigned"):
        result["relocated"] = task["directory"] != str(root)
    if task["state"] == "delivered":
        try:
            files, links = _artifacts(store, root, project, task, list(task["files"]))
            current = files == task["files"]
        except (InvalidInput, OSError):
            current = False
        result["files_current"] = current
        if current:
            result.update(links)
        else:
            result.pop("url", None)
            result.pop("viewer", None)
            result.pop("comparison", None)
        if task.get("review"):
            try:
                report = review_policy.status(root, project["id"], task["review"])["report"]
                result["review_state"] = report["state"]
                if "technicalClear" in report:
                    result["technical_clear"] = report["technicalClear"]
            except InvalidInput:
                result["review_state"] = "unavailable"
    return result


def _validate_current(store, root, project, task):
    if task["state"] != "delivered" or not _summary(store, root, project, task)["files_current"]:
        raise InvalidInput("交付文件已变化或副本已关闭，请先核对当前版本。")


def _prepare(store, root, project, journal, body, settings):
    op = body.get("operation")
    if not isinstance(op, str) or op not in workflow_briefs.OPERATIONS:
        raise InvalidInput("请选择制作任务。")
    stage = workflow_briefs.OPERATIONS[op]
    task = dict(id=uuid4().hex, stage=stage, operation=op, goal=_text(body, "goal"),
                directory=str(root), input_revision=project["revision"], created_at=_now_iso(), state="prepared")
    if "workspace" in body:
        task["workspace"] = _text(body, "workspace")
    task["url"] = link(project["id"], stage, task.get("workspace"))
    if "parent" in body:
        parent = _task(journal, body["parent"])
        _validate_current(store, root, project, parent)
        if (not parent.get("feedback") or parent.get("resolution") or parent.get("followup")
                or parent["stage"] != stage):
            raise InvalidInput("请从同阶段待处理的反馈继续。")
        if parent.get("workspace") and parent["workspace"] != task.get("workspace"):
            raise InvalidInput("请沿用原返工副本。")
        if not task.get("workspace") and stage not in ("refs", "candidates"):
            raise InvalidInput("修改已有成果请先创建限定范围的返工副本。")
        task.update(parent=parent["id"], feedback_input=parent["feedback"].copy())
        parent["followup"] = task["id"]
    instruction, review = workflow_briefs.build(store, root, project, task, body, settings)
    task["instruction"] = instruction
    if review:
        task["review"] = {k: review[k] for k in ("key", "workspace", "method", "mode") if k in review}
    journal["tasks"].append(task)
    return task


def _context(journal, task):
    return dict(agent_instruction=task["instruction"], memory=journal["memory"],
                feedback=task.get("feedback_input", []))


def execute(store, pid, body, *, settings=None):
    action = body.get("action")
    if not isinstance(action, str) or action not in ACTIONS:
        raise InvalidInput("请选择主持操作。")
    allowed = {"id", "action", "expected_revision", *ACTIONS[action]}
    if action not in READ:
        allowed.add("sequence")
    if body.keys() - allowed or body.get("id", pid) != pid:
        raise InvalidInput("请核对主持操作字段。")
    with impact._locked(store, pid, body, exclusive=action not in READ) as (root, project):
        journal = _read(root, pid)
        tasks = journal["tasks"]
        active = next((t for t in reversed(tasks) if t["state"] in ("prepared", "assigned")), None)
        revision = project["revision"]
        result = dict(revision=revision, sequence=journal["sequence"])
        if action == "status":
            result.update(progress(root, project))
            pending = [dict(task=t["id"], stage=t["stage"], comments=t["feedback"]) for t in tasks
                       if t.get("feedback") and not t.get("resolution") and not t.get("followup")]
            result.update(memory=journal["memory"], feedback=pending,
                          active=_summary(store, root, project, active) if active else None,
                          recent=[dict(id=t["id"], state=t["state"], goal=t["goal"]) for t in tasks[-8:]])
            latest = next((t for t in reversed(tasks) if t["state"] == "delivered"), None)
            result["latest"] = _summary(store, root, project, latest) if latest else None
            if active:
                message = ("仅备好说明，尚未派工。核对用户要求后再安排制作。" if active["state"] == "prepared"
                           else "核对已指派的制作员和版本，避免重复开工。")
                result["suggestion"] = dict(kind="resume", task=active["id"], action=message)
            elif pending:
                result["suggestion"] = dict(kind="feedback", task=pending[-1]["task"], action="核对反馈所指的版本和修改范围")
            elif journal["memory"].get("pending"):
                result["suggestion"] = dict(kind="decision", action=journal["memory"]["pending"])
            return result
        if action == "resume":
            task = _task(journal, body["task"]) if "task" in body else active
            if not task:
                raise InvalidInput("当前无进行中的任务。")
            result["task"] = _summary(store, root, project, task)
            if task is active and result["task"]["relocated"]:
                raise InvalidInput("项目目录已变，原说明包含旧路径。请核对后取消旧委托并重新准备。")
            if task is active:
                result.update(_context(journal, task), revision_changed=revision != task["input_revision"])
            return result
        if type(body.get("sequence")) is not int or body["sequence"] != journal["sequence"]:
            raise InvalidInput("主持记录已变化，请重新读取 workflow status。")
        if action == "remember":
            patch = {k: _text(body, k, optional=True) for k in MEMORY if k in body}
            if not patch:
                raise InvalidInput("请提供要更新的摘要。")
            journal["memory"].update(patch)
            result["memory"] = journal["memory"]
        elif action == "prepare":
            if active:
                raise InvalidInput("已有制作任务，请先恢复、交付或取消。")
            task = _prepare(store, root, project, journal, body, settings)
            result.update(_context(journal, task), task=_summary(store, root, project, task))
        else:
            task = _task(journal, body.get("task"))
            if action in ("feedback", "resolve"):
                if task["state"] != "delivered" or task.get("followup"):
                    raise InvalidInput("请核对反馈对应的交付版本。")
                if action == "feedback":
                    _validate_current(store, root, project, task)
                    task.setdefault("feedback", []).append(_text(body, "comment"))
                    task.pop("resolution", None)
                else:
                    task["resolution"] = _text(body, "decision")
            elif task is not active:
                raise InvalidInput("请选择进行中的任务。")
            elif action == "cancel":
                task.update(state="cancelled", reason=_text(body, "reason"))
                if task.get("parent"):
                    _task(journal, task["parent"]).pop("followup")
            elif task["directory"] != str(root):
                raise InvalidInput("项目目录已变，请核对后重新准备委托。")
            elif action == "assign":
                if task["state"] != "prepared" or revision != task["input_revision"]:
                    raise InvalidInput("请核对委派状态与输入版本。")
                task.update(state="assigned", worker=_text(body, "worker"))
            elif action == "deliver":
                if task["state"] != "assigned":
                    raise InvalidInput("请先登记实际制作员。")
                files, links = _artifacts(store, root, project, task, body.get("files"))
                task.update(state="delivered", output_revision=revision, files=files, **links,
                            **{k: _text(body, k) for k in REPORT})
            if task["state"] in ("delivered", "cancelled"):
                task.pop("directory", None)
                task.pop("instruction", None)
                task.setdefault("finished_at", _now_iso())
            result["task"] = _summary(store, root, project, task)
        _write(root, journal)
        result["sequence"] = journal["sequence"]
        return result
