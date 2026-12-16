"""Branch-local requirements, dependencies, acceptance and live progress."""
from copy import deepcopy
import re

from pathlib import Path
from pm import digest, text, require
from pm_tracking import scoped, work_item, fingerprints

def descendants(work, seeds):
    affected=set(seeds)
    while True:
        more={k for k,w in work.items() if affected.intersection(w.get("depends",[]))}
        if more<=affected:
            return affected
        affected.update(more)


def validate(items):
    waiting=set(items)
    while waiting:
        free={k for k in waiting if not waiting.intersection(items[k].get("depends",[]))}
        require(free,"任务有循环依赖，请调整顺序")
        waiting-=free


def invalidate(s,affected,now):
    for key in affected:
        w=s["work"][key]
        if w["status"]!="cancelled":
            w.update(status="recheck",requires_retest=True,updated=now,revision=w["revision"]+1)
            w.pop("approval",None)


def build_plan(s,ctx,d,now):
    base=scoped(s,ctx)
    trial=deepcopy(s)
    changed=set()
    updates={}
    for table,prefix in (("requirements","Q"),("milestones","M")):
        entries=trial.setdefault(table,{})
        for spec in d.get(table,[]):
            code=text(spec,"id",40)
            require(re.fullmatch(prefix+r"[0-9]+",code),"使用 Q1 或 M1 等编号")
            key=ctx["branch"]+"@"+code
            old=entries.get(key,{})
            require(old.get("revision",0)==spec.get("revision",0),"计划版本变化")
            item={"title":text(spec,"title",300),"id":code,"branch":ctx["branch"],
                  "revision":old.get("revision",0)+1,"acceptance":text(spec,"acceptance"),
                  "updated":now}
            entries[key]=item
            updates[code]={k:v for k,v in item.items() if k!="updated"}
            if old:
                changed.update(k for k,w in base["work"].items()
                               if code in (w.get("requirement"),w.get("milestone")))
    existing=scoped(trial,ctx)
    ids={v["id"] for v in existing["requirements"].values()}
    mids={v["id"] for v in existing["milestones"].values()}
    for spec in d.get("work",[]):
        require("status" not in spec and "task" not in spec,"计划不能直接验收")
        if "id" in spec:
            changed.add(spec["id"])
        out=work_item(trial,ctx,dict(spec,status="planned"),now)
        w=out["work"]
        for k in ("depends","requirement"):
            if k in spec:
                w[k]=spec[k]
        require(w.get("requirement") in ids and w.get("milestone") in mids and
                w.get("acceptance"),"计划任务需要需求、里程碑与验收条件")
        updates[out["id"]]={k:v for k,v in w.items() if k not in ("created","updated")}
    require(updates,"没有计划变更")
    works=scoped(trial,ctx)["work"]
    for w in works.values():
        deps=w.get("depends",[])
        require(isinstance(deps,list) and all(k in works for k in deps),"依赖必须是同分支任务")
    validate(works)
    affected=descendants(works,changed)
    require(not any(x["work"] in affected and not x.get("closed") for x in base["sessions"].values()),
            "相关工作尚未结束，先保存中断记录")
    invalidate(trial,affected,now)
    preview={"changes":updates,"recheck":sorted(affected)}
    return trial, preview


def plan(s,cfg,ctx,d,now):
    base=scoped(s,ctx)
    trial,preview=build_plan(s,ctx,d,now)
    token=digest([cfg["project"],cfg["version"],ctx,base["work"],base["requirements"],
                  base["milestones"],preview])
    if "confirm" not in d:
        return {"preview":preview,"token":token}
    require(token==d["confirm"],"计划已变化，重新预览")
    s.update(trial)
    return {"applied":preview}


MANIFESTS = ("pyproject.toml", "requirements.txt", "uv.lock", "poetry.lock", "Pipfile.lock",
             "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock",
             "Cargo.toml", "Cargo.lock", "go.mod", "go.sum", "pom.xml")


def dependencies(root, files):
    """Watch package definitions at the root and above the files under test."""
    dirs = {p for name in files for p in Path(name).parents}
    names = [str(folder/name) for folder in sorted(dirs) for name in MANIFESTS
             if (root/folder/name).exists() or (root/folder/name).is_symlink()]
    return fingerprints(root, names)


def check_issue(root,ctx,c):
    # A commit records a snapshot. A new commit alone does not change a checked input.
    if c["context"]["branch"]!=ctx["branch"]:
        return "分支不符"
    if not c.get("files") or "dependencies" not in c:
        return "缺少文件或依赖快照，无法确认当前结果"
    for label,old,new in (("文件",c["files"],fingerprints(root,c["files"])),
                          ("依赖",c["dependencies"],dependencies(root,c["files"]))):
        changed=sorted(k for k in old.keys()|new.keys() if k not in old or k not in new
                       or old[k]!=new[k] or new[k]=="unverified")
        if changed:
            return label+"变化或无法核实 · "+"、".join(changed)
    return None


