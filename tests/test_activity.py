"""Verify each status against actual programme output and local files."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
import json
import os
import shutil
import subprocess
import sys
import unittest

import test_workflow as base
import pm


class Activity(unittest.TestCase):
    setUp=base.Workflow.setUp
    call=base.Workflow.call
    approve=base.Workflow.approve
    git=base.Workflow.git
    create=base.Workflow.create

    def initialise(self, mode="standard", drafts=True):
        self.root.mkdir()
        (self.root/"demo.py").write_text("def names(xs): return list(xs)\n")
        self.call("init",mode=mode,drafts=drafts,github="none",reminder="off")
        self.assertFalse((self.root/"AGENTS.md").exists())

    def proposal(self):
        return dict(title="空白姓名",acceptance="只移除空格项",brief=dict(
            need="报名表中的空格占位会影响实际人数",items=[dict(
                effect="只忽略纯空格项",action="保留原名和顺序",check="A、空格、B 返回 A、B")]))

    def error(self,action,**params):
        out,err=StringIO(),StringIO()
        with patch.object(sys,"argv",["pm.py","--root",str(self.root),action]), \
             patch.object(sys,"stdin",StringIO(json.dumps(params))), \
             redirect_stdout(out),redirect_stderr(err), self.assertRaises(SystemExit) as result:
            pm.main()
        self.assertEqual(result.exception.code,2)
        self.assertFalse(out.getvalue())
        data=json.loads(err.getvalue())
        self.assertEqual(data["activity"]["phase"],"error")
        self.assertTrue(data["activity"]["line"].startswith("🟠"))
        self.assertNotIn("已保存记录",data["activity"]["line"])
        return data["error"]

    def test_initialisation_signals_do_not_claim_a_saved_task(self):
        self.assertNotIn("activity",self.call("inspect"))
        self.assertEqual(self.call("intake")["activity"]["phase"],"intake")
        p=self.call("setup",**self.options)
        self.assertEqual(p["activity"]["phase"],"setup_preview")
        self.assertFalse(self.root.exists())
        result=self.call("setup",confirm=p["token"],**self.options)
        self.assertEqual(result["activity"]["phase"],"setup")
        self.assertFalse(self.call("start")["board"]["interrupted"])
        self.assertNotIn("activity",self.call("intake"))

    def test_modes_and_read_only_previews(self):
        for mode in pm.MODES:
            with self.subTest(mode=mode):
                self.root=self.base/mode
                self.initialise(mode)
                state=self.root/".project-manager/state.json"
                original=state.read_bytes()
                self.assertEqual(self.call("start")["activity"]["phase"],"restored")
                params=self.proposal()
                params["brief"]["questions"]="保留空字符串吗？"
                pending=self.call("begin-task",**params)
                self.assertIsNone(pending["token"])
                self.assertEqual(pending["activity"]["phase"],"questions")
                self.error("begin-task",**params,confirm=None,approved=[1])
                p=self.call("begin-task",**self.proposal())
                self.assertEqual(p["activity"]["phase"],"preview")
                self.assertEqual(p["activity"]["mode"],mode)
                self.assertTrue(p["activity"]["line"].startswith("🟢"))
                self.assertNotIn("session",p)
                self.assertEqual(state.read_bytes(),original)
                self.error("begin-task",**self.proposal(),confirm="stale",approved=[1])
                self.assertEqual(state.read_bytes(),original)

    def test_only_confirmed_and_saved_actions_change_their_status(self):
        self.initialise()
        args=self.proposal()
        started=self.call("begin-task",**args,confirm=self.call("begin-task",**args)["token"],approved=[1])
        self.assertEqual(started["activity"]["phase"],"active")
        sid=started["session"]
        result=self.approve("verify",session=sid,files=["demo.py"],sample="A、空格、B",expected="A、B",
                           argv=[sys.executable,"-B","-c","import demo; assert demo.names(['A',' ','B'])==['A','B']"])
        self.assertFalse(result["result"]["pass"])
        self.assertNotIn("activity",result)
        params=dict(session=sid,summary="空格问题仍存在",unverified="需要修复",
                    outcomes=[dict(id=1,status="fail",actual="保留了空格")])
        state=self.root/".project-manager/state.json"
        before=state.read_bytes()
        with patch.object(pm,"atomic",side_effect=OSError("disk full")):
            self.assertIn("disk full",self.error("finish-task",**params))
        self.assertEqual(before,state.read_bytes())
        self.assertIn(sid,self.call("start")["board"]["interrupted"])
        finished=self.call("finish-task",**params)
        self.assertEqual(finished["activity"]["phase"],"saved")
        self.assertFalse(finished["ready_for_acceptance"])
        self.assertIn(finished["task"],json.loads(state.read_text())["tasks"])
        self.error("finish-task",**params)

    def test_chat_and_one_off_do_not_promise_ongoing_notes(self):
        for choice in (False,"once"):
            self.root=self.base/str(choice)
            self.initialise(drafts=choice)
            state=self.root/".project-manager/state.json"
            before=state.read_bytes() if state.exists() else None
            opened=self.call("start")
            p=self.call("begin-task",**self.proposal())
            go=self.call("begin-task",**self.proposal(),confirm=p["token"],approved=[1])
            for result in (opened,p,go):
                self.assertEqual(result["activity"]["recording"],choice or "chat")
                self.assertTrue(result["activity"]["line"].startswith("🔵"))
            self.assertFalse(go["persisted"])
            self.assertEqual(before,state.read_bytes() if state.exists() else None)
            args=dict(key="only",summary="尝试",test="未验证",basis="本人")
            if choice:
                row=self.call("record",**args)
                self.assertEqual(row["activity"]["phase"],"saved")
                self.assertEqual(self.call("start")["activity"]["recording"],"used")
                self.assertEqual(json.loads(state.read_text())["once_used"],row["task"])
            self.error("record",**args)

    def test_restoration_cannot_mask_missing_preview_module(self):
        self.initialise()
        state=self.root/".project-manager/state.json"
        original=state.read_bytes()
        self.assertEqual(self.call("start")["activity"]["phase"],"restored")
        with patch.dict(sys.modules,{"pm_sessions":None}):
            self.assertIn("pm_sessions",self.error("begin-task",**self.proposal()))
        self.assertEqual(state.read_bytes(),original)
        self.assertFalse(self.call("start")["board"]["interrupted"])

    def test_broken_config_and_missing_ledger_never_show_green(self):
        self.initialise()
        cfg=self.root/".project-manager/settings.json"
        data=json.loads(cfg.read_text())
        for item in ("{",json.dumps(dict(data,mode="invalid")),json.dumps(dict(data,drafts="true")),
                     json.dumps(dict(data,allow_once=True))):
            cfg.write_text(item)
            self.error("start")
            self.error("begin-task",**self.proposal())
        cfg.write_text(json.dumps(data))
        with patch("pm_tracking.check_changes",side_effect=OSError("No scan")):
            self.assertEqual(self.call("start")["activity"]["phase"],"error")
        (cfg.parent/"state.json").unlink()
        self.error("start")
        self.assertFalse((cfg.parent/"state.json").exists())

    def test_no_implicit_project_or_fake_save(self):
        self.root.mkdir()
        self.assertNotIn("activity",self.call("start"))
        self.assertFalse(list(self.root.iterdir()))
        self.call("init",mode="light",drafts=True,github="none",reminder="off")
        args=dict(key="only",summary="修复空格",test="未验证",basis="本人")
        with patch.object(pm,"atomic",side_effect=OSError("read-only")):
            self.error("record",**args)
        self.assertFalse(self.call("list")["ledger"]["tasks"])
        self.assertEqual(self.call("record",**args)["activity"]["phase"],"saved")
        self.assertEqual(self.call("record",**args)["activity"]["phase"],"existing")

    @unittest.skipUnless(shutil.which("git"),"Git needed for a local clone")
    def test_shared_project_without_personal_tools(self):
        # Exercise the existing optional file selection. No user repository or network.
        self.create(include=[".gitignore","README.md"],mode="standard")
        self.assertEqual(self.call("start")["activity"]["recording"],"ongoing")
        (self.root/"hello.py").write_text("print('hello')\n")
        self.git("add","-A")
        self.assertEqual(set(self.git("ls-files").splitlines()),{".gitignore","README.md","hello.py"})
        self.git("commit","-m","Local sample")
        clone=self.base/"clone"
        subprocess.run(["git","clone","-q","--no-local",str(self.root),str(clone)],check=True)
        for name in ("AGENTS.md",".project-manager",".codex"):
            self.assertFalse((clone/name).exists())
        empty_home=self.base/"empty-home"
        empty_home.mkdir()
        env=dict(os.environ,HOME=str(empty_home),CODEX_HOME=str(empty_home/".codex"))
        self.assertEqual(subprocess.check_output([sys.executable,"-B","-I","hello.py"],
                         cwd=clone,env=env,text=True),"hello\n")
