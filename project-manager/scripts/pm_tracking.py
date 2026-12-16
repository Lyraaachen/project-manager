"""Project plans, gap detection, evidence and time-bounded reports."""
from datetime import datetime
import os
from pathlib import Path
import re
import stat
from zoneinfo import ZoneInfo

from pm import (POLICY, LOCAL, MAX_BYTES, atomic, batch, choice, current_status, digest, draft_path, git, read,
                regular, require, safe_path, scan, text, timestamp)


def scoped(state, ctx):
    b = ctx["branch"]
    tasks = {k:t for k,t in state["tasks"].items() if t["context"]["branch"] == b}
    items = {k:v for k,v in state["items"].items() if v["branch"] == b}
    out = dict(state, tasks=tasks, items=items)
    for table in ("work", "evidence", "requirements", "milestones", "sessions", "checks"):
        out[table] = {k:v for k,v in state.get(table, {}).items() if v["branch"] == b}
    out["receipts"] = [r for r in state["receipts"] if r.get("branch") == b or r.get("id") in items]
    out["checkpoint"] = {k:v for k,v in state["checkpoint"].items() if k == b}
    out["last_review"] = state.get("review_times", {}).get(b, 0)
    return out


def relevant(name):
    parts = Path(name).parts
    return (parts and not any(x.startswith(".") or x.lower() in
            ("secrets", "private", "node_modules", "__pycache__", "vendor", "dist", "build")
            for x in parts) and Path(name).suffix.lower() not in (".pem", ".key", ".p12", ".env"))


def fingerprints(root, names):
    result = {}
    for name in sorted(names):
        if not relevant(name):
            continue
        try:
            p = safe_path(root, name)
            if not p.exists():
                result[name] = None
            else:
                st = p.stat()
                result[name] = (digest(read(p)) if stat.S_ISREG(st.st_mode) and st.st_nlink == 1
                                and st.st_size <= MAX_BYTES else digest([st.st_mtime_ns, st.st_size]))
        except (ValueError, OSError):
            result[name] = "unverified"
    return result


def check_changes(root, repo, ctx, scoped_state):
    previous = scoped_state["checkpoint"].get(ctx["branch"])
    names, commits = set(), []
    if repo:
        raw = scan(root, repo, ctx)
        prefix = git(root, "rev-parse", "--show-prefix").decode().strip()
        names.update(row[3:][len(prefix):] for row in raw["changes"] if row[3:].startswith(prefix))
        if previous and ctx["head"] and ctx["head"] != previous["head"]:
            start = previous["head"]
            require(not start or re.fullmatch("[0-9a-f]{40,64}", start), "扫描起点异常")
            if start:
                git(root, "merge-base", "--is-ancestor", start, ctx["head"])
            span = start+".."+ctx["head"] if start else ctx["head"]
            commits = git(root, "log", "--format=%H", span, "--", ".").decode().splitlines()
            delta = git(root, "log", "--relative", "--format=", "--name-only", "-z", span, "--", ".")
            names.update(os.fsdecode(p) for p in delta.split(b"\0") if p)
    else:
        def failed(exc):
            raise exc
        for folder, dirs, files in os.walk(root, onerror=failed):
            dirs[:] = [d for d in dirs if relevant(d) and not (Path(folder)/d).is_symlink()]
            names.update(str((Path(folder)/f).relative_to(root)) for f in files if relevant(f))
            require(len(names) <= 2000, "未使用 Git 的项目文件过多，请缩小核对范围")
        raw = {"changes": [], "context": ctx}
    prior = previous.get("fingerprints", {}) if previous else {}
    names.update(prior)
    recorded = {}
    for t in scoped_state["tasks"].values():
        recorded.update(t["files"])
    for rec in scoped_state["receipts"]:
        if rec["result"] == "filed":
            recorded[rec["target"]] = rec["result_hash"]
    names.update(recorded)
    require(len(names) <= 3000, "本次变更范围过大，请人工核对")
    current = fingerprints(root, names)
    changes = [name for name,h in current.items() if name not in prior or h != prior[name]
               or (name in recorded and h != recorded[name] and
                   (previous or {}).get("acknowledged", {}).get(name, "unseen") != h)]
    unresolved = [name for name in changes if name not in recorded or current[name] != recorded[name]]
    raw["changes"] = [row for row in raw["changes"] if relevant(row[3:])]
    raw.update(previous=previous, commits=commits, baseline=not previous, changed=changes,
               needs_check=unresolved, scan_token=digest([raw.get("scan_token"),ctx,current,commits]))
    return raw, current


