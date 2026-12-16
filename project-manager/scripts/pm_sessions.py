"""Explicit work sessions. Execute approved test argv once, without a shell or stored raw output."""
import re
import shlex
import subprocess
from pm import (add_task, choice, context, digest, read, regular, require, safe_path,
                text, timestamp)
from pm_tracking import check_changes, scoped, relevant, work_item, evidence
from pm_planning import board, confirmed, dependencies, fresh, scope_checks


def test_counts(args,out,err):
    # Parse known runner summaries only. Do not store raw terminal output.
    if "unittest" in args:
        summary=re.findall(r"^Ran (\d+) tests? in ",err,re.M)
        if len(summary)!=1:
            return {"total":None,"valid":False,"summary":"未核实 unittest 用例数"}
        total=int(summary[0])
        counts={k:int(n) for k,n in re.findall(r"(skipped|errors|failures|expected failures|unexpected successes)=(\d+)",err)}
        skipped=counts.get("skipped",0)
        failures=sum(counts.values())-skipped-counts.get("expected failures",0)
        return dict(total=total,skipped=skipped,failed=failures,
                    valid=total>sum(counts.values()) and not failures,
                    summary=f"共 {total} 项，跳过 {skipped} 项，失败或异常 {failures} 项")
    if any(x.rsplit("/",1)[-1]=="pytest" for x in args):
        count={k:int(n) for n,k in re.findall(r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed)\b",out[-1200:])}
        passed=count.get("passed",0)
        return dict(count,valid=passed>0,summary="通过 "+str(passed)+" 项，跳过 "+str(count.get("skipped",0))+" 项")
    return None


def snapshot(root,names):
    require(isinstance(names,list) and 0<len(names)<=100, "列出本次检查覆盖的源码和测试文件")
    hashes={}
    for name in names:
        require(relevant(name),"排除隐私路径")
        f=safe_path(root,name)
        hashes[name]=digest(read(f)) if regular(f) else None
    require(any(hashes.values()),"没有可核实的文件")
    return hashes


def proposal(cfg, task, d, requirement):
    """Describe user-visible behaviour separately from how it will be built."""
    brief=d.get("brief")
    require(isinstance(brief,dict), "先说明用户要解决的问题、功能效果、做法和验收样例")
    require(set(brief)<={"need","items","excluded","assumptions","questions"},"请核对确认稿字段")
    items=brief.get("items")
    require(isinstance(items,list) and items,"逐项说明本次要实现的功能")
    plan=dict(project_goal=cfg.get("goal"),title=task["title"],acceptance=task["acceptance"],
              requirement=requirement,need=text(brief,"need"),items=[])
    for i,item in enumerate(items,1):
        require(isinstance(item,dict) and set(item)=={"effect","action","check"},
                "每项需提供用户可见效果、实施内容与验收样例")
        plan["items"].append(dict(id=i,effect=text(item,"effect"),
                                  action=text(item,"action"),check=text(item,"check")))
    for field in ("excluded","assumptions","questions"):
        if field in brief:
            plan[field]=text(brief,field)
    return plan


def describe(plan):
    lines=["**开发前确认 · "+plan["title"]+"**","我的理解是，"+plan["need"]]
    if plan.get("requirement"):
        lines.append("对应项目需求 · "+plan["requirement"]["title"])
    elif plan.get("project_goal") and plan["project_goal"]!=plan["need"]:
        lines.append("项目目标 · "+plan["project_goal"])
    for item in plan["items"]:
        lines.extend([f'{item["id"]}. {item["effect"]}',"   - 准备做的事 · "+item["action"],
                      "   - 验收样例 · "+item["check"]])
    if plan["acceptance"] not in [x["check"] for x in plan["items"]]:
        lines.append("任务验收条件 · "+plan["acceptance"])
    for k,label in (("excluded","本次不做"),("assumptions","暂时假设"),("questions","需要你确定")):
        if k in plan:
            lines.append(label+" · "+plan[k])
    lines.append("请先补充以上信息，我会更新方案再等你确认。" if "questions" in plan else
                 "可以按这个方案开始吗？也可以只批准其中几项，或直接改需求。")
    return "\n".join(lines)


def related_work(root,v,ctx,plan):
    """Check identity before creating work. Never grant approval from similarity."""
    def scope(brief):
        return {(i["effect"].strip(),i["check"].strip()) for i in brief["items"]}
    requested=scope(plan)
    related={}
    for key,w in v["work"].items():
        require(w["title"].strip()!=plan["title"].strip(),"已有同名任务 "+key+"，请核对原任务和当前验证")
        if w.get("acceptance")==plan["acceptance"]:
            related[key]=None
    for session in v["sessions"].values():
        brief=session.get("brief")
        if not brief:
            continue
        key=session["work"]
        previous=scope(brief)
        if requested & previous:
            require(not (requested<=previous and brief.get("acceptance")==plan["acceptance"]),
                    "已有相同效果和验收样例，请核对 "+key+" 的范围、代码和测试")
            related[key]=None
    if related:
        rows=board(root,v,ctx)["tasks"]
        return {k:rows[k]["effective"] for k in related}
    return {}


def begin(root,repo,s,cfg,ctx,d,now):
    """Preview without writing. A token binds the proposal, not the user's consent."""
    v=scoped(s,ctx)
    sid=d.get("session")
    wid=d.get("work")
    extra={"session"} if sid else {"work"} if wid else {"title","acceptance"}
    require(set(d)<={"brief","confirm","approved"}|extra,"核对任务编号与确认稿，勿混用不同任务")
    prior=None
    if sid:
        prior=v["sessions"][sid]
        require(not prior.get("closed"),"已结束的任务需重新预览")
        wid=prior["work"]
    if wid:
        require(cfg["drafts"],"仅对话时请直接说明本次任务，不恢复本地会话")
        w=v["work"][wid]
        require(sid or not any(r["work"]==wid and not r.get("closed") for r in v["sessions"].values()),
                "已有未收尾的工作，查阅上次确认范围")
        row=board(root,v,ctx)["tasks"][wid]
        require(w.get("acceptance") and row["effective"] not in ("cancelled","done","blocked","waiting"),
                "先核对验收条件、任务状态和依赖")
    else:
        w=dict(title=text(d,"title",300),acceptance=text(d,"acceptance"))
    requirement=v["requirements"].get(ctx["branch"]+"@"+w.get("requirement",""))
    plan=proposal(cfg,w,d,requirement)
    related=related_work(root,v,ctx,plan) if cfg["drafts"] and not wid else {}
    # Chat-only choices never grant a scan or a persistent work session.
    check,current=check_changes(root,repo,ctx,v) if cfg["drafts"] else ({},None)
    token=digest([cfg["project"],cfg["version"],ctx,wid,w,sid,prior,plan,related,current,len(v["sessions"])])
    if "confirm" not in d:
        require("approved" not in d,"先展示确认稿并等待用户选择")
        return dict(preview=plan,markdown=describe(plan),token=None if "questions" in plan else token,
                    previous=(prior or {}).get("brief"),related=related,waiting=True)
    require("questions" not in plan and d["confirm"]==token,"疑问未解决或方案、项目已变化，重新核对")
    selected=d.get("approved")
    require(isinstance(selected,list) and selected and
            all(type(k) is int and 1<=k<=len(plan["items"]) for k in selected) and
            len(set(selected))==len(selected),"请列出用户明确批准的功能编号")
    plan["deferred"]=[i["id"] for i in plan["items"] if i["id"] not in selected]
    plan["deferred_effects"]=[i["effect"] for i in plan["items"] if i["id"] not in selected]
    plan["items"]=[i for i in plan["items"] if i["id"] in selected]
    if not cfg["drafts"]:
        return dict(approved=plan,persisted=False)
    if not wid:
        wid=work_item(s,ctx,w,now)["id"]
        w=s["work"][wid]
    if not sid:
        sessions=s.setdefault("sessions",{})
        sid="S%03d"%(len(sessions)+1)
        prior=sessions[sid]=dict(branch=ctx["branch"],work=wid,context=ctx,started=now,
                                 before=current,mode=cfg["mode"],criteria=w["acceptance"])
    prior.update(brief=plan,scope=digest([token,selected]),approved_at=now)
    w.update(status="active",revision=w["revision"]+1,updated=now)
    w.pop("approval",None)
    return dict(session=sid,work=wid,criteria=w["acceptance"],approved=plan,
                previous_changes=check["needs_check"])


def verify(root,repo,s,cfg,ctx,d,now,persist):
    v=scoped(s,ctx)
    sid=text(d,"session")
    r=v["sessions"][sid]
    require(not r.get("closed"),"已结束")
    require(confirmed(r,v["work"][r["work"]]),"旧任务未确认需求，请用 begin-task 和原 session 核对后再继续")
    files=snapshot(root,d.get("files"))
    plan=dict(session=sid,work=r["work"],scope=r["scope"],files=files,context=ctx,dependencies=dependencies(root,files),
              branch=ctx["branch"],criterion=r["criteria"],sample=text(d,"sample"),
              expected=text(d,"expected"),unverified=d.get("unverified",""))
    if d.get("manual"):
        plan.update(source=text(d,"source"),actual=text(d,"actual"),manual=True,
                    verdict=choice(d,"verdict",["pass","fail"]))
    else:
        args=d.get("argv")
        require(isinstance(args,list) and args and all(isinstance(a,str) and a and "\0" not in a for a in args),
                "请逐项提供获准运行的命令")
        plan.update(argv=args,match=d.get("match",""),source="本地命令",manual=False)
        require(isinstance(plan["match"],str),"核对文本须为字符串")
    token=digest([cfg["project"],cfg["version"],plan,r,len(v["checks"])])
    if "confirm" not in d:
        return {"preview":plan,"token":token}
    require(token==d["confirm"],"命令、项目或文件变化，请重新核对")
    checks=s.setdefault("checks",{})
    cid="C%03d"%(len(checks)+1)
    c=checks[cid]=dict(plan,at=now,completed=False)
    c["pass"]=False
    persist()
    if plan["manual"]:
        ok=c["verdict"]=="pass"
    else:
        try:
            p=subprocess.run(plan["argv"],cwd=root,capture_output=True,stdin=subprocess.DEVNULL,timeout=120)
            match=plan["match"]
            matched=match in p.stdout.decode(errors="replace") if match else None
            c.update(exit=p.returncode,stdout_hash=digest(p.stdout),stderr_hash=digest(p.stderr),
                     matched=matched,actual="退出码 %s"%p.returncode+
                     (("，输出匹配" if matched else "，输出不符") if match else "，只检查了退出码"))
            ok=p.returncode==0 and matched is not False
            stats=test_counts(plan["argv"],p.stdout.decode(errors="replace"),p.stderr.decode(errors="replace"))
            if stats:
                c["counts"]=stats
                c["actual"]="退出码 %s，"%p.returncode+stats["summary"]+("，预期文本不匹配" if matched is False else "")
                ok=ok and stats["valid"]
        except (OSError,subprocess.TimeoutExpired) as ex:
            c.update(error=type(ex).__name__,actual="执行未完成")
            ok=False
    c.update(completed=True)
    clean=context(root,repo)==ctx and fresh(root,ctx,c)
    c["pass"]=bool(ok and clean)
    return {"check":cid,"result":c,"snapshot_unchanged":clean}


def compare_results(r,d,verified):
    brief=r.get("brief")
    if not brief:
        require(d.get("unverified"),"旧任务只能保存中断点，或先核对需求")
        return [],["旧任务缺少需求确认"]
    rows=d.get("outcomes")
    ids=[x["id"] for x in brief["items"]]
    require(isinstance(rows,list) and all(isinstance(x,dict) and type(x.get("id")) is int for x in rows)
            and sorted(x["id"] for x in rows)==ids,"逐项核对已批准的功能，不能遗漏、重复或加入未批准项")
    results=[]
    gaps=[]
    for item in brief["items"]:
        row=next(x for x in rows if x["id"]==item["id"])
        status=choice(row,"status",("pass","fail","unverified"))
        actual=text(row,"actual")
        if status!="pass":
            gaps.append(item["effect"]+" · "+actual)
        results.append(dict(id=item["id"],status=status,actual=actual))
    require(verified or gaps,"未取得当前范围的有效验证，不能全部标为通过")
    return results,gaps


def end(root,repo,s,cfg,ctx,d,now):
    v=scoped(s,ctx)
    sid=text(d,"session")
    r=v["sessions"][sid]
    require(not r.get("closed"),"请查原任务回执，不重复收尾")
    wid=r["work"]
    w=v["work"][wid]
    require(r["criteria"]==w["acceptance"],"验收条件变化")
    check,after=check_changes(root,repo,ctx,v)
    before=r["before"]
    delta={k for k in set(before)|set(after) if before.get(k)!=after.get(k)}
    results={k:c for k,c in v["checks"].items() if c["session"]==sid}
    latest=next(reversed(scope_checks(results,sid,r).values()),None)
    files=d.get("files",[])
    if latest:
        files=list(dict.fromkeys(files+list(latest["files"])))
    require(all(relevant(f) for f in files),"请排除私有文件")
    if files:
        snapshot(root,files)
    ok=bool(confirmed(r,w) and latest and latest.get("completed") and latest["pass"] and fresh(root,ctx,latest)
            and set(files)<=set(latest["files"]))
    reason=d.get("unverified") or (latest or {}).get("unverified")
    if not ok:
        require(reason,"缺少有效验证，说明失败、中断或未覆盖的范围")
    outcomes,gaps=compare_results(r,d,ok)
    deferred=r.get("brief",{}).get("deferred",[])
    if gaps:
        ok=False
        reason="；".join(dict.fromkeys(([reason] if reason else [])+gaps))
    test="；".join(k+" "+c.get("actual","检查中断")+("（符合）" if c["pass"] else "（未通过）")
                  for k,c in results.items()) or "未运行"
    data={k:d[k] for k in ("summary","resolves","decision","next","run","learning","contribution",
                            "cause","prevention","alternative","impact") if k in d}
    if ok and not deferred and not reason and "resolves" not in data and not latest.get("manual"):
        # Infer only an exact rerun of the failing check for this same work item.
        fixed=[]
        for previous in reversed(w["tasks"]):
            task=v["tasks"][previous]
            if task.get("verified") or not task.get("checks"):
                break
            failed=v["checks"][task["checks"][-1]]
            if (failed["pass"] or failed.get("error") or failed.get("manual")
                or set(task["files"])!=set(files)
                or any(failed.get(k)!=latest.get(k) for k in
                       ("work","criterion","argv","match","sample","expected"))):
                break
            fixed.append(previous)
        if fixed:
            data["resolves"]=fixed
    data.update(key="session/"+sid,files=files,test=test,basis="任务 "+wid+" · "+sid,
                unverified=reason,milestone=w.get("milestone"))
    require(not any(t["key"]==data["key"] for t in v["tasks"].values()),"任务键冲突")
    tid=add_task(root,dict(cfg,mode=r["mode"]),s,ctx,data,now)["task"]
    t=s["tasks"][tid]
    # The test result describes only the approved part. Full acceptance is separate.
    # Persist facts even if the user leaves before deciding whether development is finished.
    t.update(work=wid,session=sid,verified=ok,checks=list(results),outcomes=outcomes,deferred=deferred,
             completion="waiting" if ok else "unfinished")
    if d.get("minor") is True and ok and not deferred and len(outcomes)==1 and not any(
            t.get(k) for k in ("decision","learning","contribution","resolves","unverified","run")):
        t["minor"]=True
    for previous in w["tasks"]:
        old=v["tasks"][previous]
        if old.get("completion")=="waiting" and not old.get("batch"):
            old["completion"]="superseded"
    w.pop("requires_retest",None)
    refs=[]
    for cid,c in results.items():
        c["task"]=tid
        args=dict(task=tid,source=c["source"],summary=cid+" "+c.get("actual","检查中断"),
                  command=shlex.join(c["argv"]) if "argv" in c else "人工核验",
                  sample=c["sample"],expected=c["expected"],actual=c.get("actual","检查中断"),
                  unverified=c.get("unverified") or reason, milestone=w.get("milestone"))
        eid=evidence(root,s,ctx,{k:x for k,x in args.items() if x},now)["evidence"]
        ev=s["evidence"][eid]
        ev.update(check=cid,files=c["files"],context=c["context"],exit=c.get("exit"),
                  historical=not fresh(root,ctx,c),passed=c["pass"],at=c["at"])
        if "dependencies" in c:
            ev["dependencies"]=c["dependencies"]
        refs.append(eid)
    w["tasks"].append(tid)
    status="verify" if not ok else ("partial" if deferred else "review")
    w.update(status=status,revision=w["revision"]+1,updated=now)
    w.pop("next",None)
    if d.get("next"):
        w["next"]=t["next"]
    r.pop("before")
    r.update(task=tid,closed=now)
    return {"task":tid,"work":wid,"status":w["status"],"evidence":refs,
            "comparison":[dict(item,**row) for item,row in zip(r.get("brief",{}).get("items",[]),outcomes)],
            "deferred":deferred,"approved_scope_verified":ok,
            "unattributed":sorted((delta|set(check["needs_check"]))-set(files)),
            "ready_for_acceptance":ok and not deferred}