def fresh(root,ctx,c):
    return check_issue(root,ctx,c) is None


def confirmed(session,work):
    return bool(session.get("scope") and session.get("brief",{}).get("items")
                and session.get("approved_at") is not None
                and session.get("criteria")==work.get("acceptance"))


def scope_checks(checks,sid,session):
    return {k:c for k,c in checks.items() if session.get("scope")
            and c["session"]==sid and c.get("scope")==session["scope"]
            and c["work"]==session["work"] and c["criterion"]==session["criteria"]}


def resume_session(root,ctx,sid,session,work,checks):
    """A saved approval can carry over. A successful test still needs a comparison."""
    attempts=scope_checks(checks,sid,session)
    last=None
    action="inspect"
    if attempts:
        key=next(reversed(attempts))
        c=attempts[key]
        last={k:c[k] for k in ("at","sample","expected","actual","completed","pass","error",
              "exit","matched","counts","manual","source","unverified") if k in c}
        issue=check_issue(root,ctx,c)
        last.update(id=key,files=list(c["files"]),current=not issue,issue=issue)
        if not last["current"] or not c.get("completed") or c.get("error"):
            action="retest"
        elif not c["pass"]:
            action="investigate"
        else:
            action="compare"
    if not confirmed(session,work):
        action="reconfirm"
    if work["effective"]!="active":
        action="blocked"
    public={k:x for k,x in session.items() if k!="before"}
    return dict(public,checks=list(attempts),last_check=last,resume_action=action)


def work_issue(root,v,ctx,key):
    w=v["work"][key]
    if not w.get("tasks") or w.get("requires_retest"):
        return "缺少符合当前条件的记录"
    task=w["tasks"][-1]
    t=v["tasks"][task]
    if not t.get("verified") or not t.get("checks"):
        return "缺少验证依据"
    k=t["checks"][-1]
    c=v["checks"].get(k)
    session=v["sessions"].get(t.get("session"),{})
    if (not c or not c.get("completed") or not c["pass"] or c["work"]!=key
            or not confirmed(session,w) or c.get("scope")!=session["scope"]
            or c["criterion"]!=w.get("acceptance") or c["session"]!=t["session"]
            or bool(t.get("deferred"))!=(w["status"]=="partial")):
        return "无法核实本次批准范围或验收条件"
    return check_issue(root,ctx,c)


def board(root,v,ctx):
    works=v["work"]
    ongoing={x["work"]:x for x in v["sessions"].values() if not x.get("closed")}
    issues={k:work_issue(root,v,ctx,k) for k,w in works.items() if w["status"] in ("review","done","partial")}
    stale=descendants(works,{k for k,issue in issues.items() if issue})
    done={k for k,w in works.items() if w["status"]=="done" and k not in stale and w.get("approval")}
    groups={m["id"]:dict(title=m["title"],acceptance=m["acceptance"],tasks=[])
            for m in v["milestones"].values()}
    rows={}
    for k,w in works.items():
        missing=[x for x in w.get("depends",[]) if x not in done]
        state=w["status"]
        if state!="cancelled":
            if missing:
                state="waiting"
            elif k in stale or state=="done" and k not in done:
                state="recheck"
        rows[k]=dict(w,effective=state,waiting_for=missing)
        if issues.get(k):
            rows[k]["issue"]=issues[k]
        session=ongoing.get(k,{})
        if w["tasks"]:
            sid=v["tasks"][w["tasks"][-1]].get("session")
            closed=v["sessions"].get(sid,{})
            if closed.get("brief"):
                rows[k]["last_brief"]=closed["brief"]
            if state in ("partial","verify","recheck") and not session:
                session=closed
        brief=session.get("brief",{})
        if brief.get("deferred"):
            rows[k]["deferred"]=brief.get("deferred_effects",[])
            rows[k]["approved_effects"]=[item["effect"] for item in brief["items"]]
        group=w.get("milestone","未分类")
        groups.setdefault(group,dict(title=group,tasks=[]))["tasks"].append(k)
    def counts(keys):
        active=[k for k in keys if rows[k]["effective"]!="cancelled"]
        return {"total":len(active),"done":len(done.intersection(active))}
    for m in groups.values():
        m.update(counts(m["tasks"]))
        m["ready"]=bool(m["total"] and m["total"]==m["done"])
    priority={"high":0,"高":0,"low":2,"低":2}
    ready=sorted((k for k,w in rows.items() if w["effective"] in ("planned","active","recheck","verify","review")),
                 key=lambda k:({"active":0,"recheck":1,"verify":1,"planned":2,"review":3}[rows[k]["effective"]],
                               priority.get(rows[k].get("priority"),1),k))
    return dict(counts(rows),requirements={x["id"]:x for x in v["requirements"].values()},
                milestones=groups,tasks=rows,next=ready,
                blocked={k:w["waiting_for"] or w.get("blocker") for k,w in rows.items()
                         if w["effective"] in ("blocked","waiting")},
                interrupted={k:resume_session(root,ctx,k,x,rows[x["work"]],v["checks"])
                             for k,x in v["sessions"].items() if not x.get("closed")})


