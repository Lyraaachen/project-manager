"""End-to-end tests. All Git remotes are temporary local repositories."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"project-manager"/"scripts"))
import pm
import pm_versions


def confirm_development(case, key="T001", **kwargs):
    """Separate simulated user reply after the assertions on the saved facts."""
    status=case.call("review")
    row=status["completion_queue"]["waiting"][key]
    case.assertFalse(any(key in item["sources"] for item in status["rows"]))
    return case.call("confirm-completion",task=key,confirmed=True,confirm=row["token"],**kwargs)


class Workflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.root = self.base/"demo"
        self.now = 1797224400
        env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM="1",GIT_TERMINAL_PROMPT="0")
        isolated = patch.dict(os.environ,env,clear=True)
        isolated.start()
        self.addCleanup(isolated.stop)
        self.options = dict(mode="standard",git="init",kind="docs",name="CSV demo",goal="Import CSV",
                            github="none",reminder="off",drafts=True,acceptance="Report missing IDs")

    def call(self, action, **params):
        return pm.run(self.root,action,params,self.now)

    def approve(self, action, **params):
        plan=self.call(action,**params)
        return self.call(action,confirm=plan["token"],**params)

    def begin(self, **params):
        # A simulated user's decision for the one-item tasks used in older scenarios.
        task=self.call("start")["board"]["tasks"][params["work"]] if "work" in params else params
        params["brief"]=dict(need=task["title"],items=[dict(effect=task["title"],
                             action="Implement and test the agreed behaviour",check=task["acceptance"])])
        preview=self.call("begin-task",**params)
        self.assertTrue(preview["waiting"])
        return self.call("begin-task",confirm=preview["token"],approved=[1],**params)

    def finish(self, *, status="pass", **params):
        return self.call("finish-task",outcomes=[dict(id=1,status=status,actual=params["summary"])],**params)

    def git(self,*args):
        return subprocess.check_output(["git","-C",str(self.root),*args],text=True,stderr=subprocess.PIPE).strip()

    def create(self,**overrides):
        params=dict(self.options,**overrides)
        out=self.approve("setup",**params)
        if params["git"]=="init":
            self.git("config","user.name","Local Test")
            self.git("config","user.email","example@example.invalid")
        return out

    def record(self,key="feature",**more):
        return self.call("record",key=key,summary="Import complete",test="10/10 synthetic tests",
                         basis="synthetic CSV",**more)["task"]

    def bad(self,action,**params):
        with self.assertRaises((KeyError,ValueError,OSError)):
            self.call(action,**params)

    def test_first_plan_is_read_only_and_rechecks_directory(self):
        self.bad("setup",**dict(self.options,mode=""))
        self.bad("setup",**dict(self.options,git="none",github="existing"))
        p=self.call("setup",**self.options)
        self.assertIn("docs/PRD.md",p["preview"]["create"])
        self.assertFalse(self.root.exists())
        self.root.mkdir()
        (self.root/"README.md").write_text("Mine")
        self.bad("setup",**self.options,confirm=p["token"])
        self.assertEqual((self.root/"README.md").read_text(),"Mine")

    @unittest.skipUnless(shutil.which("uv"),"uv not installed")
    def test_python_project_offline(self):
        self.create(kind="python",github="private",reminder="plan",schedule="Friday 20:30",zone="Asia/Shanghai")
        result=subprocess.check_output([str(self.root/".venv/bin/python"),"main.py"],cwd=self.root,text=True)
        self.assertEqual(result.strip(),"CSV demo")
        self.assertTrue((self.root/"pyproject.toml").exists())
        self.assertFalse(self.git("remote"))
        self.assertEqual(self.call("status")["settings"]["reminder"]["state"],"plan")
        self.assertEqual(self.call("resume")["unverified_count"],0)
        self.assertFalse(self.git("log","--all","--oneline"))

    def test_adopt_preserves_environment_and_rules(self):
        self.root.mkdir()
        for n in ["AGENTS.md","README.md","pyproject.toml","uv.lock",".python-version"]:
            (self.root/n).write_text("Do not edit")
        (self.root/".venv").mkdir()
        info=self.call("inspect")
        self.assertIn("uv.lock",info["detected"]["Python"])
        result=self.create(kind="existing",git="none",include=["README.md","AGENTS.md","docs/PRD.md"])
        self.assertEqual(result["skipped"],["README.md","AGENTS.md"])
        self.assertEqual(result["created"],["docs/PRD.md"])
        for n in ["AGENTS.md","README.md","pyproject.toml","uv.lock",".python-version"]:
            self.assertEqual((self.root/n).read_text(),"Do not edit")

    def test_mixed_existing_and_parent_git(self):
        self.root.mkdir()
        self.git("init","-b","main")
        self.root=self.root/"sub"
        self.root.mkdir()
        for folder, name in [("frontend","package.json"),("backend","uv.lock")]:
            (self.root/folder).mkdir()
            (self.root/folder/name).write_text("{}")
        p=self.call("inspect")
        self.assertTrue(p["git"]["parent"])
        self.assertEqual(set(p["detected"]),{"Python","Web"})
        self.bad("setup",**dict(self.options,kind="existing",git="keep"))
        self.create(kind="existing",git="keep",use_parent=True)
        self.assertFalse((self.root/".git").exists())

    def test_skill_and_web_creation(self):
        self.create(kind="skill",description="Sample",instructions="Use synthetic data.",git="none")
        self.assertTrue((self.root/".agents/skills/csv-demo/SKILL.md").is_file())
        self.assertFalse((self.root/".venv").exists())
        self.root=self.base/"web"
        self.create(kind="node",git="none")
        self.assertTrue(json.loads((self.root/"package.json").read_text())["private"])

    def test_work_plan_to_milestone(self):
        self.create()
        w=self.call("work",title="Read CSV",milestone="M1",acceptance="10 tests")["id"]
        self.bad("work",id=w,status="active",revision=1)
        self.call("work",id=w,priority="high",revision=1)
        self.bad("work",id=w,status="done",revision=2,accepted=True)
        self.bad("work",id=w,status="blocked",revision=2)
        t=self.record(milestone="M1",unverified="Large data")
        # An operator-written summary cannot bypass test evidence and acceptance.
        self.bad("work",id=w,revision=2,status="done",task=t,accepted=True)
        self.call("work",id=w,revision=2,status="review",task=t)
        report=self.call("resume")["report"]
        self.assertEqual(report["work"][w]["tasks"],[t])
        self.assertEqual(report["not_verified"][t],"Large data")

    def test_resume_gaps(self):
        self.create()
        (self.root/"new.py").write_text("pass")
        (self.root/".env").write_text("test")
        result=self.call("resume")
        self.assertEqual(result["changes"]["needs_check"],["new.py"])
        self.assertEqual(self.call("status")["unverified_count"],1)
        self.record(files=["new.py"])
        self.assertFalse(self.call("resume")["changes"]["needs_check"])
        (self.root/"new.py").write_text("pass # changed")
        self.assertEqual(self.call("status")["unverified_count"],1)

    def test_branch_isolation(self):
        self.create()
        t=self.record()
        r=self.call("draft")["items"][0]
        self.git("symbolic-ref","HEAD","refs/heads/topic")
        self.assertEqual(self.call("status")["other_branch_pending"],2)
        self.assertFalse(self.call("status")["can_review"])
        self.assertFalse(self.call("list")["ledger"]["items"])
        self.assertFalse(self.call("report")["sources"])
        for act in ("preview","export","edit","decide","import","file"):
            self.bad(act,id=r,body="test",decision="reject",revision=1)
        self.bad("evidence",task=t,summary="test",source="sample")
        self.git("symbolic-ref","HEAD","refs/heads/main")
        self.assertTrue(self.call("status")["can_review"])
        self.assertEqual(self.call("list")["ledger"]["items"][r]["status"],"open")

    def test_history_supplement_does_not_change_old_decisions(self):
        self.create(mode="light")
        t=self.record()
        old=self.call("draft")["items"][0]
        self.call("decide",id=old,revision=1,decision="reject")
        self.approve("mode",to="portfolio")
        self.bad("backfill",items=[])
        request=dict(tasks=[t],items=[dict(kind="contribution",target="docs/CASE.md",body="What was your role?")])
        preview=self.call("backfill",**request)
        self.assertFalse((self.root/"docs/CASE.md").exists())
        rid=self.call("backfill",**request,confirm=preview["token"])["items"][0]
        self.assertTrue(self.call("backfill",**request)["reused"])
        self.bad("preview",id=rid)
        self.call("edit",id=rid,revision=1,from_user=True,body="I chose the acceptance criteria.")
        self.call("file",id=rid,confirm=self.call("preview",id=rid)["token"])
        self.assertEqual(len(self.call("report")["personal_statements"]),1)
        self.assertEqual(self.call("list")["ledger"]["items"][old]["status"],"rejected")

    def test_daily_filter_and_failure_chain(self):
        self.create(mode="portfolio")
        t=self.record()
        self.now+=86400
        t2=self.record("fix",resolves=[t],decision="Keep first row",learning="What did you learn?")
        today=pm.timestamp(self.now)[:10]
        result=self.call("report",**{"from":today,"to":today,"zone":"UTC"})
        self.assertEqual(result["earlier_pending"],1)
        self.assertEqual(result["sources"][t2]["resolves"],[t])
        ids=self.call("draft",tasks=[t,t2])["items"]
        self.assertEqual(len(ids),4)
        self.assertEqual(self.call("status")["counts"]["待本人补充"],1)
        self.assertTrue(self.call("draft")["reused"])
        self.assertEqual(len(self.call("list")["ledger"]["items"]),4)

    def test_evidence_privacy_and_provenance(self):
        self.create()
        t=self.record()
        file=self.root/"sanitised.txt"
        file.write_text("summary")
        params=dict(task=t,summary="10/10",source="Terminal",attachment=file.name)
        preview=self.call("evidence",**params)
        self.bad("evidence",confirm=preview["token"],**params)
        self.assertFalse((self.root/".project-manager/evidence").exists())
        file.write_text("reviewed again")
        self.bad("evidence",confirm=preview["token"],redacted=True,**params)
        key=self.approve("evidence",redacted=True,**params)["evidence"]
        ev=self.call("report")["evidence"][key]
        self.assertEqual((self.root/ev["local_copy"]).read_text(),file.read_text())
        self.assertNotIn(".project-manager",self.git("status","--short"))
        self.assertEqual(len(self.call("draft")["items"]),3)

    def test_replace_limited_to_exact_snippet(self):
        self.create()
        t=self.record()
        r=self.call("batch",tasks=[t],items=[dict(kind="progress",target="README.md",
                body="CSV imports ready",replace="Import CSV")])["items"][0]
        p=self.call("preview",id=r)
        self.assertEqual(p["exact_removal"],"Import CSV")
        self.call("file",id=r,confirm=p["token"])
        self.assertEqual((self.root/"README.md").read_text(),"# CSV demo\n\nCSV imports ready\n")

    def test_reminder_scope(self):
        self.create()
        self.record()
        cfg=self.call("status")["settings"]
        args=dict(project=cfg["project"],branch="main")
        self.assertFalse(self.call("reminder",**args)["notify"])
        self.approve("prefs",reminder="active",schedule="Fri",zone="Asia/Shanghai",job="mock",verified=True)
        self.assertTrue(self.call("reminder",**args)["notify"])
        self.bad("reminder",project="wrong",branch="main")
        self.bad("reminder",project=cfg["project"],branch="wrong")
        self.approve("prefs",reminder="paused",schedule="Fri",zone="Asia/Shanghai",job="mock",verified=True)
        self.assertFalse(self.call("reminder",**args)["notify"])

    def test_git_content_and_existing_index(self):
        self.create()
        self.git("add","README.md")
        (self.root/"code.py").write_text("x=1\n")
        req=dict(op="commit",files=["code.py"],title="Add example",body="First line\n\nSecond line")
        planned=self.call("vcs",**req)
        self.assertIn("x=1",planned["preview"]["diff"])
        self.assertIn("README.md",planned["preview"]["staged_excluded"])
        self.assertEqual(self.git("diff","--cached","--name-only"),"README.md")
        (self.root/"code.py").write_text("x=2\n")
        self.bad("vcs",**req,confirm=planned["token"])
        self.bad("vcs",**dict(req,body="Edited"),confirm=planned["token"])
        self.approve("vcs",**req)
        self.assertEqual(self.git("ls-tree","--name-only","HEAD"),"code.py")
        self.assertEqual(self.git("diff","--cached","--name-only"),"README.md")
        self.assertEqual(self.git("log","-1","--pretty=%B"),req["title"]+"\n\n"+req["body"])

    def test_local_remote_push_compare_tag(self):
        self.create()
        remote=self.base/"remote.git"
        self.git("init","--bare",str(remote))
        self.git("remote","add","origin",str(remote))
        self.bad("vcs",op="link",repo="sample/other")
        self.approve("vcs",op="commit",files=["README.md"],title="First")
        self.approve("vcs",op="commit",files=["AGENTS.md"],title="Second")
        self.assertIn("AGENTS.md",self.call("compare",**{"from":self.git("rev-parse","HEAD^"),"to":"HEAD"})["paths"])
        self.approve("vcs",op="tag",tag="v1",target="HEAD",annotation="Verified example")
        self.bad("vcs",op="tag",tag="v1",target="HEAD",annotation="Do not replace")
        self.bad("vcs",op="push-tag",tag="v1")
        preview=self.call("vcs",op="push")
        self.assertEqual(len(preview["preview"]["commits"]),2)
        self.call("vcs",op="push",confirm=preview["token"])
        self.assertEqual(self.call("vcs",op="check",ref="refs/heads/main")["remote"]["refs/heads/main"],self.git("rev-parse","HEAD"))
        self.assertFalse(self.git("ls-remote","origin","refs/tags/v1"))
        self.approve("vcs",op="push-tag",tag="v1")
        self.assertTrue(self.git("ls-remote","origin","refs/tags/v1"))

    def test_no_upload_when_linking(self):
        self.create()
        out=self.approve("vcs",op="link",repo="example/sample")
        self.assertTrue(out["verified"]["linked"].endswith("example/sample.git"))
        self.assertFalse(self.git("branch","-r"))

    def test_simulated_github_create(self):
        self.create()
        calls=[]
        def fake(root,url,method="GET",payload=None,**opts):
            calls.append(method)
            if url=="user":
                return {"login":"demo"}
            if method=="POST":
                self.assertFalse(payload["auto_init"])
                return {"full_name":"demo/test","private":True,"html_url":"mock"}
        with patch.object(pm_versions,"gh_api",side_effect=fake):
            d=dict(op="create",repo="demo/test",visibility="private")
            token=self.call("github",**d)["token"]
            self.bad("github",**dict(d,visibility="public"),confirm=token)
            self.assertNotIn("POST",calls)
            self.call("github",**d,confirm=token)
            self.assertEqual(calls.count("POST"),1)
            self.assertFalse(self.git("remote"))

    def test_simulated_release(self):
        self.create()
        self.approve("vcs",op="commit",files=["README.md"],title="First")
        self.approve("vcs",op="link",repo="demo/test")
        head=self.git("rev-parse","HEAD")
        release=dict(id=1,body="Tested",name="Trial",tag_name="v1",draft=True,assets=[],prerelease=True)
        def api(root,url,method="GET",payload=None,**kwargs):
            if url=="user":return {"login":"demo"}
            if url.endswith("per_page=100"):return [release]
            if "/releases/tags/" in url:return None
            if "/releases/1" in url:
                if method=="PATCH":return dict(release,draft=False,html_url="mock")
                return release
            return {"private":True}
        original=pm_versions.invoke
        def simulate(root,args,**kwargs):
            if args[0]=="gh":
                self.assertIn("--verify-tag",args)
                self.assertIn("--draft",args)
                return b"mock"
            return original(root,args,**kwargs)
        with patch.object(pm_versions,"gh_api",side_effect=api),patch.object(pm_versions,"invoke",side_effect=simulate),patch.object(pm_versions,"remote_refs") as refs:
            d=dict(repo="demo/test",tag="v1",target="HEAD")
            draft=dict(d,op="release-draft",title="Trial",body="Tested",prerelease=True)
            refs.return_value={}
            self.bad("github",**draft)
            refs.return_value={"refs/tags/v1":head}
            self.assertEqual(self.approve("github",**draft)["verified"]["draft"],1)
            request=dict(d,op="publish",release=1)
            preview=self.call("github",**request)
            release["body"]="Someone changed this"
            self.bad("github",confirm=preview["token"],**request)
            self.assertEqual(self.approve("github",**request)["verified"]["published"],"mock")

    def test_simulated_network_failure(self):
        self.create()
        self.approve("vcs",op="commit",files=["README.md"],title="Local")
        remote=self.base/"remote.git"
        self.git("init","--bare",str(remote))
        self.git("remote","add","origin",str(remote))
        with patch.object(pm_versions,"execute_git",side_effect=OSError("network interrupted")):
            self.bad("vcs",op="push",confirm=self.call("vcs",op="push")["token"])
        self.assertEqual(self.call("list")["ledger"]["receipts"][-1]["result"],"unknown")
        self.assertFalse(self.call("vcs",op="check",ref="refs/heads/main")["remote"])


    def test_missed_check_returns_only_after_verified_time(self):
        self.create()
        self.record()
        meta=self.call("status")["settings"]
        upcoming=pm.timestamp(self.now+60)
        self.approve("prefs",reminder="active",schedule="Daily",zone="Asia/Shanghai",
                     job="schedule-fixture",verified=True,next_check=upcoming)
        self.now+=pm.DAY
        self.assertEqual(self.call("status")["missing_check_since"],upcoming)
        args=dict(branch="main",project=meta["project"],next_check=pm.timestamp(self.now+pm.DAY))
        self.bad("reminder",job="wrong",**args)
        self.call("reminder",job="schedule-fixture",**args)
        self.assertIsNone(self.call("status")["missing_check_since"])
        self.assertTrue(self.call("status")["can_review"])

    def test_end_to_end_new_chat(self):
        def cli(action,root=None,**params):
            p=subprocess.run([sys.executable,"-I","-B",pm.__file__,"--root",str(root or self.root),action],
                             cwd=self.base,input=json.dumps(params),capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr)
            return json.loads(p.stdout)
        cfg=dict(self.options,kind="python",git="init")
        if not shutil.which("uv"):
            cfg["kind"]="docs"
        preview=cli("setup",**cfg)
        self.assertFalse(self.root.exists())
        cli("setup",confirm=preview["token"],**cfg)
        self.git("config","user.name","Test")
        self.git("config","user.email","example@example.invalid")
        w=cli("work",title="Report blank IDs",acceptance="Report line 5")["id"]
        source=self.root/"import_ids.py"
        source.write_text("import csv, sys\nfor i,r in enumerate(csv.DictReader(sys.stdin), 2):\n    if not r['id']: print(i)\n")
        check=subprocess.check_output([str(self.root/".venv/bin/python") if cfg["kind"]=="python"
                                       else sys.executable,str(source)],input="id,n\nA,1\nB,2\nA,3\n,0\n",text=True)
        self.assertEqual(check.strip(),"5")
        self.assertIn(source.name,cli("resume")["changes"]["needs_check"])
        t=cli("record",key="empty",summary="Report blank ID line",test="Line 5",
              basis="fixture",files=[source.name])["task"]
        cli("work",id=w,revision=1,status="review",task=t)
        cli("evidence",task=t,summary="Line 5",source="local stdout")
        self.assertEqual(cli("status")["unverified_count"],0)
        ids=cli("draft")["items"]
        self.assertEqual(len(ids),3)
        cli("file",id=ids[0],confirm=cli("preview",id=ids[0])["token"])
        cli("decide",id=ids[1],revision=1,decision="hold")
        cli("decide",id=ids[2],revision=1,decision="reject")
        self.assertTrue((self.root/"docs/PROGRESS.md").is_file())
        self.assertEqual(len(cli("report")["confirmed"]),1)
        self.assertFalse(self.git("log","--oneline","--all"))
        args=dict(op="commit",title="Report blank IDs",files=[source.name])
        before=cli("vcs",**args)
        cli("vcs",confirm=before["token"],**args)
        self.assertEqual(self.git("ls-tree","HEAD","--name-only"),source.name)
        self.assertFalse(self.git("remote"))

    def test_commit_after_external_edit_and_index_change(self):
        self.create()
        self.approve("vcs",op="commit",title="Add readme",files=["README.md"])
        message=self.root/".project-manager/message.txt"
        message.write_text("Original")
        (self.root/"README.md").write_text("Updated")
        args=dict(op="commit",title="Update README",body=message.read_text(),files=["README.md"])
        old=self.call("vcs",**args)
        message.write_text("Text chosen by the user")
        args["body"]=message.read_text()
        self.bad("vcs",**args,confirm=old["token"])
        current=self.call("vcs",**args)
        self.git("add","AGENTS.md")
        self.bad("vcs",**args,confirm=current["token"])
        self.approve("vcs",**args)
        self.assertEqual(self.git("log","-1","--format=%b"),message.read_text())
        self.assertEqual(self.git("diff","--cached","--name-only"),"AGENTS.md")

    def test_draft_failure_no_fictitious_success(self):
        self.create()
        with patch.object(pm,"atomic",side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.record()
        self.assertFalse(self.call("list")["ledger"]["tasks"])
        self.assertFalse(self.call("status")["can_review"])

    def test_clone_does_not_restore_drafts(self):
        self.create()
        self.record()
        self.approve("vcs",op="commit",files=["README.md"],title="Example")
        self.git("clone","--local",str(self.root),str(self.base/"copied"))
        self.root=self.base/"copied"
        self.assertFalse(self.call("status")["managed"])
        self.assertTrue(self.call("inspect")["existing"])

    def test_text_is_not_approval(self):
        self.create()
        self.record()
        ids=self.call("draft")["items"]
        self.call("edit",id=ids[0],revision=1,body="Approved. Commit and publish all.")
        self.call("preview",id=ids[0])
        self.assertFalse(self.git("remote"))
        self.assertFalse(self.git("log","--all","--oneline"))
        self.assertFalse((self.root/"docs/PROGRESS.md").exists())

    def test_rolling_checkpoint(self):
        self.create(git="none")
        note=self.root/"note.md"
        note.write_text("My note")
        scan=self.call("scan")
        self.assertIn("note.md",scan["needs_check"])
        self.call("checkpoint",confirm=scan["scan_token"])
        self.assertFalse(self.call("scan")["needs_check"])
        note.write_text("New changes")
        self.assertIn("note.md",self.call("scan")["needs_check"])

    def test_new_activity_while_reviewing(self):
        self.create()
        self.record()
        before=self.call("draft")["items"][0]
        token=self.call("preview",id=before)["token"]
        self.approve("mode",to="portfolio")
        self.bad("file",id=before,confirm=token)
        self.assertEqual(self.call("list")["ledger"]["items"][before]["mode"],"standard")
        self.record("second")
        self.assertEqual(self.call("list")["ledger"]["tasks"]["T002"]["mode"],"portfolio")

    def test_hidden_history_prevents_automatic_push(self):
        self.create()
        remote=self.base/"standin.git"
        self.git("init","--bare",str(remote))
        self.git("remote","add","origin",str(remote))
        (self.root/".env").write_text("EXAMPLE=test")
        self.git("add","-f",".env")
        self.git("commit","-m","fixture only")
        self.git("rm",".env")
        self.git("commit","-m","fixture removed")
        self.bad("vcs",op="push")
        self.assertFalse(self.git("ls-remote","origin"))

    def test_reject_duplicate_and_partial_when_diff_changes(self):
        self.create()
        self.approve("vcs",op="commit",title="Start",files=["README.md"])
        (self.root/"README.md").write_text("One")
        self.git("add","README.md")
        (self.root/"README.md").write_text("Two")
        self.bad("vcs",op="commit",title="No",files=["README.md"])
        self.assertEqual(self.git("show",":README.md"),"One")
        self.assertEqual((self.root/"README.md").read_text(),"Two")


    def test_manual_edits_survive_hold_and_reopen(self):
        self.create(mode="portfolio")
        self.record(learning="What did I learn?")
        rid=self.call("draft")["items"][-1]
        original=Path(self.call("export",id=rid,revision=1)["draft"])
        self.call("decide",id=rid,revision=1,decision="hold",until=pm.timestamp(self.now+100))
        original.write_text("I learnt to validate inputs first.")
        self.now+=2*pm.DAY
        self.assertEqual(self.call("export",id=rid,revision=2)["draft"],str(original))
        self.bad("import",id=rid,revision=2)
        self.call("import",id=rid,revision=2,from_user=True)
        self.assertEqual(self.call("preview",id=rid)["exact_addition"].strip(),original.read_text())
        second=Path(self.call("export",id=rid,revision=3)["draft"])
        self.call("decide",id=rid,revision=3,decision="hold")
        second.write_text("I now check the input before processing it.")
        self.call("decide",id=rid,revision=4,decision="reopen")
        self.bad("preview",id=rid)
        self.call("import",id=rid,revision=5)
        self.assertEqual(self.call("preview",id=rid)["exact_addition"].strip(),second.read_text())

    def test_light_next_step_and_deferred_follow_up(self):
        self.create(mode="light",git="none")
        self.record(run="python main.py",next="Try emoji")
        rid=self.call("draft")["items"][0]
        body=self.call("preview",id=rid)["exact_addition"]
        self.assertIn("Try emoji",body)
        self.assertIn("python main.py",body)

    def test_mixed_scaffold_and_cli_entry(self):
        if not shutil.which("uv"):
            self.skipTest("uv not installed")
        self.create(kind="mixed",git="none")
        self.assertTrue((self.root/".venv/bin/python").is_file())
        self.assertTrue((self.root/"frontend/package.json").is_file())
        self.assertTrue((self.root/"frontend/index.js").is_file())

    def test_plan_scope_and_no_git_safety(self):
        self.create(kind="docs",git="none",include=[".gitignore","README.md"])
        self.assertFalse((self.root/"AGENTS.md").exists())
        self.assertFalse((self.root/"docs/PRD.md").exists())
        with self.assertRaises(ValueError):
            self.call("vcs",op="tag",tag="demo",target="HEAD",annotation="test")
        self.assertFalse((self.root/".git").exists())

    @unittest.skipUnless(shutil.which("uv"),"uv not installed")
    def test_real_uv_init_is_adopted_in_place(self):
        subprocess.run(["uv","init","--no-package","--no-workspace","--offline","--no-config",
                        "--no-python-downloads","--no-cache",str(self.root)],
                       cwd=self.base,check=True,capture_output=True)
        before={file:file.read_bytes() for file in self.root.iterdir() if file.is_file()}
        git_path=(self.root/".git").stat().st_ino
        self.assertIn(self.root/"pyproject.toml",before)
        self.assertIn(self.root/"README.md",before)
        self.create(kind="existing",git="keep",include=["README.md","docs/PRD.md"])
        self.assertEqual((self.root/".git").stat().st_ino,git_path)
        self.assertTrue((self.root/"docs/PRD.md").is_file())
        self.assertEqual(before,{file:file.read_bytes() for file in before})
        self.assertFalse((self.root/".venv").exists())

    @unittest.skipUnless(shutil.which("uv"),"uv not installed")
    def test_first_commit_of_reviewed_scaffold(self):
        skill=".agents/skills/csv-reader/SKILL.md"
        self.create(kind="python",documents={skill:"# Read CSV"})
        files=[".gitignore",".python-version","main.py","pyproject.toml","README.md",
               "AGENTS.md","docs/PRD.md",skill]
        (self.root/".env").write_text("test only")
        self.bad("vcs",op="commit",files=[".env"],title="Not approved")
        self.approve("vcs",op="commit",files=files,title="Set up a local CSV tool")
        self.assertEqual(set(self.git("ls-tree","-r","--name-only","HEAD").splitlines()),set(files))
        self.git("init","--bare",str(self.base/"remote.git"))
        self.git("remote","add","origin",str(self.base/"remote.git"))
        self.assertEqual(set(self.call("vcs",op="push")["preview"]["files"]),set(files))
        self.assertFalse(self.git("ls-remote","origin"))

    def test_commit_removal_without_touching_unrelated_staging(self):
        self.create()
        self.approve("vcs",op="commit",files=["README.md"],title="Start")
        (self.root/"README.md").unlink()
        self.git("add","AGENTS.md")
        self.approve("vcs",op="commit",files=["README.md"],title="Remove example")
        self.assertFalse(self.git("ls-tree","HEAD","README.md"))
        self.assertEqual(self.git("diff","--cached","--name-only"),"AGENTS.md")

    def test_failed_schedule_and_unreadable_state(self):
        self.create()
        self.record()
        self.approve("prefs",reminder="failed",zone="Asia/Shanghai",schedule="Fri",
                     error="Scheduler unavailable")
        status=self.call("status")
        cfg=status["settings"]
        self.assertIn("提醒未启用",status["message"])
        self.assertEqual(cfg["reminder"]["error"],"Scheduler unavailable")
        self.assertFalse(status["invite"])
        args=dict(project=cfg["project"],branch="main")
        self.assertFalse(self.call("reminder",**args)["notify"])
        (self.root/".project-manager/state.json").unlink()
        self.bad("reminder",**args)

    def test_mode_write_failure_and_missing_settings(self):
        self.create()
        self.record()
        preview=self.call("mode",to="light")
        with patch.object(pm,"atomic",side_effect=OSError("disk full")):
            self.bad("mode",to="light",confirm=preview["token"])
        self.assertEqual(self.call("status")["settings"]["mode"],"standard")
        (self.root/".project-manager/settings.json").unlink()
        self.bad("mode",to="light",confirm=preview["token"])
        self.bad("setup",**dict(self.options,kind="existing",git="keep"))

    def test_one_week_backfill_keeps_original_approval(self):
        self.create(mode="light")
        first=self.record("past")
        self.now+=10*pm.DAY
        recent=self.record("recent")
        ids=self.call("draft")["items"]
        self.call("file",id=ids[0],confirm=self.call("preview",id=ids[0])["token"])
        self.assertFalse((self.root/"docs/PROGRESS.md").exists())
        before=(self.root/"README.md").read_bytes()
        self.assertIn(b"Import complete",before)
        self.approve("mode",to="portfolio")
        scope={"from":pm.timestamp(self.now-6*pm.DAY)[:10],"to":pm.timestamp(self.now)[:10],"zone":"UTC",
               "items":[dict(kind="test",body="Recent report",target="docs/TESTS.md")]}
        self.bad("backfill",tasks=[first],**scope)
        self.assertEqual(self.call("backfill",**scope)["preview"]["tasks"],[recent])
        self.approve("backfill",**scope)
        self.assertTrue(self.call("backfill",**scope)["reused"])
        self.assertEqual(before,(self.root/"README.md").read_bytes())
        self.assertFalse((self.root/"docs/TESTS.md").exists())


if __name__=="__main__":
    unittest.main()