def work_item(s, ctx, d, now):
    entries = s.setdefault("work", {})
    key = d.get("id")
    if key:
        item = entries[key]
        require(item["branch"] == ctx["branch"] and item["revision"] == d.get("revision"),
                "计划版本或分支变化")
    else:
        key = "W%03d" % (len(entries)+1)
        item = {"title":text(d,"title",300), "branch":ctx["branch"], "revision":0,
                "status":"planned", "tasks":[], "created":now}
        require(not any(x["title"]==item["title"] and x["branch"]==ctx["branch"]
                        and x["status"]!="done" for x in entries.values()), "已有同名未完成事项")
    for attr in ("title","milestone","acceptance","next","blocker","priority"):
        if attr in d:
            item[attr] = text(d, attr)
    if "status" in d:
        item["status"] = choice(d, "status", ("planned","active","blocked","review","done","cancelled"))
    if "task" in d:
        t = s["tasks"][d["task"]]
        require(t["context"]["branch"] == ctx["branch"], "不能跨分支绑定任务")
        if d["task"] not in item["tasks"]:
            item["tasks"].append(d["task"])
    if item["status"] == "done":
        require(item["tasks"] and d.get("accepted") is True, "完成需相关记录及明确验收")
    if item["status"] == "blocked":
        require(item.get("blocker"), "请标明阻塞原因")
    item.update(revision=item["revision"]+1, updated=now)
    entries[key] = item
    return {"id":key, "work":item}


def selection(s, d, now):
    tz = ZoneInfo(d.get("zone","Asia/Shanghai"))
    today = datetime.fromtimestamp(now, tz).date()
    lo = d.get("from", "0001-01-01")
    hi = d.get("to", today.isoformat())
    for v in (lo,hi):
        datetime.strptime(v,"%Y-%m-%d")
    require(lo <= hi, "请检查日期范围")
    def date(t):
        return datetime.fromtimestamp(t["at"],tz).date().isoformat()
    selected = {k:t for k,t in s["tasks"].items() if lo <= date(t) <= hi}
    if "tasks" in d:
        require(all(k in selected for k in d["tasks"]), "编号超出分支或日期范围")
        selected = {k:selected[k] for k in d["tasks"]}
    return selected, lo, hi, date


def resolved_tasks(tasks):
    """Only an explicit link and a successful check retire a prior failure."""
    return {source:key for key,t in tasks.items() if t.get("verified") is True
            for source in t.get("resolves", [])}


def recommendations(tasks, view):
    """A free-text hint belongs to its handoff, never to the permanent backlog."""
    key=next(reversed(view["tasks"]),None)
    if key not in tasks or any(not s.get("closed") for s in view["sessions"].values()):
        return []
    task=tasks[key]
    step=task.get("next","").strip()
    work=view["work"].get(task.get("work"),{})
    if not step or task.get("deferred") or work.get("status") in ("blocked","cancelled","partial"):
        return []
    # The board, including its dependency checks, owns named work. Never infer
    # completion by matching words in an unrelated summary.
    if any(step==w["title"] for w in view["work"].values()):
        return []
    if (re.search(r"审核|同步|更新|review|update",step,re.I) and
        any(key in x["tasks"] and Path(x["target"]).stem.casefold() in step.casefold()
            for x in view["items"].values())):
        return []
    return [step]


