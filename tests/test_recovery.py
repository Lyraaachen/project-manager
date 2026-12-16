"""Recovery scenarios use isolated projects, real file edits and fresh interpreters."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import unittest

import test_workflow as base
import pm


class Recovery(unittest.TestCase):
    setUp=base.Workflow.setUp
    call=base.Workflow.call
    approve=base.Workflow.approve
    begin=base.Workflow.begin
    finish=base.Workflow.finish
    create=base.Workflow.create
    bad=base.Workflow.bad
    git=base.Workflow.git

    def reopen(self):
        # Simulate the same local clock across processes, even on another test machine.
        program=("import json,sys;sys.path.insert(0,sys.argv[1]);import pm;"
                 "print(json.dumps(pm.run(sys.argv[2],'start',{},int(sys.argv[3]))))")
        out=subprocess.check_output([sys.executable,"-I","-B","-c",program,
                                     str(Path(pm.__file__).parent),str(self.root),str(self.now)])
        return json.loads(out)

    def init(self,mode="standard",git=False):
        self.root.mkdir()
        if git:
            self.git("init","-b","main")
        self.call("init",mode=mode,goal="只交接有效订单",drafts=True,github="none",reminder="off")

    def test_scoped_progress_and_invitation_are_read_only(self):
        self.init(git=True)
        self.orders()
        self.now+=6*pm.DAY
        ledger=self.root/".project-manager/state.json"
        before=ledger.read_bytes()
        here=self.reopen()
        self.assertIn("6 天",here["message"])
        self.assertIn("设置定时提醒",here["markdown"])
        self.git("symbolic-ref","HEAD","refs/heads/topic")
        other=self.reopen()
        self.assertIn("当前分支 topic",other["message"])
        self.assertNotIn("设置定时提醒",other["markdown"])
        self.assertFalse(other["board"]["tasks"])
        self.assertFalse(other["can_review"])
        self.assertEqual(ledger.read_bytes(),before)
        self.git("symbolic-ref","HEAD","refs/heads/main")
        self.call("invited")
        self.assertNotIn("设置定时提醒",self.reopen()["markdown"])

    def test_weekly_summary_does_not_queue_a_draft(self):
        self.init()
        sid=self.manifest()
        active=self.reopen()["markdown"]
        self.assertIn("本次已批准 · 只显示末四位",active)
        self.assertIn("按要求暂缓 · 按站点分组",active)
        self.verify_manifest(sid)
        self.finish(session=sid,summary="仅输出短编号")
        ledger=self.root/".project-manager/state.json"
        before=ledger.read_bytes()
        for _ in range(2):
            report=self.call("summarise",kind="week")
            self.assertFalse(report["written"])
            self.assertIn("仅输出短编号",report["markdown"])
        after=self.reopen()["markdown"]
        self.assertIn("已验证的批准项 · 只显示末四位",after)
        self.assertNotIn("已验证的批准项 · 按站点分组",after)
        self.assertEqual(before,ledger.read_bytes())
        self.assertTrue(base.confirm_development(self)["items"])

    def test_shared_rules_are_optional_and_clone_has_no_tracking(self):
        for mode in ("standard","portfolio","light"):
            self.root=self.base/mode
            preview=self.call("setup",**dict(self.options,mode=mode,git="none"))["preview"]["create"]
            self.create(mode=mode,git="none")
            rule=self.root/"AGENTS.md"
            if mode=="light":
                self.assertFalse(rule.exists())
                continue
            body=rule.read_text()
            self.assertEqual(body,preview["AGENTS.md"])
            for required in ("CSV demo","Import CSV","可选","已安装 $project-manager","已启用有效",
                             "无需为此额外安装或初始化","只读","明确确认","只执行获批","完工逐项核对",
                             "持续记录权限","仅一次或仅对话","异常处理规则","逐项预览","不上传私有数据"):
                self.assertIn(required,body)
            self.root=shutil.copytree(self.root,self.base/(mode+"-copy"),
                                      ignore=shutil.ignore_patterns(".project-manager"))
            self.assertFalse(self.reopen()["managed"])
            self.assertFalse((self.root/".project-manager").exists())

    def test_explicit_custom_template_and_omission(self):
        self.create(documents={"AGENTS.md":"Local team policy"},git="none")
        self.assertEqual((self.root/"AGENTS.md").read_text(),"Local team policy")
        self.root=self.base/"omit"
        self.create(git="none",include=["README.md",".gitignore"])
        self.assertFalse((self.root/"AGENTS.md").exists())
        self.assertEqual(self.reopen()["activity"]["phase"],"restored")

    def orders(self):
        sid=self.begin(title="剔除取消订单",acceptance="不发放给已取消的订单")["session"]
        (self.root/"orders.py").write_text('def active(rows):\n    return [x for x in rows if not x["cancelled"]]\n')
        self.approve("verify",session=sid,files=["orders.py"],sample="取消",expected="剔除取消订单",
                     argv=[sys.executable,"-B","-c","from orders import active; assert not active([{'cancelled':True}])"])
        self.finish(session=sid,summary="已剔除取消订单",next="交接清单脱敏",unverified="缺少状态列的旧数据")
        base.confirm_development(self)

    def manifest(self):
        args=dict(title="生成交接名单",acceptance="隐藏个人信息",brief=dict(
            need="匿名交接物资",excluded="不能含手机号",
            items=[dict(effect="只显示末四位",action="截取编号",check="AB-9712 显示为 9712"),
                   dict(effect="按站点分组",action="分类",check="不同站点分别列出")]))
        p=self.call("begin-task",**args)
        sid=self.call("begin-task",confirm=p["token"],approved=[1],**args)["session"]
        (self.root/"export.py").write_text('def manifest(rows):\n    return [x["id"][-4:] for x in rows]\n')
        return sid

    def verify_manifest(self,sid):
        return self.approve("verify",session=sid,files=["export.py"],sample="AB-9712",expected="9712",
             argv=[sys.executable,"-B","-c","from export import manifest; assert manifest([{'id':'AB-9712'}])==['9712']"])

    def test_handoff_supersedes_unlinked_suggestion_preserves_history(self):
        self.init()
        self.orders()
        self.assertIn("交接清单脱敏",self.reopen()["markdown"])
        self.now+=pm.DAY
        sid=self.manifest()
        self.verify_manifest(sid)
        self.finish(session=sid,summary="编号显示末四位")
        view=self.reopen()
        self.assertNotIn("交接清单脱敏",view["markdown"])
        self.assertEqual(view["report"]["sources"]["T001"]["next"],"交接清单脱敏")
        self.assertFalse(view["report"]["next_steps"])
        self.assertEqual(len(view["report"]["evidence"]),2)
        self.assertEqual(view["board"]["tasks"]["W002"]["effective"],"partial")
        self.assertIn("按站点分组",view["markdown"])
        self.assertNotIn("下一步",view["markdown"])
        self.assertNotIn("交接清单脱敏",self.call("summarise",kind="week",**{"from":"2026-12-01","to":"2026-12-31"})["markdown"])

    def test_latest_hint_cannot_reopen_deferred_or_cancelled_or_displace_plan(self):
        self.init()
        sid=self.manifest()
        self.verify_manifest(sid)
        self.finish(session=sid,summary="仅输出短编号",next="按站点分组")
        self.assertFalse(self.reopen()["report"]["next_steps"])
        self.call("work",title="导出二维码",status="cancelled")
        self.call("record",key="a",summary="检查完毕",test="无",basis="人工",next="导出二维码")
        self.assertNotIn("下一步",self.reopen()["markdown"])
        self.call("work",title="独立任务",acceptance="验收条件")
        self.assertIn("下一步 · 独立任务",self.reopen()["markdown"])

    def test_resume_after_test_without_finish_across_modes(self):
        for mode in ("light","standard","portfolio"):
            self.root=self.base/mode
            self.init(mode)
            self.orders()
            self.now+=4*pm.DAY
            sid=self.manifest()
            pre=self.reopen()
            self.assertEqual(pre["settings"]["goal"],"只交接有效订单")
            self.assertEqual(pre["settings"]["mode"],mode)
            self.assertEqual(pre["board"]["interrupted"][sid]["resume_action"],"inspect")
            self.assertIn("export.py",pre["changes"]["needs_check"])
            self.assertTrue(pre["report"]["pending"])
            self.assertEqual(pre["report"]["not_verified"]["T001"],"缺少状态列的旧数据")
            check=self.verify_manifest(sid)
            state=self.root/".project-manager/state.json"
            before=state.read_bytes()
            current=self.reopen()
            self.assertEqual(state.read_bytes(),before)
            resumed=current["board"]["interrupted"][sid]
            self.assertEqual(resumed["brief"]["deferred"],[2])
            self.assertEqual(resumed["brief"]["items"][0]["check"],"AB-9712 显示为 9712")
            self.assertEqual(resumed["resume_action"],"compare")
            self.assertEqual(resumed["last_check"]["id"],check["check"])
            self.assertTrue(resumed["last_check"]["current"])
            self.assertEqual(resumed["last_check"]["expected"],"9712")
            self.assertEqual(resumed["last_check"]["files"],["export.py"])
            self.assertIn("核对后收尾",current["markdown"])
            self.finish(session=sid,summary="短编号已验证")
            after=self.reopen()["board"]
            self.assertFalse(after["interrupted"])
            self.assertEqual(after["tasks"]["W002"]["last_brief"],resumed["brief"])
            self.assertEqual(len(self.call("list")["ledger"]["checks"]),2)
            self.bad("finish-task",session=sid,summary="重复保存")

    def test_latest_attempt_must_be_complete_for_this_scope(self):
        self.init()
        sid=self.manifest()
        self.verify_manifest(sid)
        failed=self.approve("verify",session=sid,files=["export.py"],sample="AB-9712",expected="全编号",
                            argv=[sys.executable,"-B","-c","import sys; sys.exit(3)"])
        session=self.reopen()["board"]["interrupted"][sid]
        self.assertEqual(session["resume_action"],"investigate")
        self.assertEqual(session["last_check"]["exit"],3)
        self.assertEqual(session["checks"],["C001",failed["check"]])
        self.assertIn("退出码 3",self.reopen()["markdown"])
        path=self.root/".project-manager/state.json"
        state=json.loads(path.read_bytes())
        state["checks"][failed["check"]].update(completed=False)
        path.write_text(json.dumps(state))
        self.assertEqual(self.reopen()["board"]["interrupted"][sid]["resume_action"],"retest")
        args=dict(session=sid,brief=dict(need="变更",items=[dict(effect="只显示两位",action="截取",check="12")]))
        self.call("begin-task",**args,approved=[1],confirm=self.call("begin-task",**args)["token"])
        item=self.reopen()["board"]["interrupted"][sid]
        self.assertEqual(item["resume_action"],"inspect")
        self.assertIsNone(item["last_check"])
        self.assertFalse(item["checks"])
        self.bad("finish-task",session=sid,outcomes=[dict(id=1,status="pass",actual="两位")],summary="误判")

    def test_older_unconfirmed_session_is_not_authority(self):
        self.init()
        sid=self.manifest()
        self.verify_manifest(sid)
        path=self.root/".project-manager/state.json"
        state=json.loads(path.read_bytes())
        for k in ("scope","brief","approved_at"):
            state["sessions"][sid].pop(k)
        path.write_text(json.dumps(state))
        item=self.reopen()["board"]["interrupted"][sid]
        self.assertEqual(item["resume_action"],"reconfirm")
        self.assertFalse(item["last_check"])
        self.bad("verify",session=sid,files=["export.py"],argv=["echo","ok"],sample="A",expected="A")

    def test_partial_work_must_be_rechecked_after_dependency_change_and_rollback(self):
        self.init()
        sid=self.manifest()
        self.verify_manifest(sid)
        lock=self.root/"uv.lock"
        lock.write_text("version = 1")
        stale=self.reopen()["board"]["interrupted"][sid]
        self.assertEqual(stale["resume_action"],"retest")
        self.assertIn("uv.lock",stale["last_check"]["issue"])
        self.bad("finish-task",session=sid,summary="不能跳过复测",
                 outcomes=[dict(id=1,status="pass",actual="旧测试")])
        self.verify_manifest(sid)
        self.finish(session=sid,summary="短编号已验证")
        lock.write_text("version = 2")
        b=self.reopen()["board"]["tasks"]["W001"]
        self.assertEqual(b["effective"],"recheck")
        self.assertIn("uv.lock",b["issue"])
        lock.write_text("version = 1")
        self.assertEqual(self.reopen()["board"]["tasks"]["W001"]["effective"],"partial")
        (self.root/"export.py").write_text('def manifest(rows): return [x["id"] for x in rows]\n')
        status=self.reopen()
        self.assertIn("export.py",status["changes"]["needs_check"])
        self.assertIn("复测只显示末四位",status["markdown"])
        self.assertNotIn("复测按站点分组",status["markdown"])
        self.assertIn("历史",status["markdown"])
        self.assertEqual(status["board"]["done"],0)
        self.bad("accept",id="W001")

    def test_real_git_branch_checkout_and_revert(self):
        self.init(git=True)
        self.git("config","user.name","Tester")
        self.git("config","user.email","tester@example.invalid")
        path=self.root/"orders.py"
        old="def active(rows): return rows\n"
        path.write_text(old)
        self.git("add","orders.py")
        self.git("commit","-m","base")
        self.git("branch","other")
        self.orders()
        self.approve("accept",id="W001",accepted=True)
        self.git("add","orders.py")
        self.git("commit","-m","filter")
        self.assertEqual(self.reopen()["board"]["done"],1)
        self.git("switch","-q","other")
        other=self.reopen()
        self.assertFalse(other["board"]["tasks"])
        self.assertFalse(other["report"]["pending"])
        self.assertFalse(other["report"]["sources"])
        self.git("switch","-q","main")
        self.assertEqual(self.reopen()["board"]["done"],1)
        self.git("revert","--no-edit","HEAD")
        reverted=self.reopen()
        self.assertEqual(path.read_text(),old)
        self.assertEqual(reverted["board"]["done"],0)
        self.assertIn("orders.py",reverted["board"]["tasks"]["W001"]["issue"])
        self.assertIn("orders.py",reverted["changes"]["needs_check"])
        self.assertNotIn("交接清单脱敏",reverted["markdown"])
        self.assertFalse(reverted["report"]["next_steps"])

    def test_unverified_implementation_before_planned_work(self):
        self.init()
        self.call("work",title="定期统计",acceptance="统计本月",priority="high")
        sid=self.manifest()
        self.finish(session=sid,status="unverified",files=["export.py"],
                    summary="已写好编号截取",unverified="尚未运行",next="再写一遍导出")
        now=self.reopen()
        self.assertEqual(now["board"]["next"][0],"W002")
        self.assertIn("下一步 · 补测只显示末四位",now["markdown"])
        self.assertNotIn("再写一遍导出",now["markdown"])
        self.assertEqual(now["board"]["tasks"]["W002"]["effective"],"verify")

    def test_duplicate_and_similar_work_do_not_share_approval(self):
        self.init()
        self.orders()
        self.approve("accept",id="W001",accepted=True)
        old=self.reopen()["board"]["tasks"]["W001"]
        same=dict(title=old["title"],acceptance=old["acceptance"],
                  brief=dict(need="过滤",items=old["last_brief"]["items"]))
        same["brief"]["items"]=[{k:v for k,v in item.items() if k!="id"} for item in same["brief"]["items"]]
        self.bad("begin-task",**same)
        self.bad("begin-task",**dict(same,title="移除已取消的订单"))
        changed=dict(need="过滤",items=[dict(effect="剔除已退款订单",action="新增判断",check="退款不显示")])
        new=dict(same,title="剔除已退款订单",brief=changed)
        preview=self.call("begin-task",**new)
        self.assertTrue(preview["waiting"])
        self.assertEqual(preview["related"],{"W001":"done"})
        self.assertEqual(self.reopen()["board"]["total"],1)
        sid=self.call("begin-task",**new,approved=[1],confirm=preview["token"])["session"]
        self.bad("begin-task",**new)
        self.bad("begin-task",**dict(new,title="退款过滤"))
        b=self.reopen()["board"]
        self.assertEqual(b["total"],2)
        self.assertEqual(list(b["interrupted"]),[sid])

    def test_missing_legacy_evidence_is_unknown_not_done(self):
        self.init()
        self.orders()
        self.approve("accept",id="W001",accepted=True)
        path=self.root/".project-manager/state.json"
        old=json.loads(path.read_bytes())
        old["checks"]["C001"].pop("dependencies")
        path.write_text(json.dumps(old))
        before=path.read_bytes()
        result=self.reopen()
        self.assertEqual(result["board"]["done"],0)
        self.assertIn("缺少",result["board"]["tasks"]["W001"]["issue"])
        self.assertIn("T001",result["report"]["sources"])
        self.assertEqual(before,path.read_bytes())
