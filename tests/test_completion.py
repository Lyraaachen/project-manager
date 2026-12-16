"""Development closure on synthetic projects, with real child processes and explicit mock replies."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_workflow as base
import pm
import pm_tracking


class Completion(unittest.TestCase):
    setUp=base.Workflow.setUp
    call=base.Workflow.call
    approve=base.Workflow.approve
    begin=base.Workflow.begin
    finish=base.Workflow.finish
    git=base.Workflow.git
    bad=base.Workflow.bad
    record=base.Workflow.record
    confirm=base.confirm_development

    def project(self, mode="standard", git=False, drafts=True):
        self.root=self.base/mode
        self.root.mkdir()
        if git:
            self.git("init","-b","main")
        (self.root/"README.md").write_text("Names in order.\n")
        self.call("init",mode=mode,github="none",reminder="off",drafts=drafts)

    def checked(self, name="alpha", ok=True, again=False, **notes):
        sid=self.begin(**({"work":"W001"} if again else dict(title=name,acceptance="name in uppercase")))["session"]
        code=self.root/(name+".py")
        code.write_text("def name(s): return s"+(".upper()" if ok else "")+"\n")
        res=self.approve("verify",session=sid,files=[code.name],argv=[sys.executable,"-B","-c",
            f"from {name} import name; assert name('abc')=='ABC'"],sample=name+" sample",expected="ABC")
        self.assertEqual(res["result"]["pass"],ok)
        return self.finish(session=sid,status="pass" if ok else "fail",summary=name+" conversion" if ok else "wrong case",**notes)

    def reopen(self,action="start",**params):
        return json.loads(subprocess.check_output([sys.executable,"-IB",pm.__file__,"--root",str(self.root),action],
                            input=json.dumps(params),text=True))

    def rows(self,kind=None):
        return [r for r in self.call("review")["rows"] if not kind or r["kind"]==kind]

    def test_gate_survives_process_no_draft_until_reply(self):
        self.project()
        saved=self.checked()
        self.assertIn("确认完成后",saved["completion"]["question"])
        self.assertIn("审核",saved["completion"]["question"])
        token=saved["completion"]["token"]
        self.now+=pm.DAY*5
        ledger=self.root/".project-manager/state.json"
        before=ledger.read_bytes()
        for a in ("start","audit","review","status"):
            result=self.reopen(a)
            self.assertFalse(result["invite"])
            self.assertFalse(result["can_review"])
            self.assertEqual(result["completion_queue"]["waiting"]["T001"]["token"],token)
        self.assertEqual(ledger.read_bytes(),before)
        self.assertFalse(self.call("draft")["items"])
        self.bad("draft",tasks=["T001"])
        sample=[dict(kind="progress",target="progress.md",body="premature")]
        self.bad("batch",tasks=["T001"],items=sample)
        self.bad("backfill",tasks=["T001"],items=sample)
        for d in ({},{"confirmed":True},{"confirm":token},{"confirmed":False,"confirm":token},
                  {"confirmed":True,"confirm":"yes"}):
            self.bad("confirm-completion",task="T001",**d)
        self.assertEqual(ledger.read_bytes(),before)
        self.assertFalse(self.rows())
        self.assertFalse((self.root/"docs").exists())
        result=self.reopen("confirm-completion",task="T001",confirmed=True,confirm=token)
        self.assertEqual(len(result["items"]),3)
        self.assertEqual(result["counts"]["正式文档变更待审核"],2)
        self.assertEqual(result["counts"]["证据待确认归档"],1)
        self.assertFalse((self.root/"docs").exists())
        self.assertFalse(self.reopen()["completion_queue"]["waiting"])
        self.assertEqual(self.call("start")["board"]["done"],0)
        self.assertEqual(self.call("start")["board"]["tasks"]["W001"]["effective"],"review")
        self.assertTrue(self.call("confirm-completion",task="T001",confirmed=True,confirm=token)["reused"])
        self.assertEqual(len(self.reopen("review")["rows"]),3)

    def test_user_requests_more_work_supersedes_old_result(self):
        self.project()
        old=self.checked()["completion"]
        sid=self.begin(work="W001")["session"]
        self.assertFalse(self.call("start")["completion_queue"]["waiting"])
        self.bad("confirm-completion",task="T001",confirmed=True,confirm=old["token"])
        (self.root/"alpha.py").write_text("def name(s): return s.strip().upper()\n")
        self.approve("verify",session=sid,files=["alpha.py"],argv=[sys.executable,"-B","-c",
           "from alpha import name;assert name(' abc ')=='ABC'"],sample="space",expected="ABC")
        self.finish(session=sid,summary="Trim and convert")
        self.assertEqual(list(self.reopen()["completion_queue"]["waiting"]),["T002"])
        self.bad("confirm-completion",task="T001",confirmed=True,confirm=old["token"])
        self.bad("confirm-completion",task="T002",confirmed=True,confirm=old["token"])
        self.confirm("T002")
        self.assertEqual(self.rows("progress")[0]["sources"],["T002"])

    def test_pre_upgrade_pending_result_is_not_consent(self):
        self.project()
        self.checked()
        path=self.root/".project-manager/state.json"
        raw=json.loads(path.read_text())
        del raw["tasks"]["T001"]["completion"]
        path.write_text(json.dumps(raw))
        before=path.read_bytes()
        self.assertIn("T001",self.reopen()["completion_queue"]["waiting"])
        self.assertEqual(path.read_bytes(),before)
        extra=self.record("meeting")
        self.call("draft")
        self.assertTrue(self.rows())
        self.assertTrue(all(row["sources"]==[extra] for row in self.rows()))
        self.confirm()
        self.assertTrue(any(row["sources"]==["T001"] for row in self.rows()))

    def test_confirmation_is_not_a_review_or_release(self):
        self.project()
        self.checked()
        self.approve("accept",id="W001",accepted=True)
        self.assertFalse(self.rows())
        self.assertIn("T001",self.call("start")["completion_queue"]["waiting"])
        self.confirm()
        self.assertEqual(self.call("start")["board"]["done"],1)
        self.assertFalse((self.root/"docs").exists())
        self.assertFalse((self.root/".git").exists())

    def test_small_copy_edit_retains_evidence_without_separate_docs(self):
        for mode in ("standard","portfolio"):
            self.project(mode)
            sid=self.begin(title="Reload label",acceptance="Reload")["session"]
            (self.root/"index.html").write_text("<button>Reload</button>")
            self.approve("verify",session=sid,files=["index.html"],sample="button text",expected="Reload",
                         argv=[sys.executable,"-B","-c","assert '>Reload<' in open('index.html').read()"])
            self.finish(session=sid,summary="Button says Reload",minor=True)
            self.assertFalse(self.rows())
            self.confirm()
            row,=self.rows()
            self.assertEqual(row["kind"],"progress")
            self.assertIn("验证通过",row["body"])
            self.assertEqual(len(self.call("report")["evidence"]),1)
            self.assertFalse((self.root/"docs").exists())
            self.checked("delta",minor=True,decision="Important technical choice")
            self.confirm("T002")
            self.assertTrue(self.rows("decision"))

    def test_shared_sheet_and_second_branch_stay_separate(self):
        self.project(git=True)
        self.checked()
        self.confirm()
        sheet=Path(self.call("sheet")["draft"])
        sheet.write_text(sheet.read_text().replace("alpha conversion","personal text"))
        self.checked("beta")
        self.confirm("T002")
        self.assertEqual(len(self.rows("progress")),2)
        self.assertIn("personal text",sheet.read_text())
        self.git("symbolic-ref","HEAD","refs/heads/topic")
        self.checked("gamma")
        self.confirm("T003")
        self.assertEqual(self.rows("progress")[0]["sources"],["T003"])
        self.assertNotIn("alpha",self.rows("progress")[0]["body"])

    def test_only_one_auto_readme_replacement(self):
        from pm_setup import STARTER
        for mode in ("light","standard"):
            self.project(mode)
            (self.root/"README.md").write_text(STARTER)
            self.checked()
            self.confirm()
            self.checked("beta")
            self.confirm("T002")
            row,=[x for x in self.rows() if x["target"]=="README.md"]
            self.assertEqual(row["sources"],["T001","T002"])
            self.assertEqual(row["change"]["exact_removal"],STARTER)
            self.assertIn("alpha",row["body"])
            self.assertIn("beta",row["body"])

    def test_failed_test_is_not_completion_then_repair(self):
        self.project()
        failed=self.checked(ok=False,unverified="wrong case")
        self.assertIsNone(failed["completion"])
        self.assertFalse(self.reopen()["completion_queue"]["waiting"])
        self.bad("confirm-completion",task="T001",confirmed=True,confirm="pass")
        self.assertFalse(self.rows())
        self.checked(again=True)
        self.confirm("T002")
        self.assertIn("复测通过",self.rows("test")[0]["body"])
        self.assertNotIn("wrong case",self.rows("progress")[0]["body"])
        self.assertEqual(len(self.rows("evidence")),1)
        self.assertEqual(len(self.call("report")["evidence"]),2)

    def test_recovery_after_draft_failure_with_no_duplicate_approval(self):
        self.project()
        self.checked()
        with patch.object(pm_tracking,"proposals",side_effect=OSError("interrupted")):
            self.bad("confirm-completion",task="T001",confirmed=True,
                     confirm=self.call("start")["completion_queue"]["waiting"]["T001"]["token"])
        self.assertIn("T001",self.reopen()["completion_queue"]["retry"])
        self.assertFalse(self.rows())
        self.bad("confirm-completion",task="T001",updates=[dict(target="README.md",body="New",replace="Missing")])
        self.assertFalse(self.rows())
        self.reopen("confirm-completion",task="T001")
        self.assertFalse(self.reopen()["completion_queue"]["retry"])
        self.assertEqual(len(self.rows("progress")),1)

    def test_three_tasks_one_queue_old_preview_expires(self):
        self.project()
        old=None
        for j,name in enumerate(("alpha","beta","gamma"),1):
            self.checked(name,next="after "+name)
            self.assertEqual(len(self.rows("progress")),int(j>1))
            self.confirm("T00"+str(j))
            if j==1:
                old=self.rows("progress")[0]["change"]["token"]
        for kind in ("progress","test"):
            row,=self.rows(kind)
            self.assertEqual(row["sources"],["T001","T002","T003"])
            self.assertEqual(row["revision"],3)
            for name in ("alpha","beta","gamma"):
                self.assertIn(name,row["body"])
        row=self.rows("progress")[0]
        self.assertNotIn("after alpha",row["body"])
        self.bad("file",id=row["id"],confirm=old)
        path=Path(self.call("export",id=row["id"],revision=3)["draft"])
        self.call("file",id=row["id"],confirm=row["change"]["token"])
        self.assertFalse(path.exists())
        self.assertEqual([p.name for p in (self.root/"docs").iterdir()],["PROGRESS.md"])
        self.assertTrue(self.rows("test"))
        self.assertFalse(self.rows("progress"))
        self.assertTrue(self.call("confirm-completion",task="T003")["reused"])
        self.assertFalse(self.rows("progress"))

    def test_protect_user_edits_hold_reject_and_export(self):
        self.project()
        self.checked(decision="Use Unicode casing")
        self.confirm()
        progress,test,decision,evidence=self.rows()
        self.call("edit",id=progress["id"],revision=1,body="My wording")
        self.call("decide",id=test["id"],revision=1,decision="hold")
        self.call("decide",id=decision["id"],revision=1,decision="reject")
        self.checked("beta")
        self.confirm("T002")
        self.assertEqual(self.rows("progress")[0]["body"],"My wording")
        self.assertEqual(self.rows("test")[0]["status"],"hold")
        self.assertFalse(self.rows("decision"))
        row=self.rows("progress")[-1]
        path=Path(self.call("export",id=row["id"],revision=row["revision"])["draft"])
        path.write_text("my unpublished edit")
        self.checked("gamma")
        self.confirm("T003")
        self.assertEqual(path.read_text(),"my unpublished edit")
        self.assertIn("blocked",self.rows("progress")[1])
        self.assertEqual(self.rows("progress")[-1]["sources"],["T003"])

    def test_existing_documents_and_specific_wording(self):
        self.project()
        (self.root/"开发进度.md").write_text("Old\n")
        self.checked(decision="Uppercase for matching")
        self.confirm(updates=[dict(target="README.md",replace="Names in order.",body="Names in upper case.")])
        self.assertEqual(self.rows("progress")[0]["target"],"开发进度.md")
        self.assertEqual(self.rows("other")[0]["change"]["exact_removal"],"Names in order.")
        self.assertIn("matching",self.rows("decision")[0]["body"])
        self.assertEqual((self.root/"README.md").read_text(),"Names in order.\n")
        self.assertFalse((self.root/"docs").exists())

    def test_branch_stale_source_and_task_isolation(self):
        self.project(git=True)
        one=self.checked()
        self.checked("beta")
        self.git("symbolic-ref","HEAD","refs/heads/other")
        self.assertFalse(self.call("start")["completion_queue"]["waiting"])
        self.bad("confirm-completion",task="T001",confirmed=True,confirm=one["completion"]["token"])
        self.git("symbolic-ref","HEAD","refs/heads/main")
        (self.root/"alpha.py").write_text("pass")
        self.bad("confirm-completion",task="T001",confirmed=True,confirm=one["completion"]["token"])
        self.confirm("T002")
        self.assertTrue(all(x["sources"]==["T002"] for x in self.rows()))

    def test_three_modes_and_recording_permissions(self):
        for mode in pm.MODES:
            self.project(mode)
            self.checked(decision="Do it locally",learning="Why uppercase",contribution="Who tested?")
            self.assertFalse(self.rows())
            self.confirm()
            self.assertEqual(len(self.rows()),{"standard":4,"portfolio":6,"light":1}[mode])
            if mode=="portfolio":
                self.assertEqual([i["status"] for i in self.rows()[-2:]],["input","input"])
            if mode=="light":
                self.assertEqual(self.rows()[0]["target"],"README.md")
        for permission in (False,"once"):
            self.base=self.base/str(permission)
            self.base.mkdir()
            self.project(drafts=permission)
            self.bad("confirm-completion",task="T001",confirmed=True)
            self.assertFalse(self.call("start")["completion_queue"])
            self.assertFalse((self.root/"docs").exists())

if __name__=="__main__":
    unittest.main()