def report(s, d, now):
    tasks, lo, hi, date = selection(s,d,now)
    decisions, pending, confirmed = {}, {}, []
    for key,item in s["items"].items():
        if not set(item["tasks"]).intersection(tasks):
            continue
        status = current_status(item,now)
        if status == "filed":
            confirmed.append({"id":key, "kind":item["kind"], "text":item["body"],
                              "sources":item["tasks"], "target":item["target"]})
            if item["kind"]=="decision":
                decisions[key]=item["body"]
        elif status != "rejected":
            pending[key]=dict(item, current_status=status)
    earlier = sum(date(t)<lo and not t.get("batch") and not t.get("completion") for t in s["tasks"].values())
    earlier += sum(date(i)<lo and k not in pending and current_status(i,now) in ("open","input","hold")
                   for k,i in s["items"].items())
    resolved = resolved_tasks({k:t for k,t in s["tasks"].items() if date(t)<=hi})
    current = {k:t for k,t in tasks.items() if k not in resolved}
    unresolved = {k:t["unverified"] for k,t in current.items() if t.get("unverified")}
    evidence = {k:e for k,e in s["evidence"].items() if e["task"] in tasks}
    return {"period":[lo,hi], "sources":tasks, "pending":pending, "earlier_pending":earlier,
            "confirmed":confirmed, "decisions":decisions, "evidence":evidence, "not_verified":unresolved,
            "personal_statements":[r for r in confirmed if r["kind"] in ("learning","contribution")],
            "resolved":{k:x for k,x in resolved.items() if k in tasks},
            "next_steps":recommendations(current,s), "work":s["work"]}


def evidence_text(key,e):
    context=e["context"]
    rows=[key+" · "+e["task"]+" · "+e["summary"],"来源 · "+e["source"],
          "记录时间 · "+timestamp(e["at"]),"分支 · "+context["branch"],
          "版本 · "+(context["head"] or "未提交的工作区")+" · 文件快照 "+digest(e["files"])[:12]]
    for k,title in (("milestone","里程碑"),("command","复测命令"),("sample","样例"),
                    ("expected","预期"),("actual","实际"),("exit","退出码"),("unverified","未覆盖")):
        if e.get(k) is not None:
            rows.append(title+" · "+str(e[k]).replace(str(Path.home()),"~"))
    if "passed" in e:
        rows.append("该次检查"+"通过" if e["passed"] else "该次检查未通过")
    if e.get("historical"):
        rows.append("历史结果，需要复测")
    return "\n  - ".join(rows)


# Reuse recognisable project documents. Other layouts can still be supplied via targets.
DOC_NAMES = {
    "progress": ("PROGRESS.md","开发日志.md","开发进度.md","项目进度.md","进度.md","DEVLOG.md"),
    "test": ("EVALUATION.md","TESTING.md","测试报告.md","验收记录.md"),
    "decision": ("DECISIONS.md","技术决策.md"),
    "learning": ("LEARNING.md","学习记录.md"),
    "contribution": ("CONTRIBUTIONS.md","个人贡献.md"),
    "usage": ("README.md","使用说明.md","USAGE.md"),
    "requirements": ("PRD.md","需求文档.md","需求.md"),
    "install": ("INSTALL.md","安装说明.md","环境配置.md"),
    "architecture": ("ARCHITECTURE.md","架构设计.md","架构.md"),
    "release": ("CHANGELOG.md","更新日志.md"),
}


def documents(root):
    found = {}
    names = {name.casefold():kind for kind, values in DOC_NAMES.items() for name in values}
    for folder in (root, root/"docs"):
        if folder.is_symlink() or not folder.is_dir():
            continue
        for p in sorted(folder.glob("*.md")):
            kind = names.get(p.name.casefold())
            if kind and not p.is_symlink() and p.is_file() and p.stat().st_nlink == 1:
                found.setdefault(kind, []).append(p.relative_to(root).as_posix())
    return found


