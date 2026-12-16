"""Dated local drafts. No publication, raw logs, guessed impact or generated first-person claims."""
from datetime import datetime,timedelta,date
from zoneinfo import ZoneInfo
from pm import text, require, choice
from pm_tracking import report, test_result, recommendations

TITLES={"day":"日报","week":"周报","month":"月度复盘","milestone":"里程碑复盘","decision":"技术决策",
        "incident":"问题复盘","learning":"学习记录","portfolio":"作品集案例","cv":"简历素材","interview":"面试准备"}


def period(d,now):
    tz=ZoneInfo(d.get("zone","Asia/Shanghai"))
    today=datetime.fromtimestamp(now,tz).date()
    if "from" in d or "to" in d:
        require(d.get("from") and d.get("to"),"请同时指定起止日期")
        return d
    anchor=date.fromisoformat(d.get("anchor",today.isoformat()))
    kind=d["kind"]
    start=end=anchor
    if kind=="week":
        start=anchor-timedelta(days=anchor.weekday())
        end=start+timedelta(days=6)
    elif kind=="month":
        start=anchor.replace(day=1)
        end=(start+timedelta(days=32)).replace(day=1)-timedelta(days=1)
    elif kind!="day":
        return d
    return dict(d,**{"from":start.isoformat(),"to":min(end,today).isoformat()})


