"""Isolated product acceptance, including interrupted work and scope changes."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
import test_workflow as base
from unittest.mock import patch
import pm


class Stages(unittest.TestCase):
    setUp=base.Workflow.setUp
    call=base.Workflow.call
    begin=base.Workflow.begin
    finish=base.Workflow.finish
    approve=base.Workflow.approve
    git=base.Workflow.git
    create=base.Workflow.create
    record=base.Workflow.record
    bad=base.Workflow.bad

    def test_intake_scope_and_modes(self):
        plan=self.call("intake",one_off=True,github="later")
        self.assertEqual(plan["recommendation"],"light")
        self.assertIn("mode",plan["missing"])
        self.assertNotIn("github",plan["missing"])
        self.assertFalse(self.root.exists())
        self.bad("setup",**dict(self.options,acceptance=""))
        self.create(mode="light",git="none")
        self.assertFalse((self.root/"docs").exists())
        self.assertFalse((self.root/"AGENTS.md").exists())
        self.assertEqual(self.call("policy")["policy"]["documents"],["README.md"])

    def test_once_is_single_use(self):
        self.create(drafts="once",git="none")
        self.record()
        self.bad("record",key="again",test="test",basis="test",summary="test")
        self.assertFalse(self.call("status")["settings"]["drafts"])
        self.approve("prefs",drafts=True)
        self.assertEqual(len(self.call("list")["ledger"]["tasks"]),1)

    @unittest.skipUnless(shutil.which("uv") and shutil.which("node"),"uv and Node needed")
    def test_web_and_backend_entry(self):
        for kind in ("web","backend","mixed"):
            self.root=self.base/kind
            info=self.create(kind=kind,git="none",scope="First version",risks="Offline")
            self.assertIn("First version",(self.root/"docs/PRD.md").read_text())
            self.assertTrue(all(x["exit"]==0 for x in info["entry_checks"]))
            self.assertEqual(len(info["entry_checks"]),2 if kind=="mixed" else 1)
            if kind!="backend":
                self.assertTrue(list(self.root.rglob("index.html")))
            if kind!="web":
                self.assertIn("/health",(self.root/"main.py").read_text())


    def seed(self):
        self.create(git="none",initial_plan=dict(requirements=[dict(id="Q1",title="Sort",acceptance="Ascending")],
            milestones=[dict(id="M1",title="Alpha",acceptance="Sorted rows")],
            work=[dict(title="Read",acceptance="Read fixture",requirement="Q1",milestone="M1"),
                  dict(title="Sort",acceptance="Sorted",requirement="Q1",milestone="M1",depends=["W001"])]))

    def test_plan_dependencies(self):
        self.seed()
        b=self.call("overview")["board"]
        self.assertEqual(b["blocked"]["W002"],["W001"])
        self.assertEqual(b["milestones"]["M1"]["total"],2)
        self.bad("work",id="W002",status="active",revision=1)
        self.bad("plan",work=[dict(id="W001",revision=1,depends=["W002"])])
        self.bad("plan",work=[dict(id="W001",revision=1,depends=["W999"])])
        self.bad("accept",id="W001",accepted=True)
        self.call("work",id="W002",status="cancelled",revision=1)
        self.assertEqual(self.call("overview")["board"]["total"],1)

    def test_revision_and_replanning(self):
        self.seed()
        args=dict(requirements=[dict(id="Q1",revision=1,title="New order",acceptance="Descending")])
        p=self.call("plan",**args)
        self.assertEqual(p["preview"]["recheck"],["W001","W002"])
        self.call("work",id="W001",revision=1,status="blocked",blocker="Need sample")
        self.bad("plan",**args,confirm=p["token"])
        self.approve("plan",**args)
        self.assertEqual(self.call("overview")["board"]["tasks"]["W001"]["effective"],"recheck")
        self.assertEqual(self.call("overview")["board"]["requirements"]["Q1"]["revision"],2)


    def start_row(self):
        self.seed()
        (self.root/"read.py").write_text("print('ready')\n")
        return self.begin(work="W001")["session"]

    def check_args(self,sid,**kwargs):
        return dict(dict(session=sid,files=["read.py"],argv=[sys.executable,"-B","read.py"],
                         match="ready",sample="synthetic rows",expected="ready"),**kwargs)

    def test_real_attempts_and_acceptance(self):
        sid=self.start_row()
        self.bad("begin-task",work="W002")
        self.bad("begin-task",work="W001")
        self.approve("verify",**self.check_args(sid,match="missing"))
        self.approve("verify",**self.check_args(sid))
        self.assertFalse(self.call("list")["ledger"]["checks"]["C001"]["pass"])
        self.assertTrue(self.call("list")["ledger"]["checks"]["C002"]["pass"])
        result=self.finish(session=sid,summary="Read a fixture")
        self.assertEqual(result["status"],"review")
        self.assertEqual(len(result["evidence"]),2)
        self.approve("accept",id="W001",accepted=True)
        self.assertEqual(self.call("overview")["board"]["done"],1)
        self.assertNotIn("W002",self.call("overview")["board"]["blocked"])
        (self.root/"read.py").write_text("print('new')\n")
        self.assertEqual(self.call("overview")["board"]["done"],0)
        self.bad("begin-task",work="W002")

    def test_reopen_and_failed_check(self):
        sid=self.start_row()
        (self.root/"note.txt").write_text("extra")
        (self.root/"read.py").write_text("raise SystemExit(7)")
        p=subprocess.run([sys.executable,"-B","-I",pm.__file__,"--root",str(self.root),"start"],
            capture_output=True,text=True,input="{}",check=True)
        self.assertIn(sid,json.loads(p.stdout)["board"]["interrupted"])
        self.approve("verify",**self.check_args(sid))
        self.bad("finish-task",session=sid,summary="No result")
        r=self.finish(status="fail",session=sid,summary="Failed",unverified="Fix reader")
        self.assertIn("note.txt",r["unattributed"])
        self.assertFalse(r["ready_for_acceptance"])
        self.bad("accept",id="W001",accepted=True)
        self.assertEqual(self.call("report")["evidence"]["E001"]["exit"],7)

    def test_stale_and_unrun(self):
        sid=self.start_row()
        req=self.check_args(sid)
        token=self.call("verify",**req)["token"]
        (self.root/"read.py").write_text("print('ready now')")
        self.bad("verify",**req,confirm=token)
        self.bad("finish-task",session=sid,summary="No test")
        self.finish(status="unverified",session=sid,summary="Incomplete",unverified="No test run")
        self.bad("accept",id="W001",accepted=True)
        sid=self.begin(work="W001")["session"]
        self.approve("verify",**self.check_args(sid))
        self.finish(session=sid,summary="Success")
        p=self.call("accept",id="W001")
        (self.root/"read.py").write_text("print('later')")
        self.bad("accept",id="W001",confirm=p["token"],accepted=True)

    def test_branch_scoped_plans(self):
        self.create()
        self.begin(title="A",acceptance="Run A")
        self.git("symbolic-ref","HEAD","refs/heads/feature")
        self.assertFalse(self.call("start")["board"]["interrupted"])
        self.bad("finish-task",session="S001",summary="Wrong",unverified="Not here")
        self.git("symbolic-ref","HEAD","refs/heads/main")
        self.assertTrue(self.call("start")["board"]["interrupted"])


    def test_whole_sheet_is_not_approval(self):
        self.create(mode="portfolio",git="none")
        self.record(learning="Your lesson?",decision="Use UTC")
        ids=self.call("draft")["items"]
        result=self.call("sheet")
        draft=Path(result["draft"])
        original=draft.read_text()
        request={"sheet":result["sheet"]}
        old=self.call("preview",id=ids[0])["token"]
        draft.write_text(original.replace("Import complete","My wording").replace("Your lesson?","I set the criteria"))
        self.bad("file",id=ids[0],confirm=old)
        preview=self.call("read-sheet",**request)
        self.assertEqual(len(preview["preview"]),2)
        self.bad("read-sheet",confirm=preview["token"],**request)
        self.call("read-sheet",confirm=preview["token"],from_user=True,**request)
        self.bad("file",id=ids[0],confirm=old)
        self.assertFalse((self.root/"docs/PROGRESS.md").exists())
        revised=self.call("preview",id=ids[0])
        self.assertIn("My wording",revised["exact_addition"])
        self.call("file",id=ids[0],confirm=revised["token"])
        self.assertEqual(len(self.call("report")["confirmed"]),1)
        draft.write_text(draft.read_text().replace("R002","R999"))
        self.bad("read-sheet",**request)

    def test_sheet_and_one_item_conflict(self):
        self.create(git="none")
        self.record()
        key=self.call("draft")["items"][0]
        p=Path(self.call("sheet")["draft"])
        self.call("edit",id=key,body="Updated",revision=1)
        p.write_text(p.read_text().replace("Import complete","Concurrent"))
        self.bad("read-sheet",sheet=p.name)
        self.assertEqual(self.call("list")["ledger"]["items"][key]["body"],"Updated")


    def test_milestone_evidence_and_retest(self):
        sid=self.start_row()
        self.assertIsNone(self.call("milestone",id="M1")["token"])
        self.approve("verify",**self.check_args(sid,argv=[sys.executable,"-c","raise SystemExit(4)"]))
        self.approve("verify",**self.check_args(sid))
        self.finish(session=sid,summary="Fixture ready",unverified="Huge files")
        self.approve("accept",id="W001",accepted=True)
        report=self.call("milestone",id="M1")
        self.assertIsNone(report["token"])
        self.assertIn("follow_up",report["preview"]["tasks"][1])
        r=base.confirm_development(self)["items"][-1]
        content=self.call("preview",id=r)["exact_addition"]
        for word in ["synthetic rows","Huge files","退出码 · 4","退出码 · 0","文件快照","复测命令"]:
            self.assertIn(word,content)
        sid=self.begin(work="W002")["session"]
        self.approve("verify",session=sid,files=["read.py"],manual=True,verdict="pass",
                     source="User inspection",actual="A,B",sample="B,A",expected="A,B")
        self.finish(session=sid,summary="Sort checked")
        self.approve("accept",id="W002",accepted=True)
        self.assertFalse(self.call("milestone",id="M1")["accepted"])
        self.approve("milestone",id="M1",accepted=True,basis="Checked with sample")
        self.assertTrue(self.call("milestone",id="M1")["accepted"])
        (self.root/"read.py").write_text("pass")
        self.assertFalse(self.call("milestone",id="M1")["accepted"])
        self.bad("milestone",id="M1",confirm="x",accepted=True,basis="Checked")


    def test_periods_and_portfolio(self):
        self.create(mode="portfolio",git="none")
        self.record("early")
        self.now+=40*pm.DAY
        new=self.record("now",decision="Cache locally",impact="Freshness tradeoff",next="Test refresh")
        for kind in ["day","week","month"]:
            x=self.call("summarise",kind=kind)
            self.assertEqual(x["tasks"],[new])
            self.assertEqual(x["earlier_pending"],1)
            self.assertIn("Test refresh",x["markdown"])
        self.assertNotIn("Cache locally",self.call("summarise",kind="cv")["markdown"])
        ids=self.call("batch",tasks=[new],items=[
             dict(kind="decision",body="Cache locally",target="docs/D.md"),
             dict(kind="contribution",body="Your part?",target="docs/C.md"),
             dict(kind="progress",body="I improved it by 98%",target="docs/P.md")])["items"]
        self.call("edit",id=ids[1],revision=1,from_user=True,body="I selected the sample")
        for key in ids[:2]:
            self.call("file",id=key,confirm=self.call("preview",id=key)["token"])
        self.call("decide",id=ids[2],revision=1,decision="reject")
        for kind in ["portfolio","cv","interview"]:
            result=self.call("summarise",kind=kind)
            self.assertNotIn("98%",result["markdown"])
            self.assertIn("I selected the sample",result["markdown"])
            self.assertIn("R001",result["markdown"])
            self.assertTrue(result["gaps"])
        self.assertFalse((self.root/"portfolio").exists())

    def test_incident_and_decision(self):
        self.create(git="none")
        t=self.record("initial")
        self.record("latest",resolves=[t],cause="Key missing",prevention="Check inputs",
                    milestone="M1",decision="Reject missing keys",alternative="Set defaults")
        self.assertIn("Key missing",self.call("summarise",kind="incident")["markdown"])
        self.assertIn("Set defaults",self.call("summarise",kind="decision")["markdown"])
        self.assertEqual(self.call("summarise",kind="milestone",milestone="M1")["tasks"],["T002"])
        self.assertFalse(self.call("summarise",kind="learning")["written"])
        self.assertFalse(self.call("summarise",kind="week",anchor="2001-01-01")["markdown"])


    def test_schedule_preview_and_job(self):
        self.create(git="none")
        before=self.call("status")["settings"]
        self.bad("schedule",weekdays=[8],time="20:30",zone="Asia/Shanghai")
        schedule=self.call("schedule",weekdays=[5],time="20:30",zone="Asia/Shanghai")
        self.assertFalse(schedule["scheduled"])
        from datetime import datetime
        self.assertEqual(datetime.fromisoformat(schedule["expected_next"]).isoweekday(),5)
        self.assertEqual(self.call("status")["settings"],before)
        self.approve("prefs",reminder="active",verified=True,schedule="Fri",zone="Asia/Shanghai",job="job-test")
        self.assertEqual(self.call("schedule",weekdays=[1],time="19:00",zone="Asia/Shanghai")["existing_job"],"job-test")
        self.bad("reminder",job="other",**schedule["params"])
        self.assertFalse(self.call("reminder",job="job-test",**schedule["params"])["notify"])

    def test_editor_commit_tag_release(self):
        self.create()
        cfg=dict(op="commit",title="Title",body="Message")
        copy=self.call("copy",**cfg)
        req=dict(cfg,files=["README.md"],copy=copy["copy"])
        token=self.call("vcs",**req)["token"]
        p=Path(copy["draft"])
        p.write_text("First version\n\nNew text")
        self.bad("vcs",**req,confirm=token)
        edited=self.call("copy",**cfg)
        req.update(edited["fields"])
        self.approve("vcs",**req)
        self.assertEqual(self.git("log","-1","--format=%s"),"First version")
        tag=dict(op="tag",title="v1",body="Initial")
        p=Path(self.call("copy",**tag)["draft"])
        p.write_text("v2\n\nRevised")
        changed=self.call("copy",**tag)
        self.approve("vcs",op="tag",target="HEAD",copy=changed["copy"],**changed["fields"])
        self.assertEqual(self.git("tag","--list"),"v2")
        release=dict(op="release-draft",title="Preview",body="Initial")
        Path(self.call("copy",**release)["draft"]).write_text("Review\n\nUpdated")
        self.assertEqual(self.call("copy",**release)["fields"]["title"],"Review")
        self.assertFalse(self.git("remote"))

    def test_mock_release_attachment_rechecked(self):
        import pm_versions
        self.create()
        self.approve("vcs",op="commit",files=["README.md"],title="Start")
        self.approve("vcs",op="link",repo="demo/test")
        path=self.root/"summary.txt"
        path.write_text("test")
        assets=[]
        def api(root,endpoint,*args,**kwargs):
            if endpoint=="user":return {"login":"demo"}
            if endpoint.endswith("/releases/3"):
                return dict(tag_name="v1",draft=True,name="Test",body="Test",prerelease=True,assets=assets)
            return {"private":True}
        invoke=pm_versions.invoke
        def mock(root,args,**kw):
            if args[0]=="gh":
                self.assertEqual(args[1:3],["release","upload"])
                assets.append(dict(name=path.name,size=path.stat().st_size))
                return b""
            return invoke(root,args,**kw)
        head=self.git("rev-parse","HEAD")
        req=dict(op="attach",repo="demo/test",release=3,tag="v1",file=path.name,target="HEAD")
        with patch.object(pm_versions,"gh_api",side_effect=api),patch.object(pm_versions,"invoke",side_effect=mock),patch.object(pm_versions,"remote_refs",return_value={"refs/tags/v1":head}):
            t=self.call("github",**req)["token"]
            path.write_text("changed")
            self.bad("github",**req,confirm=t)
            self.assertFalse(assets)
            self.assertEqual(self.approve("github",**req)["verified"]["attached"],path.name)
            self.bad("github",**req)


    def test_unittest_zero_is_not_success(self):
        sid=self.start_row()
        args=dict(session=sid,files=["read.py"],sample="Empty",expected="at least one",
                  argv=[sys.executable,"-B","-m","unittest","discover"])
        result=self.approve("verify",**args)["result"]
        # Discovery with no cases returns different codes across Python versions.
        runner=subprocess.run(args["argv"],cwd=self.root,capture_output=True)
        self.assertEqual(result["exit"],runner.returncode)
        self.assertFalse(result["pass"])
        self.assertEqual(result["counts"]["total"],0)
        (self.root/"test_read.py").write_text("from unittest import TestCase,skip\nclass T(TestCase):\n    def test_true(self):self.assertTrue(True)\n    @skip('later')\n    def test_future(self):pass\n")
        args.update(files=["read.py","test_read.py"])
        result=self.approve("verify",**args)["result"]
        self.assertEqual(result["counts"]["total"],2)
        self.assertEqual(result["counts"]["skipped"],1)
        self.assertTrue(result["pass"])

    def test_review_and_overview(self):
        self.seed()
        self.record()
        self.assertIn("0/2",self.call("overview")["markdown"])
        self.assertEqual(len(self.call("review")["unmerged"]),1)
        self.call("draft")
        review=self.call("review")
        self.assertFalse(review["unmerged"])
        self.assertEqual(len(review["rows"]),2)
        self.assertTrue(all(row["change"]["token"] for row in review["rows"]))
        self.assertFalse((self.root/"docs/PROGRESS.md").exists())

    def test_no_implicit_personal_claims(self):
        self.create(mode="portfolio",git="none")
        t=self.record()
        self.bad("batch",tasks=[t],items=[dict(kind="contribution",target="docs/C.md",body="I did this",await_user=False)])

    def test_light_goal_is_bound(self):
        opts=dict(self.options,mode="light")
        plan=self.call("setup",**opts)
        opts.update(acceptance="Something new")
        self.bad("setup",confirm=plan["token"],**opts)
        self.assertFalse(self.root.exists())