def document_checks(root, tasks):
    """Return local review cues, never write a document during development."""
    from pm_planning import MANIFESTS
    recent = [t for t in tasks.values() if not t.get("batch")]
    if not recent:
        return []
    docs = documents(root)
    names = {Path(name).name for t in recent for name in t["files"]}
    checks = []
    def check(kind, why):
        for path in docs.get(kind, []):
            checks.append({"target":path,"reason":why})
    check("progress","更新进展和下一步，核销完成的待办")
    if any(t.get("verified") is not False for t in recent):
        check("usage","核对功能范围、运行方式和例子")
        check("requirements","核对需求及验收条件，区分已完成和未覆盖")
        check("release","检查有无值得记录的用户可见变化")
    if names.intersection(MANIFESTS) or any(t.get("run") for t in recent):
        check("install","核对依赖与启动步骤")
    if any(t.get("decision") for t in recent):
        check("decision","核对方案及取舍")
        check("architecture","核对模块关系和接口变化")
    check("test","保留失败与复测结果，更新未验证范围")
    return checks


def test_result(v, task):
    if not task.get("checks"):
        return task["test"]
    final = v["checks"][task["checks"][-1]]
    summary = final.get("counts",{}).get("summary") or final.get("actual","未完成")
    verdict = ("已批准部分" if task.get("deferred") else "")+("验证通过" if task["verified"] else "仍需验证")
    return verdict+"（"+summary+"）"


def restore_completion_flags(view):
    """Older unbatched session records have no proof of a user's completion decision."""
    for key,t in view["tasks"].items():
        if t.get("batch") or t.get("completion") or not t.get("session"):
            continue
        work=view["work"].get(t.get("work"),{})
        if not t.get("verified") or not t.get("checks"):
            t["completion"]="unfinished"
        elif work.get("tasks",[])[-1:]==[key] and t["session"] in view["sessions"]:
            t["completion"]="waiting"
        else:
            t["completion"]="superseded"


def completion_queue(cfg, view, ctx):
    """No draft text or review tokens before the user's completion decision."""
    waiting, retry = {}, {}
    for key,t in view["tasks"].items():
        if t.get("batch") or t.get("included_by") or t.get("completion") not in ("waiting","confirmed"):
            continue
        work = view["work"][t["work"]]
        info = dict(work=t["work"], title=work["title"], summary=t["summary"])
        if t["completion"]=="confirmed":
            retry[key] = info
        elif work["status"] in ("review","partial","done") and work["tasks"][-1:]==[key]:
            info.update(token=digest([cfg["project"],ctx["branch"],key,t,work["acceptance"]]),
                        question="这次批准的功能已经开发完成了吗？确认完成后，我会整理文档更新清单供你审核，不会直接写入正式文件。")
            waiting[key] = info
    return dict(waiting=waiting,retry=retry)


def confirm_completion(root, state, ctx, cfg, d, now, persist):
    """Bind the user's decision to one result. Never accept work or file documents."""
    from pm_planning import work_issue
    view=scoped(state,ctx)
    key=text(d,"task")
    require(key in view["tasks"],"本分支没有该任务记录")
    task=view["tasks"][key]
    require(task.get("completion") in ("waiting","confirmed") and not task.get("included_by"),
            "此记录不是可确认的开发结果，请核对当前进度")
    if task.get("batch"):
        return dict(items=[k for k,i in view["items"].items() if key in i["tasks"]
                           and i["status"] not in ("filed","rejected")],reused=True)
    work=view["work"][task["work"]]
    require(work["tasks"][-1:]==[key] and work["status"] in ("partial","review","done")
            and not work_issue(root,view,ctx,task["work"]),
            "当前任务或验证依据已变化，请先核实并复测")
    if task["completion"]=="waiting":
        row=completion_queue(cfg,view,ctx)["waiting"][key]
        require(d.get("confirmed") is True and d.get("confirm")==row["token"],
                "先向用户询问本次开发是否完成，确认后才整理文档清单")
        # Only linked failures for this exact work item can join this confirmation.
        linked=[k for k in work["tasks"] if k in task.get("resolves",[]) and
                view["tasks"][k].get("completion")=="unfinished" and view["tasks"][k]["mode"]==task["mode"]]
        task.update(completion="confirmed",confirmed_at=now,completion_sources=linked+[key])
        for k in linked:
            view["tasks"][k].update(completion="confirmed",included_by=key)
        persist()  # A crash while composing the list must not erase the decision.
    args={name:d[name] for name in ("targets","updates","zone") if name in d}
    return proposals(root,state,ctx,cfg,dict(args,tasks=task["completion_sources"]),now,completing=True)