def accept(root,s,cfg,ctx,d,now):
    view=scoped(s,ctx)
    key=text(d,"id")
    w=view["work"][key]
    require(board(root,view,ctx)["tasks"][key]["effective"]=="review",
            "未满足验收条件，先检查依赖、代码和最新测试")
    task=view["tasks"][w["tasks"][-1]]
    checks=task["checks"][-1:]
    proposal={"id":key,"work":w,"checks":{k:view["checks"][k] for k in checks}}
    if task.get("outcomes"):
        proposal.update(brief=view["sessions"][task["session"]]["brief"],outcomes=task["outcomes"])
    token=digest([cfg["project"],cfg["version"],ctx,proposal])
    if "confirm" not in d:
        return {"preview":proposal,"token":token}
    require(d["confirm"]==token and d.get("accepted") is True,"需要对当前版本明确验收")
    w.update(status="done",approval=dict(token=token,checks=checks,at=now),
             updated=now,revision=w["revision"]+1)
    return {"accepted":key,"checks":checks}


def legacy_work(root,s,ctx,d,now):
    v=scoped(s,ctx)
    key=d.get("id")
    require(d.get("status")!="active","开发前先用 begin-task 展示需求，等用户确认")
    require(d.get("status")!="done","请使用 accept 依据实际验证逐项验收")
    require(not any(x in d for x in ("depends","requirement")),"需求和依赖变更使用 plan")
    if key:
        old=v["work"][key]
        if "acceptance" in d and d["acceptance"]!=old.get("acceptance"):
            old["requires_retest"]=True
        require(not any(x["work"]==key and not x.get("closed") for x in v["sessions"].values()),
                "先保存正在执行的工作")
        if old.get("requirement"):
            require(not any(x in d for x in ("title","acceptance","milestone","task")),"请通过 plan 修改计划")
        if d.get("status")=="review":
            require(not board(root,v,ctx)["tasks"][key]["waiting_for"],"前置任务未完成")
        if old["status"]=="done":
            require(d.get("status") in ("planned","cancelled"),"先明确重新打开或取消")
            old.pop("approval",None)
            old["requires_retest"]=True
            invalidate(s,descendants(v["work"],[key])-{key},now)
    return work_item(s,ctx,d,now)



def milestone(root,s,cfg,ctx,d,now):
    v=scoped(s,ctx)
    b=board(root,v,ctx)
    mid=text(d,"id")
    m=v["milestones"].get(ctx["branch"]+"@"+mid)
    require(m,"这只是任务分组或尚无此阶段。先核对计划，用 plan 登记阶段和验收标准。")
    group=b["milestones"][mid]
    rows=[]
    for key in group["tasks"]:
        w=b["tasks"][key]
        entries=[(k,c) for k,c in v["checks"].items() if c["work"]==key]
        row={"id":key,"task":w["title"],"acceptance":w["acceptance"],
             "requirement":b["requirements"].get(w.get("requirement")),
             "status":w["effective"],"revision":w["revision"],"attempts":[],
             "proof":w.get("approval"),"next":w.get("next"),
             "unverified":[v["tasks"][t]["unverified"] for t in w["tasks"][-1:]
                           if v["tasks"][t].get("unverified")]}
        for cid,c in entries:
            row["attempts"].append(dict(c,id=cid,historical=not fresh(root,ctx,c)))
        if w["effective"]=="partial":
            row["deferred"]=w["deferred"]
            row["follow_up"]="已批准部分验证通过，其余暂缓，等待用户决定"
        elif w["effective"] not in ("cancelled","done"):
            row["follow_up"]=("请先完成 "+", ".join(w["waiting_for"]) if w["waiting_for"] else
                              "核对验收结果" if w["effective"]=="review" else
                              w.get("blocker") or "补测或修复后重新检查")
        rows.append(row)
    evidence={k:e for k,e in v["evidence"].items()
              if v["tasks"][e["task"]].get("work") in group["tasks"]}
    proposal=dict(group=group,criteria=m["acceptance"],tasks=rows,evidence=evidence)
    token=digest([ctx["branch"],cfg["project"],mid,m["revision"],proposal])
    if "confirm" not in d:
        return {"preview":proposal,"token":token if group["ready"] else None,
                "accepted":bool(group["ready"] and m.get("accepted",{}).get("token")==token)}
    require(group["ready"] and token==d["confirm"] and d.get("accepted") is True,
            "需完成必要任务并明确核对当前里程碑标准")
    m["accepted"]={"at":now,"token":token,"basis":text(d,"basis")}
    s["receipts"].append(dict(action="milestone",milestone=mid,at=now,result="accepted",**{"basis":m["accepted"]["basis"]}))
    return {"accepted":mid,"basis":m["accepted"]["basis"]}