def summarise(root,v,ctx,cfg,d,now):
    kind=choice(d,"kind",TITLES)
    query=period(d,now)
    if kind=="milestone":
        mid=text(d,"milestone")
        query=dict(query,tasks=[k for k,t in report(v,query,now)["sources"].items() if t.get("milestone")==mid])
    facts=report(v,query,now)
    selected=facts["sources"]
    items=[r for r in facts["confirmed"] if set(r["sources"])<=set(selected)]
    scope=facts["period"]
    if scope[0]=="0001-01-01":
        scope[0]="最早可查记录"
    lines=["# "+TITLES[kind]+" · "+scope[0]+" 至 "+scope[1]]
    gaps=[]
    def section(title,entries):
        if entries:
            lines.extend(["","## "+title,""])
            lines.extend("- "+e for e in dict.fromkeys(entries))
    public=kind in ("portfolio","interview","cv")
    if public or kind=="learning":
        roles=[i for i in items if i["kind"]=="contribution"]
        learn=[i for i in items if i["kind"]=="learning"]
        results=[i for i in items if i["kind"] in ("progress","decision","test","evidence")]
        def cite(r):
            return r["text"].strip()+" 〔"+r["id"]+" · "+", ".join(r["sources"])+"〕"
        if public:
            section("已审核的项目结果与取舍",[cite(r) for r in results])
            section("经本人确认的贡献",[cite(r) for r in roles])
            if not roles:
                gaps.append("请本人说明具体负责的部分和 AI 协助范围，暂不生成个人成果表述。")
            if not results:
                gaps.append("缺少已审核的项目结果。")
            links=[(a,b) for a in roles for b in results if set(a["sources"])&set(b["sources"])]
            if not links:
                gaps.append("找不到能相互印证的贡献与成果，请核对来源。")
            if kind=="cv":
                section("可供改写的简历要点",[cite(a)+"\n\n  对应项目记录 "+cite(b) for a,b in links])
            if kind=="interview":
                section("可追问的问题",[b["id"]+" 涉及哪些备选方案？为什么选择当前做法？怎样证明结果？"
                                   for a,b in links if b["kind"]=="decision"])
            if not any(r["kind"] in ("test","evidence") for r in results):
                gaps.append("缺少已审核的测试依据，不能推断性能或业务提升。")
        if kind!="cv":
            section("本人确认的收获",[cite(r) for r in learn])
            if not learn and kind=="learning":
                gaps.append("还没有本人确认的学习内容。请回顾遇到的难题和下次的做法。")
    else:
        # Private reviews can use work records while the wording awaits approval.
        # Never reuse rejected copy or turn local notes into a public claim.
        rejected={k for x in v["items"].values() if x["status"]=="rejected" and
                  x["kind"]=="progress" for k in x["tasks"]}
        tasks={k:t for k,t in selected.items() if k not in rejected}
        current={k:t for k,t in tasks.items() if k not in facts["resolved"]}
        if kind=="decision":
            section("已确认的技术决策",[r["text"] for r in items if r["kind"]=="decision"])
            section("待核实的技术决策",[t["decision"]+"。备选方案 "+t.get("alternative","待补充")+
                      "。影响 "+t.get("impact","待确认") for t in tasks.values() if not t.get("batch") and t.get("decision")])
        elif kind=="incident":
            section("问题与处理",[t["summary"]+"。根因 "+t.get("cause","待查")+"。"+test_result(v,t)
                  +"。预防 "+t.get("prevention","待补充") for t in tasks.values()
                  if t.get("cause") or t.get("resolves") or t.get("verified") is False])
        else:
            section("本期工作与验证",[t["summary"].rstrip("。")+" · "+test_result(v,t)
                       for t in current.values()])
            section("已更新的文档",[r["target"] for r in items])
            section("取舍与影响",[r["text"] for r in items if r["kind"]=="decision"]+
                    [t["decision"]+"。"+t.get("impact","影响待核对") for t in tasks.values()
                     if t.get("decision") and not t.get("batch")])
            steps=recommendations(current,v)
            if kind in ("day","week","month","milestone"):
                zone=ZoneInfo(query.get("zone","Asia/Shanghai"))
                for session in v["sessions"].values():
                    if session.get("closed"):
                        continue
                    w=v["work"][session["work"]]
                    started=datetime.fromtimestamp(session["started"],zone).date().isoformat()
                    if kind=="milestone" and w.get("milestone")!=d["milestone"]:
                        continue
                    if query.get("from","0001-01-01")<=started<=scope[1]:
                        brief=session.get("brief",{})
                        title="、".join(i["effect"] for i in brief["items"]) if brief.get("deferred") else w["title"]
                        steps.insert(0,"继续"+title)
            section("下一步",steps)
        section("已解决的问题",[tasks[k]["summary"]+" → "+v["tasks"][fix]["summary"]+"（复测通过）"
                         for k,fix in facts["resolved"].items() if k in tasks and fix not in rejected])
        section("仍需验证",[msg for k,msg in facts["not_verified"].items() if k in tasks])
        section("待审核或补充的文档",[r["target"] for r in facts["pending"].values()])
    if len(items)<len(facts["confirmed"]):
        gaps.append("有跨期合并条目，未将整条内容归入本期。")
    if not selected:
        gaps.append("当前范围没有可查任务。")
    section("待补充或核实",gaps)
    return {"markdown":"\n".join(lines) if selected and len(lines)>1 else "",
            "period":scope,"tasks":list(selected),"confirmed":[r["id"] for r in items],
            "earlier_pending":facts["earlier_pending"],"gaps":gaps,"written":False}



