"""Real files and explicit simulated decisions. No remotes, schedulers or global setup."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import unittest
import test_workflow as base
import pm


class Assistant(unittest.TestCase):
    setUp=base.Workflow.setUp
    call=base.Workflow.call
    begin=base.Workflow.begin
    finish=base.Workflow.finish
    approve=base.Workflow.approve
    git=base.Workflow.git
    create=base.Workflow.create
    record=base.Workflow.record
    bad=base.Workflow.bad

    def run_task(self, ok=True, work="W001", symptom="去重失败", **fields):
        sid=self.begin(work=work)["session"]
        src=self.root/"dedup.py"
        src.write_text("def unique(xs): return list(dict.fromkeys("+("filter(None,xs)" if ok else "xs")+"))\n")
        test=self.root/"test_rows.py"
        test.write_text("import unittest, dedup\nclass Rows(unittest.TestCase):\n"
                        "    def test_rows(self): self.assertEqual(dedup.unique(['A','','A','B']),['A','B'])\n")
        result=self.approve("verify",session=sid,argv=[sys.executable,"-B","-m","unittest","test_rows"],
                            files=[src.name,test.name],expected="A 和 B",sample="A、空行、A、B")
        self.assertEqual(result["result"]["pass"],ok)
        if not ok:
            fields.update(unverified=symptom)
        return self.finish(status="pass" if ok else "fail",session=sid,summary="已过滤空行并去重" if ok else symptom, **fields)

    def test_initial_plan_is_bound_and_immediately_usable(self):
        params=dict(self.options,git="none")
        preview=self.call("setup",**params)
        self.assertFalse(self.root.exists())
        plan=preview["preview"]["initial_plan"]
        self.assertEqual(plan["work"][0]["title"],params["goal"])
        plan["work"][0]["title"]="unapproved"
        self.bad("setup",**params,initial_plan=plan,confirm=preview["token"])
        self.assertFalse(self.root.exists())
        self.create(git="none")
        self.assertEqual(self.call("start")["board"]["next"],["W001"])
        self.assertEqual(self.call("milestone",id="M1")["preview"]["criteria"],params["acceptance"])
        self.assertFalse(self.call("milestone",id="M1")["accepted"])

    def test_docs_commit_and_commit_of_checked_files_do_not_undo_progress(self):
        self.create()
        self.run_task()
        self.approve("accept",id="W001",accepted=True)
        self.approve("milestone",id="M1",accepted=True,basis="核对样例")
        base.confirm_development(self)
        for files in (["README.md"],["dedup.py","test_rows.py"]):
            self.approve("vcs",op="commit",title="Save changes",files=files)
            self.assertTrue(self.call("milestone",id="M1")["accepted"])
            self.assertEqual(self.call("overview")["board"]["done"],1)
        row=self.call("review")["rows"][0]
        self.call("file",id=row["id"],confirm=row["change"]["token"])
        self.approve("plan",work=[dict(title="导出 CSV",requirement="Q1",milestone="M1",
                                       acceptance="文件可读",depends=["W001"])])
        self.assertEqual(self.call("start")["board"]["next"],["W002"])
        self.approve("vcs",op="commit",title="Save progress",files=[row["target"]])
        self.assertEqual(self.call("start")["board"]["done"],1)
        self.assertEqual(self.begin(work="W002")["work"],"W002")

    def test_changed_dependency_and_source_recheck_in_place(self):
        self.create(git="none")
        self.run_task()
        self.approve("accept",id="W001",accepted=True)
        base.confirm_development(self)
        row=self.call("review")["rows"][0]
        (self.root/"requirements.txt").write_text("example==1")
        self.assertEqual(self.call("start")["board"]["tasks"]["W001"]["effective"],"recheck")
        self.bad("file",id=row["id"],confirm=row["change"]["token"])
        self.assertIn("requirements.txt",self.call("preview",id=row["id"])["changed_sources"])
        self.run_task()
        self.approve("accept",id="W001",accepted=True)
        (self.root/"dedup.py").write_text("pass")
        self.assertEqual(self.call("start")["board"]["done"],0)
        self.assertEqual(self.begin(work="W001")["work"],"W001")

    def test_repair_survives_report_and_review(self):
        self.create(git="none")
        first=self.run_task(False,next="修复空行")["task"]
        self.now+=pm.DAY
        self.run_task(False,next="修复空行",resolves=[first])
        self.assertIn(first,self.call("report")["not_verified"])
        self.now+=pm.DAY
        fix=self.run_task(next="添加 CSV 导出",cause="输入未过滤",prevention="加入空行样例")["task"]
        self.approve("accept",id="W001",accepted=True)
        for phase in ("recorded","pending","filed"):
            now=self.call("start")
            self.assertNotIn("修复空行",now["markdown"])
            self.assertEqual(now["report"]["resolved"][first],fix)
            self.assertFalse(now["report"]["not_verified"])
            week=self.call("summarise",kind="week",**{"from":"2026-12-01","to":"2026-12-31"})
            self.assertIn("添加 CSV 导出",week["markdown"])
            self.assertIn("复测通过",week["markdown"])
            self.assertNotIn("修复空行",week["markdown"])
            self.assertIn("输入未过滤",self.call("summarise",kind="incident")["markdown"])
            if phase=="recorded":
                base.confirm_development(self, fix)
            elif phase=="pending":
                for row in self.call("review")["rows"]:
                    self.call("file",id=row["id"],confirm=row["change"]["token"])
        self.assertEqual(len(self.call("report")["evidence"]),3)
        self.assertFalse(self.call("review")["rows"])

    def test_no_persistence_still_allows_readonly_orientation(self):
        for choice in (False,"once"):
            self.root=self.base/str(choice)
            self.create(git="none",drafts=choice)
            state=self.root/".project-manager/state.json"
            before=state.read_bytes() if state.exists() else None
            for op in ("start","overview","audit"):
                self.assertIsNone(self.call(op)["can_review"])
            self.bad("begin-task",title="B",acceptance="OK")
            self.assertEqual(before,state.read_bytes() if state.exists() else None)

    def test_light_mode_hides_management_and_keeps_one_note(self):
        self.create(git="none",mode="light")
        self.assertNotIn("0/0",self.call("start")["markdown"])
        work=self.call("work",title="去重",acceptance="保留首条")["id"]
        self.run_task(work=work,run="python dedup.py",next="补测空文件")
        msg=self.call("start")["markdown"]
        self.assertIn("补测空文件",msg)
        for word in ("0/1","未分类","W001","核对验收条件"):
            self.assertNotIn(word,msg)
        base.confirm_development(self)
        rows=self.call("review")["rows"]
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["target"],"README.md")
        self.assertFalse((self.root/"docs").exists())
        self.assertIn("验证通过",rows[0]["body"])

    def test_reuse_existing_notes_and_no_changes_without_consent(self):
        self.root.mkdir()
        for file in ("开发日志.md","README.md","技术决策.md","架构设计.md","安装说明.md","AGENTS.md"):
            (self.root/file).write_text("原文")
        self.create(git="none",kind="existing")
        self.assertEqual(self.call("start")["board"]["total"],0)
        self.record(decision="本地存储",run="python app.py")
        targets={r["target"] for r in self.call("start")["document_checks"]}
        self.assertEqual(targets,{"开发日志.md","README.md","技术决策.md","架构设计.md","安装说明.md"})
        self.call("draft")
        rows=self.call("review")["rows"]
        self.assertEqual(rows[0]["target"],"开发日志.md")
        self.assertIn("技术决策.md",[r["target"] for r in rows])
        self.assertTrue(all(x.read_text()=="原文" for x in self.root.glob("*.md")))
        self.call("file",id=rows[0]["id"],confirm=rows[0]["change"]["token"])
        self.assertTrue((self.root/"开发日志.md").read_text().startswith("原文"))
        self.assertFalse((self.root/"docs/PROGRESS.md").exists())

    @unittest.skipUnless(shutil.which("uv"),"uv required for a Python starter")
    def test_readme_starter_update_is_a_separate_approval(self):
        self.create(git="none",kind="python")
        path=self.root/"README.md"
        original=path.read_text()
        info=self.run_task()
        self.assertIn("README.md",[x["target"] for x in info["document_checks"]])
        base.confirm_development(self)
        rows=self.call("review")["rows"]
        row=next(x for x in rows if x["target"]=="README.md")
        self.assertIn("业务功能尚未实现",row["change"]["exact_removal"])
        self.assertEqual(original,path.read_text())
        self.call("file",id=rows[0]["id"],confirm=rows[0]["change"]["token"])
        self.assertEqual(original,path.read_text())
        self.call("file",id=row["id"],confirm=row["change"]["token"])
        self.assertNotIn("业务功能尚未实现",path.read_text())
        self.assertIn("已过滤空行并去重",path.read_text())

    def test_review_does_not_repeat_as_next_step(self):
        self.create(git="none",mode="light")
        task=self.record(next="审核 README 搜索说明的更新草稿。")
        rid=self.call("batch",tasks=[task],items=[
            dict(kind="other",target="README.md",body="Filter empty rows")])["items"][0]
        self.call("file",id=rid,confirm=self.call("preview",id=rid)["token"])
        self.assertNotIn("审核 README",self.call("start")["markdown"])
        daily=self.call("summarise",kind="day")["markdown"]
        self.assertIn("已更新的文档",daily)
        self.assertNotIn("审核 README",daily)

    def test_other_check_cannot_close_a_previous_failure(self):
        self.create(git="none")
        old=self.run_task(False,next="修复空行")["task"]
        sid=self.begin(work="W001")["session"]
        self.approve("verify",session=sid,files=["dedup.py"],sample="仅语法检查",
            expected="可导入",argv=[sys.executable,"-B","-c","import dedup"])
        self.finish(session=sid,summary="可以导入")
        self.assertIn(old,self.call("report")["not_verified"])

    def test_manual_docs_keep_their_own_wording(self):
        self.create(git="none")
        (self.root/"README.md").write_text("手写使用说明")
        self.run_task()
        base.confirm_development(self)
        self.assertNotIn("README.md",[x["target"] for x in self.call("review")["rows"]])
        self.assertEqual((self.root/"README.md").read_text(),"手写使用说明")

    def test_week_of_work_new_process_no_review_required(self):
        self.create(git="none")
        self.run_task(False,next="修复空行")
        self.now+=pm.DAY
        self.run_task(cause="过滤过晚",next="添加导出")
        self.assertTrue(self.call("start")["document_checks"])
        base.confirm_development(self, "T002")
        self.now+=pm.DAY
        self.begin(title="导出报表",acceptance="能保存")
        (self.root/"export.py").write_text("# unfinished")
        self.now+=4*pm.DAY
        # Fresh interpreter; set only the simulated date in the harness.
        program=("import json,sys;sys.path.insert(0,sys.argv[1]);import pm;"
                 "print(json.dumps(pm.run(sys.argv[2],'start',{},int(sys.argv[3]))))")
        data=json.loads(subprocess.check_output([sys.executable,'-I','-B','-c',program,
                   str(Path(pm.__file__).parent),str(self.root),str(self.now)]))
        self.assertTrue(data["invite"])
        self.assertTrue(data["board"]["interrupted"])
        self.assertIn("export.py",data["changes"]["needs_check"])
        self.assertIn("导出报表",data["markdown"])
        self.assertIn("已过滤空行",data["markdown"])
        self.assertNotIn("修复空行",data["markdown"])
        self.assertEqual(len(data["report"]["sources"]),2)
        self.assertEqual(len(data["report"]["evidence"]),2)
        self.assertTrue(data["report"]["pending"])
        self.assertFalse((self.root/"docs/PROGRESS.md").exists())

    def test_day_preserves_distinct_results_and_counts_pending_once(self):
        self.create(git="none")
        self.run_task()
        other=self.call("work",title="第二份名单",acceptance="只保留首个编号")["id"]
        sid=self.begin(work=other)["session"]
        self.approve("verify",session=sid,files=["dedup.py","test_rows.py"],
                     argv=[sys.executable,"-B","-m","unittest","test_rows"],
                     sample="第二份名单",expected="无重复")
        self.finish(session=sid,summary="第二份名单去重通过")
        self.begin(title="导出",acceptance="可读")
        daily=self.call("summarise",kind="day")["markdown"]
        self.assertEqual(daily.count("验证通过"),2)
        self.assertIn("继续导出",daily)
        message=self.call("start")["markdown"]
        self.assertEqual(message.count("待验收"),1)
        self.assertIn("2 项通过验证",message)
        self.assertLess(message.index("正在做"),message.index("待验收"))
