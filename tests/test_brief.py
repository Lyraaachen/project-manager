"""Simulated human decisions. Check files, recorded scope and real verification."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

import test_workflow as base
import pm

BRIEF=dict(need="财务核对金额时，只需要筛选出的订单，避免泄露其他订单。",
           items=[dict(effect="仅下载筛选结果",action="复用表格导出，按当前筛选取数",check="筛到 A，表格只有 A"),
                  dict(effect="自定义文件名",action="下载前允许输入文件名",check="输入三月得到三月.xlsx")],
           excluded="不改原订单和用户权限",assumptions="沿用 Excel 格式")
ADHOC=dict(title="对账导出",acceptance="导出所选订单并可命名",brief=BRIEF)


class BeforeCoding(unittest.TestCase):
    setUp=base.Workflow.setUp
    call=base.Workflow.call
    approve=base.Workflow.approve
    create=base.Workflow.create
    git=base.Workflow.git
    bad=base.Workflow.bad

    def snapshot(self):
        return {str(p.relative_to(self.root)):(p.read_bytes(),p.stat().st_mtime_ns)
                if p.is_file() else None for p in self.root.rglob("*")}

    def start(self,ids=(1,2),**options):
        args=options or ADHOC
        p=self.call("begin-task",**args)
        self.assertTrue(p["waiting"])
        return self.call("begin-task",**args,approved=list(ids),confirm=p["token"])

    def check(self,sid):
        return self.approve("verify",session=sid,files=["README.md"],argv=[sys.executable,
                            "-I","-B","-c","from pathlib import Path; print(Path('README.md').read_text())"],
                            match="CSV demo",sample="示例项目",expected="输出项目名")

    def outcomes(self,*ids):
        return [dict(id=i,status="pass",actual="测试样例符合预期") for i in ids]

    def test_no_write_before_decision_cli_all_modes(self):
        for mode in ["light","standard","portfolio"]:
            with self.subTest(mode=mode):
                self.root=self.base/mode
                self.create(mode=mode,git="none")
                initial=self.snapshot()
                cmd=[sys.executable,"-I","-B",pm.__file__,"--root",str(self.root),"begin-task"]
                raw=subprocess.check_output(cmd,input=json.dumps(ADHOC),text=True)
                p=json.loads(raw)
                self.assertTrue(p["waiting"])
                self.assertNotIn("session",p)
                for s in [BRIEF["need"],BRIEF["assumptions"],BRIEF["excluded"],*BRIEF["items"][0].values()]:
                    self.assertIn(s,p["markdown"])
                self.bad("begin-task",title="X",acceptance="Y")
                self.bad("begin-task",**ADHOC,approved=[1])
                for ids in [[],True,[True],[1,1],[0],[3],["1"]]:
                    self.bad("begin-task",**ADHOC,approved=ids,confirm=p["token"])
                self.bad("work",title="导出",status="active")
                self.assertEqual(initial,self.snapshot())
                self.now+=3600
                started=self.call("begin-task",**ADHOC,confirm=p["token"],approved=[1,2])
                self.assertIn(started["session"],self.call("start")["board"]["interrupted"])
                self.bad("begin-task",**ADHOC,confirm=p["token"],approved=[1,2])

    def test_new_project_preview_never_starts_development(self):
        params=dict(self.options,git="none")
        setup=self.call("setup",**params)
        self.assertFalse(self.root.exists())
        self.assertIn("AGENTS.md",setup["preview"]["create"])
        self.call("setup",**params,confirm=setup["token"])
        initial=self.snapshot()
        args=dict(work="W001",brief=BRIEF)
        self.bad("begin-task",**args,approved=[1],confirm=setup["token"])
        p=self.call("begin-task",**args)
        self.assertEqual(p["preview"]["project_goal"],params["goal"])
        self.assertEqual(p["preview"]["requirement"]["acceptance"],params["acceptance"])
        self.assertFalse(self.call("start")["board"]["interrupted"])
        self.assertEqual(initial,self.snapshot())

    def test_unresolved_question_cannot_start(self):
        self.create(git="none")
        initial=self.snapshot()
        p=dict(ADHOC,brief=dict(BRIEF,questions="多页订单只导出当前页吗？"))
        self.assertIsNone(self.call("begin-task",**p)["token"])
        self.bad("begin-task",**p,confirm=None,approved=[1])
        self.bad("begin-task",**dict(ADHOC,brief=dict(BRIEF,need=" ")))
        self.bad("begin-task",**dict(ADHOC,brief=dict(BRIEF,items=[])))
        self.bad("begin-task",**dict(ADHOC,brief=dict(BRIEF,items=[dict(action="改代码")])))
        self.assertEqual(initial,self.snapshot())

    def test_modified_brief_or_source_invalidates_previous_preview(self):
        self.create(git="none")
        initial=self.snapshot()
        old=self.call("begin-task",**ADHOC)["token"]
        for key in ("need","assumptions","excluded","action","effect","check"):
            new=deepcopy(ADHOC)
            field=new["brief"] if key in new["brief"] else new["brief"]["items"][0]
            field[key]+="，范围变化"
            self.bad("begin-task",**new,confirm=old,approved=[1,2])
            self.assertNotEqual(self.call("begin-task",**new)["token"],old)
        self.assertEqual(self.snapshot(),initial)
        (self.root/"order.py").write_text("# 用户手改")
        self.bad("begin-task",**ADHOC,confirm=old,approved=[1,2])
        self.assertFalse(self.call("start")["board"]["interrupted"])

    def test_cross_project_branch_and_changed_requirement(self):
        self.create()
        args=dict(work="W001",brief=BRIEF)
        p=self.call("begin-task",**args)
        self.git("symbolic-ref","HEAD","refs/heads/testing")
        self.bad("begin-task",**args,confirm=p["token"],approved=[1])
        self.git("symbolic-ref","HEAD","refs/heads/main")
        self.approve("plan",requirements=[dict(id="Q1",revision=1,title="Only local",
                                              acceptance="Use offline data")])
        self.bad("begin-task",**args,confirm=p["token"],approved=[1])
        self.root=self.base/"other"
        self.create()
        self.bad("begin-task",**args,confirm=p["token"],approved=[1])

    def test_partial_selection_survives_restart_and_cannot_accept_whole_task(self):
        self.create(git="none")
        r=self.start([2],work="W001",brief=BRIEF)
        sid=r["session"]
        self.assertEqual([i["id"] for i in r["approved"]["items"]],[2])
        self.assertEqual(r["approved"]["deferred"],[1])
        data=json.loads(subprocess.check_output([sys.executable,"-I","-B",pm.__file__,"--root",
                         str(self.root),"start"],input="{}",text=True))
        self.assertEqual(data["board"]["interrupted"][sid]["brief"],r["approved"])
        self.assertIn(BRIEF["items"][1]["effect"],data["board"]["tasks"][r["work"]]["approved_effects"])
        self.check(sid)
        self.bad("finish-task",session=sid,summary="全做了",outcomes=self.outcomes(1,2))
        finished=self.call("finish-task",session=sid,summary="仅实现命名",outcomes=self.outcomes(2))
        self.assertFalse(finished["ready_for_acceptance"])
        self.assertTrue(finished["approved_scope_verified"])
        self.assertEqual(finished["deferred"],[1])
        self.assertEqual(finished["comparison"][0]["effect"],BRIEF["items"][1]["effect"])
        after=self.call("start")
        self.assertFalse(after["report"]["not_verified"])
        self.assertNotIn(r["work"],after["board"]["next"])
        self.assertIn(BRIEF["items"][0]["effect"],after["markdown"])
        self.assertNotIn("补测",after["markdown"])
        self.assertIsNone(self.call("milestone",id="M1")["token"])
        base.confirm_development(self)
        self.assertIn("已批准部分验证通过"," ".join(x["body"] for x in self.call("review")["rows"]))
        self.bad("accept",id=r["work"])

    def test_scope_amendment_requires_approval_and_new_checks(self):
        self.create(git="none")
        r=self.start([1])
        sid=r["session"]
        self.check(sid)
        args=dict(session=sid,brief=BRIEF)
        initial=self.snapshot()
        p=self.call("begin-task",**args)
        self.assertEqual(p["previous"],r["approved"])
        self.bad("begin-task",**args,confirm="wrong",approved=[1,2])
        self.assertEqual(initial,self.snapshot())
        new=self.call("begin-task",**args,approved=[1,2],confirm=p["token"])
        self.assertEqual(new["session"],sid)
        self.assertFalse(new["approved"]["deferred"])
        self.bad("begin-task",**args,approved=[1,2],confirm=p["token"])
        self.bad("finish-task",session=sid,summary="不复测",outcomes=self.outcomes(1,2))
        self.check(sid)
        self.check(sid)
        rows=self.call("list")["ledger"]
        self.assertEqual(len(rows["sessions"]),1)
        self.assertNotEqual(rows["checks"]["C001"]["scope"],rows["checks"]["C002"]["scope"])
        self.assertEqual(rows["checks"]["C002"]["scope"],rows["checks"]["C003"]["scope"])
        done=self.call("finish-task",session=sid,summary="已复测",outcomes=self.outcomes(2,1))
        self.assertTrue(done["ready_for_acceptance"])
        self.assertEqual([x["id"] for x in done["comparison"]],[1,2])

    def test_compare_every_result_and_review_separately(self):
        self.create(git="none")
        r=self.start()
        sid=r["session"]
        self.check(sid)
        initial=self.snapshot()
        for ids in ((),(1,),(1,1),(1,2,3)):
            self.bad("finish-task",session=sid,summary="错误",outcomes=self.outcomes(*ids))
        self.assertEqual(initial,self.snapshot())
        rows=self.outcomes(1,2)
        done=self.call("finish-task",session=sid,summary="对照检查",outcomes=rows)
        for item,expected,actual in zip(done["comparison"],BRIEF["items"],rows):
            self.assertEqual(item,dict(expected,**actual))
        self.assertEqual(self.call("start")["board"]["done"],0)
        approval=self.call("accept",id=r["work"])
        self.assertEqual(approval["preview"]["brief"],r["approved"])
        self.assertEqual(approval["preview"]["outcomes"],rows)
        self.assertEqual(self.call("start")["board"]["done"],0)

    def test_failure_or_missing_evidence_prevents_full_success(self):
        for status in ("unverified","fail"):
            self.root=self.base/status
            self.create(git="none")
            r=self.start()
            sid=r["session"]
            rows=self.outcomes(1,2)
            self.bad("finish-task",session=sid,summary="未检查",outcomes=rows,unverified="未检查")
            self.check(sid)
            rows[1].update(status=status,actual="命名未核实")
            done=self.call("finish-task",session=sid,summary="测试不足",outcomes=rows)
            self.assertFalse(done["ready_for_acceptance"])
            self.bad("accept",id=r["work"])
            self.assertIn("命名未核实",self.call("report")["not_verified"][done["task"]])

    def test_chat_only_and_one_off_do_not_persist_or_use_the_record(self):
        for drafts in (False,"once"):
            self.root=self.base/str(drafts)
            self.create(git="none",drafts=drafts)
            initial=self.snapshot()
            p=self.call("begin-task",**ADHOC)
            self.bad("begin-task",**ADHOC,confirm=p["token"])
            result=self.start([1])
            self.assertFalse(result["persisted"])
            self.assertNotIn("session",result)
            self.assertEqual(result["approved"]["deferred"],[2])
            self.assertEqual(initial,self.snapshot())
            if drafts=="once":
                self.call("record",key="only",summary="一次",test="未测试",basis="本人")
                self.bad("record",key="second",summary="两次",test="未测试",basis="本人")

    def test_pre_upgrade_session_cannot_skip_confirmation(self):
        self.create(git="none")
        r=self.start()
        sid=r["session"]
        path=self.root/".project-manager/state.json"
        old=json.loads(path.read_text())
        for key in ("brief","scope","approved_at"):
            del old["sessions"][sid][key]
        path.write_text(json.dumps(old))
        self.bad("verify",session=sid,files=["README.md"],sample="old",expected="ok",argv=["echo","ok"])
        self.bad("finish-task",session=sid,summary="old")
        self.assertEqual(self.start(session=sid,brief=BRIEF)["session"],sid)
        self.assertTrue(self.check(sid)["result"]["pass"])