def merge_generated(root,state,ctx,mode,ids,spec):
    """Only combine untouched, generated entries. An old approval must then expire."""
    kind=spec["kind"]
    if kind not in ("progress","test","decision","other") or spec.get("await_user"):
        return
    for key,old in reversed(state["items"].items()):
        if (old["branch"]!=ctx["branch"] or old["mode"]!=mode or old["status"]!="open"
                or old.get("generated_version")!=old["version"] or old["kind"]!=kind
                or old["target"]!=spec["target"] or old.get("replace")!=spec.get("replace")
                or any(x in old for x in ("sheet","manual_revision","exports","backfill"))
                or regular(draft_path(root/LOCAL,key,old["version"]))):
            continue
        before,addition=old["body"],spec["body"]
        if spec.get("replace") and not spec.get("starter"):
            # A custom replacement must describe the entire final paragraph.
            require(before==addition, "该段已有不同替换建议，请先核对原稿")
        if kind=="progress":
            before="\n".join(x for x in before.splitlines() if not x.startswith("- 下一步 · "))
        a,b=before.splitlines(),addition.splitlines()
        if b and a and ((b[0].startswith("### ") and b[0]==next(
                (x for x in reversed(a) if x.startswith("### ")),None)) or (b[0]==a[0] and spec.get("starter"))):
            b=b[1:]
        if kind in ("progress","decision") or spec.get("starter"):
            b=[line for line in b if line.strip() and line not in a]
        body=before.rstrip()
        if b and addition.strip()!=before.strip():
            body+=("\n\n" if b[0].startswith("### ") else "\n")+"\n".join(b).lstrip("\n")
        if len(body)>60000:
            continue
        old.update(body=body,tasks=list(dict.fromkeys(old["tasks"]+ids)),
                   version=old["version"]+1,generated_version=old["version"]+1)
        return key


