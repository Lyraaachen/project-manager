"""Project management entry point. Separate approvals for setup, development, filing and Git."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.modules["pm"] = sys.modules[__name__]

POLICY = json.loads(Path(__file__).with_name("modes.json").read_text())
MODES = {k:v["name"] for k,v in POLICY.items()}
LEVELS = {k:v["level"] for k,v in POLICY.items()}
GH = ("none", "private", "existing", "later")
DAY = 86400
LOCAL = ".project-manager"
MAX_BYTES = 4 * 1024 * 1024


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(value):
    if not isinstance(value, bytes):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(value).hexdigest()


def text(data, name, limit=4096):
    v = data.get(name)
    require(isinstance(v, str) and v.strip() and len(v) <= limit and chr(0) not in v,
            f"请核实字段 {name}，要求非空文本，最多 {limit} 字符")
    return v


def choice(data, name, options):
    v = text(data, name)
    require(v in options, f"{name} 必须明确选择 " + ", ".join(options))
    return v


def timestamp(v):
    return datetime.fromtimestamp(v, timezone.utc).isoformat(timespec="seconds")


def future(v, now):
    d = datetime.fromisoformat(v)
    require(d.tzinfo is not None and d.timestamp() > now, "请提供带时区的未来时间")
    return int(d.timestamp())


def regular(p):
    require(not p.is_symlink(), f"拒绝跟随软链接 {p.name}")
    if not p.exists():
        return False
    require(p.is_file() and p.stat().st_nlink == 1, f"拒绝非普通文件或硬链接 {p.name}")
    return True


def read(p):
    require(regular(p), f"缺少文件 {p.name}，先检查恢复方式")
    require(p.stat().st_size <= MAX_BYTES, f"{p.name} 过大，请先人工检查")
    return p.read_bytes()


def atomic(p, data, old=None):
    if not isinstance(data, bytes):
        data = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    require(len(data) <= MAX_BYTES, "文件超出容量限制，未写入。请先检查历史存档")
    fd, name = tempfile.mkstemp(dir=p.parent, prefix=".pm-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(fd)
        if old is None:
            require(not regular(p), f"{p.name} 已存在，不覆盖")
            os.link(name, p)
        else:
            require(read(p) == old, f"{p.name} 已变化，重新读取")
            os.chmod(name, stat.S_IMODE(p.stat().st_mode))
            os.replace(name, p)
    finally:
        Path(name).unlink(missing_ok=True)


def git(root, *args, allow=(0,)):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    proc = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(root), *args],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=20)
    require(proc.returncode in allow, "Git 检查失败，未确认工作区状态")
    return proc.stdout


def repository(root):
    if not any(os.path.lexists(p / ".git") for p in (root, *root.parents)):
        return False
    require(shutil.which("git"), "未找到 Git，暂时无法检查本地目录隔离")
    require(git(root, "rev-parse", "--is-inside-work-tree").strip() == b"true", "Git 目录异常")
    require(not git(root, "ls-files", "-z", "--", LOCAL), "管理目录存在已跟踪文件，暂停写入")
    return True


def context(root, repo):
    if not repo:
        return {"branch": "(no-git)", "head": None}
    branch = git(root, "symbolic-ref", "-q", "--short", "HEAD", allow=(0, 1)).decode().strip()
    commit = git(root, "rev-parse", "--verify", "-q", "HEAD", allow=(0, 1)).decode().strip()
    return {"branch": branch or "(detached)"+str(commit), "head": commit or None}


def safe_path(root, name, document=False):
    require(isinstance(name, str) and name.strip() and not Path(name).is_absolute(), "需要项目内相对路径")
    parts = name.split("/")
    require(all(t not in ("", ".", "..") and not t.startswith(".") and
                not any(ord(c) < 32 for c in t) for t in parts), "路径含隐藏、空白或越界目录")
    if document:
        require(name.lower().endswith(".md") and parts[-1].lower() not in
                ("agents.md", "agents.override.md", "claude.md", "gemini.md", "skill.md"),
                "此助手仅追加普通 Markdown 文档。规则文件须单独审查")
    p = root
    for t in parts:
        p = p / t
        require(not p.is_symlink(), "目标路径含软链接，停止操作")
    return p


def scan(root, repo, ctx):
    require(repo, "未启用 Git，请在授权范围内手工核对改动")
    # No filenames or diffs persisted by the scan. Show paths only for the live check.
    raw = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all",
              "--no-renames", "--", ".", ":(exclude).project-manager/**")
    paths = [os.fsdecode(v) for v in raw.split(b"\0") if v]
    repo_root = Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel").rstrip(b"\n")))
    metadata = []
    for row in paths:
        try:
            info = (repo_root / row[3:]).lstat()
            metadata.append([info.st_mtime_ns, info.st_size, info.st_mode])
        except FileNotFoundError:
            metadata.append(None)
    return {"context": ctx, "changes": paths,
            "scan_token": digest([str(root), ctx, paths, metadata])}


def suggestion(d):
    mode = choice(d, "reminder", ["off", "never", "plan"])
    result = {"state": mode}
    if mode == "plan":
        result.update(schedule=text(d, "schedule", 250), zone=text(d, "zone", 100))
    return result


def init_config(d, root, now):
    mode = choice(d, "mode", MODES)
    github = choice(d, "github", GH)
    require(type(d.get("drafts")) is bool or d.get("drafts")=="once", "需要明确是否允许保存本地草稿")
    return {"schema": 1, "root": str(root), "project": uuid.uuid4().hex, "version": 1,
            "mode": mode, "github_choice": github, "reminder": suggestion(d),
            "drafts": d["drafts"] is True, "allow_once": d["drafts"]=="once", "days": 3, "cooldown": 7, "since": now, "history": []}


def empty_state(cfg):
    return {"project": cfg["project"], "tasks": {}, "items": {}, "receipts": [],
            "last_review": 0, "invited": 0, "checkpoint": {}, "intent": None}


def current_status(item, now):
    if item["status"] == "hold" and item.get("until") is not None and item["until"] <= now:
        return item.get("resume", "open")
    return item["status"]


def available(item, now):
    return current_status(item, now) == "open"


def overview(cfg, state, now, ctx):
    from pm_tracking import completion_queue
    queue = completion_queue(cfg, state, ctx) if cfg["drafts"] else {}
    unmerged = {k: v for k, v in state["tasks"].items() if not v.get("batch") and not v.get("completion")}
    active = {k: v for k, v in state["items"].items() if available(v, now)}
    starts = [t["at"] for t in unmerged.values()] + [v.get("until") or v["at"] for v in active.values()]
    docs = sum(t["kind"] != "evidence" for t in active.values())
    counts = {"尚未合并的任务记录": len(unmerged), "正式文档变更待审核": docs,
              "证据待确认归档": len(active) - docs,
              "待本人补充": sum(current_status(v, now) == "input" for v in state["items"].values()),
              "暂缓": sum(current_status(v, now) == "hold" for v in state["items"].values())}
    message = []
    if queue.get("waiting"):
        message.append(f'{len(queue["waiting"])} 项开发待你确认完成，尚未整理文档清单。')
    if queue.get("retry"):
        message.append(f'{len(queue["retry"])} 项开发已确认完成，文档清单尚未生成，需补整理。')
    if unmerged:
        message.append(f"累计 {len(unmerged)} 条任务记录尚未整理成文档建议。")
    message.extend(f"{v} 项{k}。" for k, v in list(counts.items())[1:] if v)
    since = max(min(starts), state["last_review"]) if starts else None
    invite = bool(starts and not state["intent"] and cfg["reminder"]["state"] in ("off", "plan")
                  and now - since >= cfg["days"] * DAY
                  and (not state["invited"] or now - state["invited"] >= cfg["cooldown"] * DAY))
    if invite:
        option = "设置定时提醒"
        if cfg["reminder"]["state"] == "plan":
            option += "（待确认计划 " + cfg["reminder"]["schedule"] + "）"
        message.append(f"已有 {(now - since) // DAY} 天未审核。现在审核、{option}、"
                       f"{cfg['cooldown']} 天后再问，还是不再建议？")
    due=cfg["reminder"].get("next_check")
    missed=bool(cfg["reminder"]["state"]=="active" and due and now>due+900)
    if missed:
        message.append("上次计划检查没有可核实的回执，请核对调度器记录。")
    if cfg["reminder"]["state"]=="failed":
        message.append("请核对原定时任务，提醒状态异常。" if cfg["reminder"].get("job")
                       else "定时提醒未启用，请核实调度器的失败原因。")
    unfinished = [k for k, v in state["items"].items() if v.get("cleanup")]
    if unfinished:
        message.append("已写入正式文档，仍有临时草稿待清理。")
    return {"settings": cfg, "context": ctx, "counts": counts, "can_review": bool(starts),
            "completion_queue": queue,
            "cleanup_pending": unfinished,
            "missing_check_since":timestamp(due) if missed else None,
            "message": "".join(message) or "暂无待审核的项目记录。",
            "invite": invite, "waiting_since": timestamp(since) if since else None,
            "incomplete_write": state["intent"], "now": timestamp(now)}


def prepare_config(cfg, d, action, now):
    new = dict(cfg)
    if action == "mode":
        dest = choice(d, "to", MODES)
        require(dest != cfg["mode"], "当前已是此模式")
        new["mode"] = dest
        detail = {"from": MODES[cfg["mode"]], "to": MODES[dest], "before": LEVELS[cfg["mode"]],
                  "after": LEVELS[dest], "scope": "仅新任务，保留原待办、文档、GitHub 和提醒。历史补录另审"}
    else:
        prev = cfg["reminder"]
        if "reminder" in d:
            v = d["reminder"]
            if v in ("active", "paused", "failed"):
                r = {"state": v, "schedule": text(d, "schedule", 250), "zone": text(d, "zone", 100)}
                if v != "failed":
                    r["job"] = text(d, "job", 256)
                    require(d.get("verified") is True, "需要核实调度器回执")
                else:
                    if prev.get("job"):
                        r["job"] = prev["job"]
                    if d.get("error"):
                        r["error"] = text(d,"error",500)
            else:
                r = suggestion(d)
            if prev.get("job") and prev.get("job") != r.get("job"):
                require(d.get("closed_job") == prev["job"], "先核实原任务已停止，保留其编号")
            if v=="active" and d.get("next_check"):
                r["next_check"]=future(d["next_check"],now)
            new["reminder"] = r
        for k in ("days", "cooldown"):
            if k in d:
                require(type(d[k]) is int and 1 <= d[k] <= 365, "天数须为 1 至 365 的整数")
                new[k] = d[k]
        if "drafts" in d:
            require(type(d["drafts"]) is bool, "drafts 必须为布尔值")
            new["drafts"] = d["drafts"]
            new["allow_once"] = False
        require(new != cfg, "设置没有变化")
        detail = {k: new[k] for k in new if cfg.get(k) != new[k]}
    token = digest([cfg, action, detail])
    if "confirm" not in d:
        return {"preview": detail, "token": token}, None
    require(d["confirm"] == token, "设置已变或预览失效，请重新预览")
    new["version"] += 1
    new["history"] = cfg["history"] + [{"at": now, "v": new["version"], "change": detail}]
    return {"saved": detail, "version": new["version"]}, new


def add_task(root, cfg, state, ctx, d, now):
    key = text(d, "key", 160)
    files = d.get("files", [])
    require(isinstance(files, list) and len(files) <= 100, "files 应为本次涉及的文件列表")
    versions = {}
    for path in files:
        p = safe_path(root, path)
        versions[path] = digest(read(p)) if regular(p) else None
    task = {"key": key, "summary": text(d, "summary"), "test": text(d, "test"),
            "basis": text(d, "basis"), "files": versions, "context": ctx}
    for field in ("cause","prevention","alternative","impact","unverified", "run", "decision", "learning", "contribution", "milestone", "next"):
        if d.get(field):
            task[field] = text(d,field)
    if "resolves" in d:
        require(isinstance(d["resolves"], list) and all(state["tasks"][i]["context"]["branch"] == ctx["branch"]
                for i in d["resolves"]), "需关联当前分支的失败记录")
        task["resolves"] = d["resolves"]
    for k, v in state["tasks"].items():
        if v["key"] == key and v["context"]["branch"]==ctx["branch"]:
            require(all(v[x] == task[x] for x in task), "同标识任务内容不同，核实后用新标识关联原记录")
            return {"task": k, "reused": True}
    ident = "T%03d" % (len(state["tasks"]) + 1)
    state["tasks"][ident] = dict(task, at=now, mode=cfg["mode"], config=cfg["version"])
    return {"task": ident}


def batch(root, state, ctx, d, supplement=None, *, completing=False):
    ids, proposals = d.get("tasks"), d.get("items")
    require(isinstance(ids, list) and ids and len(set(ids)) == len(ids), "请提供不重复的任务编号")
    require(isinstance(proposals, list) and proposals, "请提供非空的审核建议")
    sources = [state["tasks"][i] for i in ids]
    signature = digest([sorted(ids), proposals])
    require(all(t["context"]["branch"] == ctx["branch"] for t in sources), "不能跨分支合并")
    require(all(not t.get("completion") or t.get("batch") or
                (completing and t["completion"]=="confirmed") for t in sources),
            "开发记录需先由用户确认本次开发完成，再用 confirm-completion 整理清单")
    if all(t.get("batch") == signature for t in sources):
        return {"items": [k for k, v in state["items"].items() if v["batch"] == signature], "reused": True}
    require(supplement or not any(t.get("batch") for t in sources), "任务已合并，请使用现有审核项")
    require(all((supplement or t["mode"] == sources[0]["mode"])
                for t in sources), "不能跨分支或跨原始管理模式合并")
    mode = supplement[0] if supplement else sources[0]["mode"]
    allowed = POLICY[mode]["kinds"]
    require(mode != "light" or len(proposals) == 1, "轻量模式合并成一条建议")
    created = {}
    for spec in proposals:
        kind = choice(spec, "kind", allowed)
        target = text(spec, "target", 512)
        safe_path(root, target, document=True)
        body = text(spec, "body", 60000)
        require((target, body) not in created.values(), "同一批有重复建议")
        key = "R%03d" % (len(state["items"]) + 1)
        hold = spec.get("await_user", kind in ("learning", "contribution"))
        require(type(hold) is bool, "await_user 必须为布尔值")
        if kind in ("learning","contribution"):
            require(hold or spec.get("from_user") is True,"需本人提供内容，或保留待补充状态")
        if completing:
            from pm_tracking import merge_generated
            merged=merge_generated(root,state,ctx,mode,ids,spec)
            if merged:
                created[merged]=(target,body)
                continue
        state["items"][key] = {"tasks": ids, "batch": signature, "kind": kind, "target": target,
                               "body": body, "version": 1, "status": "input" if hold else "open",
                               "at": min(t["at"] for t in sources), "branch": ctx["branch"], "mode": mode}
        if completing:
            state["items"][key]["generated_version"]=1
        if spec.get("replace"):
            state["items"][key]["replace"] = text(spec,"replace",60000)
        if supplement:
            state["items"][key].update(at=supplement[1], backfill=True)
        created[key] = (target, body)
    if not supplement:
        for task in sources:
            task["batch"] = signature
    return {"items": list(created)}


def draft_path(base, key, revision):
    require(re.fullmatch(r"R[0-9]+", key) and type(revision) is int, "审核项编号无效")
    return base / "reviews" / f"{key}-r{revision}.md"


def preview(root, cfg, state, ctx, key, now):
    item = state["items"][key]
    from pm_editing import guard
    guard(root,item)
    require(available(item, now), "此项不可直接归档，请先补充内容或明确恢复")
    require(item["branch"] == ctx["branch"], "项目分支已变化")
    target = safe_path(root, item["target"], document=True)
    old = read(target) if regular(target) else None
    content = old or b""
    content.decode("utf-8")
    body = item["body"].encode("utf-8")
    require(body.strip() not in content, "目标已有相同内容，请核实后关闭重复建议")
    padding = b"" if not content or content.endswith(b"\n\n") else b"\n" if content.endswith(b"\n") else b"\n\n"
    addition = padding + body + (b"" if body.endswith(b"\n") else b"\n")
    if item.get("replace"):
        original = item["replace"].encode()
        require(content.count(original)==1, "需替换的原文不存在或不唯一，重新核对差异")
        addition = body
        new = content.replace(original, body, 1)
    else:
        new = content + addition
    require(len(new) <= MAX_BYTES, "追加内容超过限制")
    snapshot = {}
    from pm_planning import dependencies
    dependency_changes = set()
    unknown_revision = False
    for source in item["tasks"]:
        t = state["tasks"][source]
        snapshot.update(t["files"])
        if not t["files"] and t["context"]["head"] != ctx["head"]:
            unknown_revision = True
        if t.get("checks"):
            check = state["checks"][t["checks"][-1]]
            if "dependencies" in check:
                prior=check["dependencies"]
                current=dependencies(root,check["files"])
                dependency_changes.update(name for name in set(prior)|set(current)
                                          if prior.get(name)!=current.get(name))
    changed = []
    observed = {}
    for name, expected in snapshot.items():
        p = safe_path(root, name)
        actual = digest(read(p)) if regular(p) else None
        observed[name] = actual
        if actual != expected:
            changed.append(name)
    document = {"id": key, "revision": item["version"], "target": item["target"],
                "operation": "新增" if old is None else "追加", "exact_addition": addition.decode(),
                "previous_hash": digest(old) if old is not None else None, "result_hash": digest(new),
                "context": ctx, "tasks": item["tasks"], "changed_sources": sorted(set(changed)|dependency_changes),
                "unknown_revision": unknown_revision,
                "head_changed": any(state["tasks"][t]["context"]["head"] != ctx["head"] for t in item["tasks"])}
    if item.get("replace"):
        document.update(operation="局部替换", exact_removal=item["replace"])
    path = draft_path(root / LOCAL, key, item.get("manual_revision",item["version"]))
    if "manual_revision" in item:
        require(regular(path), "原手改草稿缺失，先核实")
    if regular(path):
        require(read(path).decode("utf-8") == item["body"], "存在手动编辑的草稿，请先导入并重新预览")
    # Removing a filed sibling from the same sheet leaves this approval intact.
    # guard() still verifies the complete current sheet, including manual edits.
    approval = {k:v for k,v in item.items() if k not in ("sheet_hash", "exports")}
    document["token"] = digest([cfg["project"], cfg["version"], approval, document, observed])
    return document, target, old, new


def complete(state, key, now):
    state["items"][key]["status"] = "filed"
    state["receipts"].append(dict(state["intent"], result="filed", at=now))
    state["last_review"] = now
    state["intent"] = None


def review(action, root, cfg, state, ctx, d, now, persist):
    key = text(d, "id", 48)
    item = state["items"][key]
    require(item["branch"]==ctx["branch"], "不能处理其他分支的草稿")
    from pm_editing import guard
    guard(root,item)
    require(item["status"] != "filed", "已经归档，不能重复写入或撤销原文")
    if action in ("preview", "file"):
        doc, target, old, new = preview(root, cfg, state, ctx, key, now)
        if action == "preview":
            return doc
        require(d.get("confirm") == doc["token"], "目标、正文、代码或配置已变，请重新审核")
        sheets = set(item.get("exports", {})) | {item.get("sheet")}
        require(not any(sheets.intersection(x.get("cleanup", {})) for x in state["items"].values()),
                "同一清单上次清理中断，请先核实并用 reconcile 恢复")
        if doc["changed_sources"] or doc["unknown_revision"]:
            require(d.get("historical") is True, "证据与当前快照不同，先复核或标明历史结果")
        state["intent"] = {k: doc[k] for k in ("id", "revision", "target", "previous_hash", "result_hash", "token")}
        persist()
        target.parent.mkdir(parents=True, exist_ok=True)
        require(target == safe_path(root, item["target"], True), "路径已变化")
        atomic(target, new, old)
        require(read(target) == new, "结果需核实")
        complete(state, key, now)
        return {"filed": key, "target": item["target"], "hash": doc["result_hash"]}
    require(item["version"] == d.get("revision"), "此项已更新，请核对最新版本")
    v = item["version"]
    p = draft_path(root / LOCAL, key, item.get("manual_revision",v))
    if action == "export":
        p.parent.mkdir(mode=0o700, exist_ok=True)
        if not regular(p):
            atomic(p, item["body"].encode())
        return {"draft": str(p), "revision": v}
    if action in ("edit", "import"):
        if action == "import":
            body = text({"body": read(p).decode("utf-8")}, "body", 60000)
        else:
            if regular(p):
                require(read(p).decode("utf-8") == item["body"], "已有手动编辑，请先导入")
            body = text(d, "body", 60000)
        if current_status(item, now) == "input":
            require(d.get("from_user") is True and body != item["body"], "等待用户补充本人内容")
        require(current_status(item, now) not in ("rejected", "hold"), "请先明确恢复此项")
        if regular(p):
            from pm_editing import remember
            remember(item, p, body if action == "import" else item["body"])
        item.pop("manual_revision", None)
        item.update(body=body, status="open", version=v+1)
        if "target" in d:
            safe_path(root, d["target"], True)
            item["target"] = d["target"]
        item.pop("until", None)
        item["at"] = now if d.get("from_user") else item["at"]
    else:
        require(action == "decide", "未知审核操作")
        op = choice(d, "decision", ["reject", "hold", "reopen"])
        if regular(p):
            item.setdefault("manual_revision",v)
        if op == "reopen":
            require(item["status"] in ("rejected", "hold"), "无需恢复此项")
            item.update(status=item.get("resume", "open"), at=now)
            item.pop("until", None)
        else:
            require(item["status"] != "rejected", "已经拒绝")
            if item["status"] != "hold":
                item["resume"] = item["status"]
            item["status"] = "rejected" if op == "reject" else "hold"
            item["until"] = future(d["until"], now) if op == "hold" and d.get("until") else None
            state["last_review"] = now
        item["version"] += 1
    state["receipts"].append({"id": key, "at": now, "action": action, "result": item["status"], "revision": v+1})
    return {"id": key, "revision": v+1, "status": item["status"]}


def reconcile(root, state, now):
    intent = state["intent"]
    require(intent, "没有中断的归档操作")
    p = safe_path(root, intent["target"], True)
    actual = digest(read(p)) if regular(p) else None
    if actual == intent["result_hash"]:
        complete(state, intent["id"], now)
        return {"recovered": intent["id"], "result": "已核实写入，补记回执"}
    require(actual == intent["previous_hash"], "文件处于第三种状态，请人工核对差异，不重复写入")
    state["intent"] = None
    return {"recovered": intent["id"], "result": "未写入，保留待审"}


def activity(result, phase, cfg=None, state=None, *, issue=None):
    """Report only what the current command established. Never persist a badge."""
    labels={"intake":"项目初始化", "setup_preview":"初始化方案待确认", "setup":"初始化完成",
            "loaded":"已读取设置", "restored":"已恢复进度", "questions":"待补充需求",
            "preview":"待确认需求", "active":"开发中", "approved":"已确认范围",
            "saved":"已保存记录", "existing":"已有记录"}
    parts=["Project Manager"]
    recording=None
    mode=None
    if issue:
        result["activity"]={"phase":"error","line":"🟠 项目管理异常 · "+issue}
        return result
    if cfg is not None:
        mode=cfg["mode"]
        parts.append(MODES[mode]+"模式")
        recording="ongoing" if cfg["drafts"] else "chat"
        if cfg.get("allow_once"):
            recording="used" if (state or {}).get("once_used") else "once"
        if recording!="ongoing":
            parts.append({"once":"单次记录","used":"单次记录已用","chat":"仅对话"}[recording])
    colour="🟢" if recording in (None,"ongoing") else "🔵"
    result["activity"]=dict(phase=phase,mode=mode,recording=recording,
                            line=colour+" "+" · ".join(parts+[labels[phase]]))
    return result


def run(root, action, d, now=None, *, initial_plan=None):
    now = int(time.time() if now is None else now)
    from pm_tracking import (scoped, document_checks, report, check_changes, proposals, backfill,
                             evidence, reminder)
    if action in ("intake", "inspect", "setup"):
        import pm_setup
        if action=="intake":
            result=pm_setup.intake(root,d)
            return result if result["managed"] else activity(result,"intake")
        if action=="inspect":
            return pm_setup.inspect(root)
        result=pm_setup.setup(root,d,now)
        return activity(result,"setup_preview") if "preview" in result else result
    root = Path(root).resolve(strict=True)
    require(root.is_dir() and root not in (Path.home(), Path("/")), "请指定具体项目根目录")
    base = root / LOCAL
    require(not base.is_symlink(), "管理目录不能是软链接")
    if action in ("status","start","overview","resume","audit") and not base.exists():
        return {"managed": False, "root": str(root), "message": "未发现本地设置，请核实是新项目还是需要恢复"}
    repo = repository(root)
    ctx = context(root, repo)
    if action == "init":
        cfg = init_config(d, root, now)
        for field in ("scope","acceptance","audience","excluded","risks","stack","kind"):
            if d.get(field):
                cfg[field]=text(d,field)
        if d.get("goal"):
            cfg["goal"] = text(d,"goal")
        if d.get("name"):
            cfg["name"] = text(d,"name",150)
        require(not base.exists(), "管理目录已存在，不会覆盖")
        initial = empty_state(cfg)
        if initial_plan:
            from pm_planning import build_plan
            initial, _ = build_plan(initial, ctx, initial_plan, now)
        base.mkdir(mode=0o700)
        atomic(base / ".gitignore", b"*\n")
        if repo:
            require(git(root, "check-ignore", "--", LOCAL + "/settings.json"), "管理目录未被 Git 忽略")
        atomic(base / "settings.json", cfg)
        if cfg["drafts"] or cfg.get("allow_once"):
            try:
                _, baseline = check_changes(root,repo,ctx,scoped(initial,ctx)) if cfg["drafts"] else (None,{})
                initial["checkpoint"][ctx["branch"]] = {"at":now,"head":ctx["head"],"fingerprints":baseline}
            except (ValueError,OSError,subprocess.SubprocessError) as exc:
                initial["baseline_error"] = str(exc)
            atomic(base / "state.json", initial)
        result={"mode_locked": MODES[cfg["mode"]], "settings": cfg, "external_actions": [],
                "first_tasks":[w["title"] for w in initial.get("work",{}).values()]}
        issue="初始化后未能建立扫描基线" if initial.get("baseline_error") else None
        return activity(result,"setup",cfg,initial,issue=issue)
    require(base.is_dir() and not (base / "reviews").is_symlink(), "本地设置缺失或路径异常")
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        settings, storage = base / "settings.json", base / "state.json"
        raw_cfg = read(settings)
        cfg = json.loads(raw_cfg)
        require(cfg["schema"] == 1 and cfg["root"] == str(root), "项目路径或配置版本不符，先核对恢复")
        require(cfg.get("mode") in MODES and type(cfg.get("drafts")) is bool
                and type(cfg.get("allow_once",False)) is bool and not (cfg["drafts"] and cfg.get("allow_once")),
                "无法核实管理模式或记录权限")
        if repo:
            for name in ("settings.json", "state.json", "reviews/example.md"):
                require(git(root, "check-ignore", "--", LOCAL + "/" + name), "Git 隔离失效，先检查")
        exists = regular(storage)
        require(exists or not (cfg["drafts"] or cfg.get("allow_once")), "草稿状态文件缺失，不能报告无待办")
        raw = read(storage) if exists else None
        state = json.loads(raw) if exists else empty_state(cfg)
        require(state["project"] == cfg["project"], "设置和草稿属于不同项目")
        def persist():
            nonlocal raw
            require(read(settings) == raw_cfg, "另一会话已修改设置")
            atomic(storage, state, raw)
            raw = read(storage)

        def view():
            return scoped(state,ctx)
        if cfg["drafts"]:
            from pm_tracking import restore_completion_flags
            restore_completion_flags(view())
        def summary():
            return overview(cfg, view(), now, ctx)
        if action in ("vcs","compare","github"):
            import pm_versions
            return pm_versions.dispatch(root,action,d,ctx,cfg,state,now,persist)
        if action=="reminder":
            result=reminder(cfg,state,ctx,d,now,summary())
            if d.get("next_check"):
                require(cfg["reminder"].get("job")==d.get("job") and result["state"]=="active","提醒任务未核实")
                cfg["reminder"].update(last_checked=now,next_check=future(d["next_check"],now))
                atomic(settings,cfg,raw_cfg)
            return result
        if action=="policy":
            return {"mode":cfg["mode"],"version":cfg["version"],"policy":POLICY[cfg["mode"]]}
        if action=="schedule":
            from pm_reports import schedule
            return schedule(root,view(),ctx,cfg,d,now)
        if action=="summarise":
            from pm_reports import summarise
            require(cfg["drafts"],"请核实记录权限")
            return summarise(root,view(),ctx,cfg,d,now)
        if action=="review":
            require(cfg["drafts"],"未授权持续记录")
            rows=[]
            for key,x in view()["items"].items():
                status=current_status(x,now)
                if status in ("rejected","filed"):
                    continue
                row={"id":key,"kind":x["kind"],"status":status,"revision":x["version"],
                     "target":x["target"],"body":x["body"],"sources":x["tasks"]}
                if status=="open":
                    try:
                        row["change"]=preview(root,cfg,state,ctx,key,now)[0]
                    except (ValueError,OSError) as error:
                        row["blocked"]=str(error)
                rows.append(row)
            return dict(summary(),rows=rows,unmerged=[k for k,t in view()["tasks"].items()
                        if not t.get("batch") and not t.get("completion")])
        if action=="report":
            require(cfg["drafts"], "仅会话模式")
            return report(view(),d,now)
        from pm_planning import board,plan,accept,legacy_work,milestone
        if action in ("overview","audit","start"):
            action="resume" if cfg["drafts"] else "status"
        if action in ("status", "resume") and cfg["drafts"]:
            result=summary()
            if action=="resume":
                result["board"]=board(root,view(),ctx)
                result["report"]=report(view(),d,now)
                if any(w["effective"] in ("recheck","verify","waiting","active")
                       for w in result["board"]["tasks"].values()):
                    result["report"]["next_steps"]=[]
                result["document_checks"]=document_checks(root, result["report"]["sources"])
                if result["board"]["interrupted"]:
                    result["message"]+=" 上次工作尚未正常收尾，请核对进度。"
            try:
                check,_=check_changes(root,repo,ctx,view())
                pending=check["needs_check"]
                result["unverified_count"]=len(pending)
                if pending:
                    result["message"]+=f" 另有 {len(pending)} 处变化待核实，尚未记入任务。"
                if action=="resume":
                    result.update(changes=check)
            except (ValueError,OSError,subprocess.SubprocessError) as exc:
                result.update(scan_error=str(exc))
                result["message"]+=" 本次未能完成补漏检查。"
            result["other_branch_pending"]=sum(
                v["branch"]!=ctx["branch"] and v["status"] not in ("filed","rejected")
                for v in state["items"].values())+sum(
                t["context"]["branch"]!=ctx["branch"] and not t.get("batch") and not t.get("included_by")
                and t.get("completion") not in ("superseded","unfinished") for t in state["tasks"].values())
            if action=="resume":
                from pm_reports import dashboard
                if result["other_branch_pending"]:
                    result["message"]=f"当前分支 {ctx['branch']} 的进度和待审数不含其他分支。"+result["message"]
                result["markdown"]=dashboard(result)
            issue=("上次写入尚未核实" if result["incomplete_write"] else
                   "未能完成变更检查" if "scan_error" in result else None)
            return activity(result,"restored" if action=="resume" else "loaded",cfg,state,issue=issue)

        if action in ("status", "list", "resume"):
            result = summary()
            if not cfg["drafts"]:
                msg="对话模式，无法核实未保存的工作。"
                if cfg.get("allow_once"):
                    msg=("已保存单次记录 "+state["once_used"]+"，未开启持续跟进。"
                         if state.get("once_used") else "仅允许保存一次任务摘要。")
                result.update(message=msg,invite=False,can_review=None)
            if action == "list":
                result["ledger"] = view()
                if d.get("pending_only"):
                    result["ledger"] = {"tasks": {k:v for k,v in view()["tasks"].items() if not v.get("batch")},
                                        "items": {k:v for k,v in view()["items"].items() if v["status"] not in ("filed","rejected")}}
                for v in result["ledger"]["items"].values():
                    v["current_status"] = current_status(v, now)
                return result
            issue="上次写入尚未核实" if result["incomplete_write"] else None
            return activity(result,"loaded",cfg,state,issue=issue)
        if action == "scan":
            return check_changes(root,repo,ctx,view())[0]
        require(not state["intent"] or action == "reconcile", "上次写入中断，先核实回执并运行 reconcile")
        if action in ("mode", "prefs"):
            if d.get("drafts") is False:
                require(not any(not x.get("closed") for x in state.get("sessions",{}).values()),
                        "存在尚未结束的工作，先保存中断点")
            result, updated = prepare_config(cfg, d, action, now)
            if action=="mode":
                result["pending_before"]=summary()["counts"]
            if updated:
                if not exists and updated["drafts"]:
                    atomic(storage, state)
                atomic(settings, updated, raw_cfg)
            return result
        if not cfg["drafts"] and cfg.get("allow_once") and action=="record":
            require(exists and not state.get("once_used"),"单次记录已使用")
            result=add_task(root,cfg,state,ctx,d,now)
            state["once_used"]=result["task"]
            persist()
            return activity(dict(result,once_used=True,message="已单次保存，后续记录未授权。"),
                            "saved",cfg,state)
        if action=="begin-task":
            from pm_sessions import begin
            result=begin(root,repo,state,cfg,ctx,d,now)
            if result.get("session"):
                persist()
                return activity(result,"active",cfg,state)
            if result.get("waiting"):
                return activity(result,"preview" if result["token"] else "questions",cfg,state)
            return activity(result,"approved",cfg,state)
        require(cfg["drafts"], "未授权保存本地草稿，只提供对话预览")
        previous_receipts=len(state["receipts"])
        if action=="confirm-completion":
            from pm_tracking import confirm_completion
            result=confirm_completion(root,state,ctx,cfg,d,now,persist)
        elif action in ("finish-task","verify"):
            import pm_sessions
            if action=="finish-task":
                result=pm_sessions.end(root,repo,state,cfg,ctx,d,now)
                result["document_checks"]=document_checks(root, {result["task"]:state["tasks"][result["task"]]})
                result["completion"]=summary()["completion_queue"]["waiting"].get(result["task"])
            else:
                result=pm_sessions.verify(root,repo,state,cfg,ctx,d,now,persist)
        elif action in ("sheet","read-sheet","copy"):
            import pm_editing
            if action=="copy":
                return pm_editing.copy_text(root,cfg,ctx,d)
            result=pm_editing.sheet(root,view(),cfg,ctx,d,now,action=="read-sheet")
        elif action=="work":
            result=legacy_work(root,state,ctx,d,now)
        elif action=="plan":
            result=plan(state,cfg,ctx,d,now)
        elif action=="milestone":
            result=milestone(root,state,cfg,ctx,d,now)
        elif action=="accept":
            result=accept(root,state,cfg,ctx,d,now)
        elif action=="evidence":
            result=evidence(root,state,ctx,d,now)
        elif action=="backfill":
            result=backfill(root,state,ctx,cfg,d,now)
        elif action=="draft":
            result=proposals(root,state,ctx,cfg,d,now)
        elif action == "record":
            result = add_task(root, cfg, state, ctx, d, now)
        elif action == "batch":
            result = batch(root, state, ctx, d)
        elif action == "checkpoint":
            check, fingerprints = check_changes(root,repo,ctx,view())
            require(d.get("confirm") == check["scan_token"], "工作区已变化，请重新扫描")
            state["checkpoint"][ctx["branch"]] = {"at": now, "token": check["scan_token"], "head": ctx["head"], "fingerprints":fingerprints,
                "acknowledged":{k:fingerprints[k] for k in check["needs_check"]}}
            result = {"checked": True}
        elif action == "invited":
            require(summary()["invite"], "当前不需要发出邀请")
            state["invited"] = now
            result = {"invited": now}
        elif action == "receipt":
            note = {"at": now, "action": text(d,"action",100), "detail": text(d,"detail"),
                    "result": choice(d, "result", ["success", "failed", "unknown", "skipped"])}
            state["receipts"].append(note)
            result = {"receipt": note}
        elif action == "reconcile":
            require(not state["intent"] or state["items"][state["intent"]["id"]]["branch"]==ctx["branch"],
                    "请先回到原分支核实中断的归档")
            if not state["intent"] and summary()["cleanup_pending"]:
                result = {"result": "仅重试清理已归档的草稿"}
            else:
                result = reconcile(root, state, now)
        else:
            result = review(action, root, cfg, state, ctx, d, now, persist)
        for rec in state["receipts"][previous_receipts:]:
            rec["branch"]=ctx["branch"]
            if rec["result"] == "filed":
                from pm_editing import retire
                retire(root, rec["id"], state["items"][rec["id"]])
            if rec["result"] in ("filed","rejected","hold"):
                state.setdefault("review_times",{})[ctx["branch"]]=now
        cleaning = action in ("file", "reconcile") and summary()["cleanup_pending"]
        if cleaning:
            from pm_editing import prepare_sheets, cleanup
            prepare_sheets(root, view()["items"])
        if action not in ("preview", "export") and not result.get("reused") and "preview" not in result:
            persist()
        if cleaning:
            warnings = cleanup(root, view()["items"])
            try:
                persist()
            except (OSError, ValueError) as exc:
                warnings.append(f"清理状态未保存，请核对后恢复。{exc}")
            if warnings:
                result["cleanup_warnings"] = warnings
        result["message"] = summary()["message"]
        if action=="confirm-completion":
            result["counts"]=summary()["counts"]
            result["targets"]={k:state["items"][k]["target"] for k in result["items"]}
        if action in ("finish-task","record") and result.get("task"):
            return activity(result,"existing" if result.get("reused") else "saved",cfg,state)
        return result
    finally:
        os.close(fd)


def main():
    args = argparse.ArgumentParser(description="单项目本地记录。除 status、scan、reconcile 等无参数动作外，JSON 参数从标准输入读取。")
    args.add_argument("--root", required=True)
    args.add_argument("action", choices="review schedule summarise milestone sheet read-sheet copy begin-task finish-task confirm-completion verify overview audit start plan accept policy intake inspect setup resume work report draft backfill evidence reminder compare vcs github init status list mode prefs scan checkpoint record batch preview export import edit decide file reconcile invited receipt".split())
    opts = args.parse_args()
    try:
        data = {} if sys.stdin.isatty() or opts.action in ("status", "scan", "invited", "inspect", "reconcile") else json.loads(sys.stdin.read() or "{}")
        require(isinstance(data, dict), "输入应为 JSON 对象")
        print(json.dumps(run(opts.root, opts.action, data), ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, ImportError, subprocess.SubprocessError) as ex:
        issue={"begin-task":"无法核实需求或授权范围", "finish-task":"未能确认记录保存成功",
               "confirm-completion":"清单尚未核实，请先检查完成确认记录",
               "record":"未能确认记录保存成功", "setup":"初始化未完成",
               "start":"无法核实项目状态"}.get(opts.action,"操作未完成")
        failure={"error": str(ex), "next": "暂停并核对实际状态，勿假设成功或自动重试"}
        print(json.dumps(activity(failure,"error",issue=issue),ensure_ascii=False),file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