def schedule(root,v,ctx,cfg,d,now):
    """Calculate a preview only. An external scheduler is authoritative."""
    import re
    from pathlib import Path
    from zoneinfo import ZoneInfoNotFoundError
    try:
        zone=ZoneInfo(text(d,"zone"))
    except ZoneInfoNotFoundError:
        raise ValueError("请提供有效时区")
    wall=text(d,"time")
    require(re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",wall),"需要 24 小时制 HH:MM")
    days=d.get("weekdays",list(range(1,8)))
    require(days and isinstance(days,list) and all(type(x) is int and 1<=x<=7 for x in days),"星期范围 1–7")
    require(cfg["drafts"],"没有长期草稿权限，只能另设普通提醒")
    local=datetime.fromtimestamp(now,zone)
    for n in range(9):
        day=local.date()+timedelta(days=n)
        if day.isoweekday() in days:
            at=datetime.fromisoformat(day.isoformat()+"T"+wall).replace(tzinfo=zone)
            if at.timestamp()>now:
                require(datetime.fromtimestamp(at.timestamp(),zone)==at and
                        at.utcoffset()==at.replace(fold=1).utcoffset(),"夏令时切换，请向调度器核对")
                break
    current=cfg["reminder"]
    return {"scheduled":False,"existing_job":current.get("job"),"expected_next":at.isoformat(),
            "zone":zone.key,"weekdays":sorted(set(days)),"time":wall,"root":str(root),
            "script":str(Path(__file__).with_name("pm.py")),"action":"reminder",
            "params":{"project":cfg["project"],"branch":ctx["branch"]},"channel":"Codex",
            "notify_only_if_due":True}



def dashboard(result):
    b=result["board"]
    cfg=result["settings"]
    headings={"active":"正在做","blocked":"已阻塞","verify":"待验证","recheck":"需复核"}
    facts=result["report"]
    light=cfg["mode"]=="light"
    lines=[]
    current=[t for key,t in facts["sources"].items() if key not in facts["resolved"]]
    if current:
        last=current[-1]
        row=b["tasks"].get(last.get("work"),{})
        historical=row.get("effective") in ("recheck","waiting","cancelled")
        lines.append(("历史记录（当前状态待核对）" if historical else "上次记录")+" · "+last["summary"])
        if light and last.get("run"):
            lines.append("运行方式 · "+last["run"])
    sessions={x["work"]:x for x in b["interrupted"].values()}
    for key,w in b["tasks"].items():
        status=w["effective"]
        if w.get("deferred"):
            lines.append("按要求暂缓 · "+"、".join(w["deferred"]))
            if status=="partial":
                lines.append("已验证的批准项 · "+"、".join(w["approved_effects"]))
        if key in sessions:
            session=sessions[key]
            action=session["resume_action"]
            guidance={"inspect":"先核对已改内容和未验证范围","compare":"已有通过的检查，逐项核对后收尾",
                      "retest":"结果不完整或已失效，需复测","investigate":"检查未通过，先核对原因",
                      "reconfirm":"缺少有效确认，先核对需求","blocked":"暂停，先核实前置条件"}
            title="、".join(w.get("approved_effects",[])) or w["title"]
            label="本次已批准" if w.get("deferred") else "正在做"
            if action in ("blocked","reconfirm"):
                label="待核实"
            lines.append(label+" · "+title+" · "+guidance[action])
            c=session["last_check"]
            if c and action in ("compare","investigate"):
                lines.append("上次检查 · "+c["sample"]+" · "+c["actual"])
            continue
        if status not in headings:
            continue
        reason="，"+w["blocker"] if status=="blocked" else "，"+w["issue"] if w.get("issue") else ""
        label="、".join(w.get("approved_effects",[])) or w["title"]
        lines.append(headings[status]+" · "+label+reason)
    for issue in dict.fromkeys(facts["not_verified"].values()):
        lines.append("仍需验证 · "+issue)
    next_step=None
    if b["next"]:
        t=b["tasks"][b["next"][0]]
        status=t["effective"]
        if status=="recheck":
            next_step="复测"+("、".join(t.get("approved_effects",[])) or t["title"])
        elif status=="planned":
            next_step=t["title"]
        elif status=="verify":
            next_step="补测"+("、".join(t.get("approved_effects",[])) or t["title"])
        elif status=="review" and not light and any(b["next"][0] in w["waiting_for"] for w in b["tasks"].values()):
            next_step="确认「"+t["title"]+"」是否符合要求"
    if not next_step and not b["interrupted"] and facts["next_steps"]:
        next_step=facts["next_steps"][-1]
    if next_step:
        lines.append("下一步 · "+next_step)
    if not light and b["total"]:
        awaiting=sum(w["effective"]=="review" for w in b["tasks"].values())
        lines.append(f'已验收 {b["done"]}/{b["total"]} 项任务。'+
                     (f'另有 {awaiting} 项通过验证，待验收。' if awaiting else ""))
    if not light and result["document_checks"]:
        lines.append("可核对的文档 · "+"、".join(x["target"] for x in result["document_checks"]))
    if result["message"]!="暂无待审核的项目记录。":
        lines.append(result["message"])
    return "\n".join(lines) or cfg.get("goal","可以继续当前工作。")