def proposals(root, s, ctx, cfg, d, now, *, completing=False):
    view = scoped(s,ctx)
    tasks, _, _, _ = selection(view, d, now)
    tasks = {k:t for k,t in tasks.items() if not t.get("batch")}
    if not completing:
        if "tasks" in d:
            require(not any(t.get("completion") for t in tasks.values()),
                    "开发记录请先确认完成并用 confirm-completion 整理")
        tasks={k:t for k,t in tasks.items() if not t.get("completion")}
    if not tasks:
        return {"items":[], "reused":True, "note":"没有新的未合并任务，请查看现有清单"}
    modes = {t["mode"] for t in tasks.values()}
    require(len(modes)==1, "请按原模式分组整理")
    mode = modes.pop()
    docs=documents(root)
    resolved=resolved_tasks(view["tasks"])
    current={k:t for k,t in tasks.items() if k not in resolved}
    summary=list(dict.fromkeys(("待验证 · " if t.get("verified") is False else "")+t["summary"]
                               for t in current.values()))
    tests=[]
    for k,t in tasks.items():
        sample = view["checks"][t["checks"][-1]]["sample"]+" — " if t.get("checks") else ""
        tests.append(sample+test_result(view,t)+("（后续复测通过）" if k in resolved else ""))
    checks=list(dict.fromkeys(t["unverified"] for t in current.values() if t.get("unverified")))
    if not current:
        summary=["早期问题已有通过验证的修复记录。"]
    if d.get("synthesis"):
        summary=[text(d,"synthesis",16000)]
    if mode=="portfolio" and not any(t.get("learning") or t.get("contribution") for t in tasks.values()):
        if any(t.get("decision") or t.get("resolves") for t in tasks.values()):
            tasks=dict(tasks)
            key=next(reversed(tasks))
            tasks[key]=dict(tasks[key],learning="这次决策或修复中，你亲自做了什么？哪些步骤由 AI 协助？")
    decisions = [t["decision"] for t in tasks.values() if t.get("decision")]
    items = []
    def destination(kind, fallback):
        existing=docs.get(kind, [])
        if kind=="progress" and mode=="light" and not existing and docs.get("usage"):
            existing=docs["usage"]
        return d.get("targets",{}).get(kind,existing[0] if existing else fallback)

    def make(kind, filename, lines, wait=False):
        if lines:
            date=datetime.fromtimestamp(max(t["at"] for t in tasks.values()),
                                        ZoneInfo(d.get("zone","Asia/Shanghai"))).date()
            items.append({"kind":kind,"target":destination(kind,filename),
                "body":f"### {date}\n\n"+"\n".join("- "+x for x in lines), "await_user":wait})
    minor=completing and len(tasks)==1 and next(iter(tasks.values())).get("minor")
    if mode=="light" or minor:
        if current:
            summary.append(test_result(view,next(reversed(current.values()))))
            summary.extend(dict.fromkeys(t["run"] for t in current.values() if t.get("run")))
    summary.extend("下一步 · "+step for step in recommendations(current,view))
    make("progress","README.md" if mode=="light" else "docs/PROGRESS.md",
         summary+["未验证 · "+x for x in checks])
    if mode=="light" and Path(items[0]["target"]).name.casefold()=="readme.md":
        items[0]["body"]=items[0]["body"].split("\n\n",1)[1]

    # Only replace the exact, unique starter sentence. Never guess at custom prose.
    from pm_setup import STARTER
    from pm_planning import fresh
    verified=[t for t in current.values() if t.get("verified") and
              fresh(root,ctx,view["checks"][t["checks"][-1]])]
    readme=next((name for name in docs.get("usage",[]) if name.casefold()=="readme.md"),None)
    updates=d.get("updates",[]) if completing else []
    require(isinstance(updates,list),"文档补充建议应为列表")
    for row in updates:
        require(isinstance(row,dict) and set(row)<={"target","body","replace"},"核对补充文档的目标与正文")
        dest=safe_path(root,text(row,"target",512),True)
        content=read(dest).decode() if regular(dest) else ""
        require(text(row,"body",60000).strip() not in content,"目标已包含相同内容")
        if "replace" in row:
            require(content.count(text(row,"replace",60000))==1,"原文不存在或不唯一，需重新核对")
    if verified and not minor and readme and not any(x["target"]==readme for x in updates) and not any(
            x.get("replace")==STARTER and x["status"]!="filed" and
            (not completing or x.get("generated_version")!=x["version"] or x["status"]!="open"
             or x.get("sheet") or x.get("exports") or regular(draft_path(root/LOCAL,k,x["version"])))
            for k,x in view["items"].items()):
        try:
            placeholder=read(safe_path(root,readme,True)).decode().count(STARTER)==1
        except (OSError, ValueError):
            placeholder=False
        if placeholder:
            if items[0]["target"]==readme:
                items[0]["replace"]=STARTER
                items[0]["starter"]=True
            elif mode!="light":
                items.append(dict(kind="other",target=readme,replace=STARTER,starter=True,
                    body="已支持的功能\n\n"+"\n".join("- "+t["summary"] for t in verified)))
    if mode!="light" and not minor:
        make("test","docs/EVALUATION.md",tests+["未验证 · "+x for x in checks])
        make("decision","docs/DECISIONS.md",decisions)
        make("evidence","docs/evidence/"+next(iter(tasks))+".md",
             [evidence_text(k,e) for k,e in view["evidence"].items() if e["task"] in tasks])
    if mode=="portfolio":
        for kind, name in (("learning","LEARNING"),("contribution","CONTRIBUTIONS")):
            make(kind,"docs/"+name+".md",[t[kind] for t in tasks.values() if t.get(kind)],True)
    if mode=="light" and updates:
        require(len(updates)==1,"轻量模式只保留一条合并建议")
        items=[dict(updates[0],kind="progress")]
    else:
        items.extend(dict(row,kind="other") for row in updates)
    return batch(root,s,ctx,{"tasks":list(tasks),"items":items},completing=completing)


def backfill(root, s, ctx, cfg, d, now):
    require(d.get("tasks") or ("from" in d and "to" in d), "补录需要明确编号或起止日期")
    view = scoped(s,ctx)
    tasks, _, _, _ = selection(view,d,now)
    require(tasks and d.get("items"), "范围内无可补录来源或没有建议")
    require(all(not t.get("completion") or t.get("batch") for t in tasks.values()),
            "开发记录未经完成确认与整理，不能通过历史补录提前生成清单")
    allowed = {k:v["kinds"] for k,v in POLICY.items()}
    additions = []
    for spec in d["items"]:
        require(spec["kind"] in allowed[cfg["mode"]], "当前模式不支持此补录类型")
        p = safe_path(root, spec["target"], True)
        body = text(spec,"body",60000)
        if any(i["body"].strip()==body.strip() and i["target"]==spec["target"]
               for i in view["items"].values()) or (regular(p) and body.strip() in read(p).decode()):
            continue
        additions.append(spec)
    if not additions:
        return {"items":[], "reused":True}
    detail={"tasks":list(tasks),"mode":cfg["mode"],"items":additions}
    token=digest([cfg["project"],cfg["version"],ctx,tasks,detail])
    if "confirm" not in d:
        return {"preview":detail,"token":token}
    require(d["confirm"]==token,"补录方案已变化")
    return batch(root,s,ctx,detail, supplement=(cfg["mode"],now))


def evidence(root, state, ctx, d, now):
    task = text(d,"task")
    t = state["tasks"][task]
    require(t["context"]["branch"]==ctx["branch"], "证据必须属于当前分支")
    ev = {"task":task, "source":text(d,"source"), "summary":text(d,"summary"),
          "branch":ctx["branch"],"context":ctx, "files":t["files"]}
    for k in ("command","sample","expected","actual","unverified","milestone"):
        if k in d:
            ev[k] = text(d,k)
    changed = fingerprints(root,t["files"])
    ev["historical"] = changed != t["files"] or ctx != t["context"]
    dest = None
    if d.get("attachment"):
        p=safe_path(root,d["attachment"])
        require(p.suffix.lower() in (".png",".jpg",".jpeg",".txt",".md",".json",".pdf")
                and relevant(d["attachment"]), "请选择允许保存的脱敏附件")
        blob=read(p)
        ev.update(sha256=digest(blob), size=len(blob), attachment=d["attachment"])
        folder=root/LOCAL/"evidence"
        require(not folder.is_symlink(), "本地附件目录不可为软链接")
        dest=folder/(ev["sha256"]+p.suffix.lower())
        ev["local_copy"]=str(dest.relative_to(root))
    token=digest([ev,state["project"]])
    if dest:
        if "confirm" not in d:
            return {"preview":ev,"token":token}
        require(d.get("redacted") is True and token==d["confirm"], "先确认附件内容及脱敏范围，原文件变化需重审")
        folder.mkdir(exist_ok=True,mode=0o700)
        if regular(dest):
            require(read(dest)==blob, "本地证据副本变化")
        else:
            atomic(dest,blob)
    entries=state.setdefault("evidence",{})
    for key,e in entries.items():
        if e["token"]==token:
            return {"evidence":key,"reused":True}
    key="E%03d"%(len(entries)+1)
    entries[key]=dict(ev,at=now,token=token)
    return {"evidence":key, "historical":ev["historical"]}


def reminder(cfg, state, ctx, d, now, summary):
    mode=cfg["reminder"]["state"]
    require(d.get("project")==cfg["project"], "未能检查，项目身份有误")
    require(d.get("branch")==ctx["branch"], "未能检查，当前分支与设置不符")
    require(cfg["drafts"] and not state["intent"], "未能检查，记录不可读取或需恢复")
    if d.get("job"):
        require(cfg["reminder"].get("job")==d["job"],"未能检查，任务编号无效")
    due=cfg["reminder"].get("next_check")
    return {"state":mode, "checked":timestamp(now), "scheduled_for":due, "notify":mode=="active" and summary["can_review"],
            "text": summary["message"] if mode=="active" and summary["can_review"] else None}

