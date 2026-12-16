"""Exercise the ledger in temporary projects without contacting GitHub."""
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'project-manager' / 'scripts'))
import pm


class ProjectManagerTests(unittest.TestCase):

    def setUp(self):
        env = {k: v for (k, v) in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0')
        isolated = patch.dict(os.environ, env, clear=True)
        isolated.start()
        self.addCleanup(isolated.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.now = 1797224400

    def call(self, a, **kw):
        return pm.run(self.root, a, kw, self.now)

    def init(self, m='portfolio', **kw):
        return self.call('init', **dict(dict(mode=m, github='none', reminder='off', drafts=True), **kw))

    def task(self, k='k', **kw):
        return self.call('record', **dict(dict(key=k, summary='成功读取 CSV', test='3/3', basis='合成输入，未接入平台'), **kw))['task']

    def pack(self, t='T001', **kw):
        obj = dict(dict(kind='progress', target='docs/P.md', body='已完成。'), **kw)
        return self.call('batch', tasks=[t], items=[obj])['items'][0]

    def info(self, k='R001'):
        return self.call('list')['ledger']['items'][k]

    def expect_error(self, func, *args, **kw):
        with self.assertRaises((ValueError, KeyError, OSError)):
            func(*args, **kw)

    def git(self, *a):
        return subprocess.check_output(['git', '-C', str(self.root), *a], stderr=subprocess.DEVNULL).decode()

    def test_readonly_and_init(self):
        self.assertFalse(self.call('status')['managed'])
        for field in ['mode', 'github', 'reminder', 'drafts']:
            self.expect_error(self.init, **{field: None})
        self.assertEqual(list(self.root.iterdir()), [])
        self.init()
        self.expect_error(self.init)
        self.assertEqual(self.call('status')['settings']['mode'], 'portfolio')

    def test_replay(self):
        self.init()
        self.assertEqual(self.task(), self.task())
        self.expect_error(self.task, test='2/3')
        self.assertEqual(self.pack(), self.pack())
        self.expect_error(self.pack, body='changed')
        self.assertEqual(len(self.call('list')['ledger']['tasks']), 1)

    def test_review(self):
        self.init()
        for k in ('1', '2', '3'):
            self.task(k)
        self.assertIn('3 条任务记录', self.call('status')['message'])
        items = [dict(kind=k, target=k + '.md', body='test' + k) for k in ('progress', 'test', 'decision', 'learning', 'evidence')]
        self.call('batch', tasks=['T001', 'T002', 'T003'], items=items)
        x = self.call('status')['counts']
        self.assertEqual(list(x.values()), [0, 3, 1, 1, 0])
        self.expect_error(self.call, 'preview', id='R004')
        self.call('edit', id='R004', revision=1, body='我补充了内容', from_user=True)
        self.call('decide', decision='hold', id='R003', revision=1)
        self.call('decide', decision='reject', id='R002', revision=1)
        t = self.call('preview', id='R005')['token']
        self.call('file', id='R005', confirm=t)
        self.assertEqual(list(self.call('status')['counts'].values()), [0, 2, 0, 0, 1])
        self.expect_error(self.call, 'file', id='R005', confirm=t)
        self.assertEqual((self.root / 'evidence.md').read_text(), 'testevidence\n')
        self.call('decide', decision='reopen', id='R002', revision=2)
        self.assertEqual(self.info('R002')['status'], 'open')

    def test_doc_binding(self):
        self.init()
        self.task()
        k = self.pack()
        t = self.call('preview', id=k)['token']
        q = self.root / 'docs/P.md'
        q.parent.mkdir()
        q.write_text('原文')
        self.expect_error(self.call, 'file', id=k, confirm=t)
        t = self.call('preview', id=k)['token']
        self.call('edit', id=k, revision=1, body='新文字')
        self.expect_error(self.call, 'file', id=k, confirm=t)
        self.assertEqual(q.read_text(), '原文')
        t = self.call('preview', id=k)['token']
        self.call('file', id=k, confirm=t)
        self.assertEqual(q.read_text(), '原文\n\n新文字\n')

    def test_export(self):
        self.init()
        self.task()
        k = self.pack()
        t = self.call('preview', id=k)['token']
        p = Path(self.call('export', id=k, revision=1)['draft'])
        p.write_text('自己改的')
        self.expect_error(self.call, 'file', id=k, confirm=t)
        self.call('import', id=k, revision=1)
        self.assertEqual(self.info()['body'], '自己改的')
        self.assertEqual(self.info()['version'], 2)

    def file_item(self, key):
        return self.call('file', id=key, confirm=self.call('preview', id=key)['token'])

    def test_filing_removes_only_the_reviewed_exports(self):
        self.init()
        self.task()
        key = self.pack()
        first = Path(self.call('export', id=key, revision=1)['draft'])
        first.write_text('已支持读取 CSV。')
        self.call('import', id=key, revision=1)
        second = Path(self.call('export', id=key, revision=2)['draft'])
        self.call('edit', id=key, revision=2, body='已支持读取带中文的 CSV。')
        last = Path(self.call('export', id=key, revision=3)['draft'])
        other = first.parent / 'R001-r42.md'
        other.write_text('个人手稿')
        copy = Path(self.call('copy', op='commit', title='尚未确认')['draft'])
        self.assertTrue(all(p.exists() for p in (first, second, last)))
        self.file_item(key)
        self.assertEqual((self.root / 'docs/P.md').read_text(), '已支持读取带中文的 CSV。\n')
        self.assertEqual(self.call('report')['confirmed'][0]['text'], '已支持读取带中文的 CSV。')
        self.assertEqual(set(first.parent.iterdir()), {other, copy})
        self.assertEqual(other.read_text(), '个人手稿')

    def test_partial_sheet_is_still_editable_and_other_approvals_survive(self):
        self.init()
        task = self.task()
        a, b, c = self.call('batch', tasks=[task], items=[
            dict(kind='progress', target=name+'.md', body=name) for name in ('Alpha','Bravo','Charlie')
        ])['items']
        path = Path(self.call('sheet')['draft'])
        another = Path(self.call('export',id=a,revision=1)['draft'])
        tokens = [self.call('preview', id=k)['token'] for k in (a,b)]
        self.call('file', id=a, confirm=tokens[0])
        self.assertFalse(another.exists())
        self.assertNotIn('Alpha', path.read_text())
        self.assertIn('Bravo', path.read_text())
        self.call('file', id=b, confirm=tokens[1])
        self.assertNotIn('Bravo', path.read_text())
        path.write_text(path.read_text().replace('\nCharlie\n', '\nCharles\n'))
        edit = self.call('read-sheet', sheet=path.name)
        self.call('read-sheet', sheet=path.name, confirm=edit['token'])
        self.file_item(c)
        self.assertEqual((self.root / 'Charlie.md').read_text(), 'Charles\n')
        self.assertFalse(path.exists())
        self.assertFalse(self.call('review')['rows'])

    def test_stale_approval_and_failed_write_keep_all_drafts(self):
        self.init()
        self.task()
        key = self.pack()
        single = Path(self.call('export', id=key, revision=1)['draft'])
        sheet = Path(self.call('sheet')['draft'])
        self.expect_error(self.call, 'file', id=key, confirm='old')
        original = pm.atomic
        def fail(p, *args):
            if p.name == 'P.md':
                raise OSError('disk full')
            return original(p, *args)
        with patch.object(pm, 'atomic', fail):
            self.expect_error(self.file_item, key)
        self.call('reconcile')
        self.assertEqual(self.info()['status'], 'open')
        self.assertTrue(single.exists() and sheet.exists())
        self.file_item(key)
        self.assertFalse(single.exists() or sheet.exists())

    def test_holds_rejections_and_reexported_sheets(self):
        self.init()
        task = self.task()
        a,b,c = self.call('batch', tasks=[task], items=[
            dict(kind='progress', target=k+'.md', body=k) for k in ('first','second','third')
        ])['items']
        old = Path(self.call('sheet')['draft'])
        self.call('edit', id=a, revision=1, body='revised')
        new = Path(self.call('sheet')['draft'])
        self.assertNotEqual(old, new)
        self.call('decide', id=b, revision=1, decision='hold')
        self.call('decide', id=c, revision=1, decision='reject')
        self.file_item(a)
        for path in (old, new):
            self.assertNotIn(a, path.read_text())
            self.assertIn(b, path.read_text())
            self.assertIn(c, path.read_text())
        for key in (b,c):
            self.call('decide', id=key, revision=2, decision='reopen')
            self.file_item(key)
        self.assertFalse(old.exists() or new.exists())

    def test_cleanup_retry_never_writes_document_twice(self):
        self.init()
        self.task()
        key = self.pack()
        single = Path(self.call('export', id=key, revision=1)['draft'])
        unlink = Path.unlink
        def busy(path, *args, **kwargs):
            if path == single:
                raise PermissionError('busy')
            return unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', busy):
            result = self.file_item(key)
        self.assertEqual(result['filed'], key)
        self.assertTrue(result['cleanup_warnings'])
        self.assertTrue(single.exists())
        self.assertEqual(self.call('status')['cleanup_pending'], [key])
        self.call('reconcile')
        self.assertFalse(single.exists())
        self.assertFalse(self.call('status')['cleanup_pending'])
        self.assertEqual((self.root / 'docs/P.md').read_text(), '已完成。\n')

    def test_late_edits_and_replaced_files_are_protected(self):
        self.init()
        self.task()
        key = self.pack()
        old = Path(self.call('export', id=key, revision=1)['draft'])
        self.call('edit',id=key,revision=1,body='accepted')
        current = Path(self.call('export', id=key, revision=2)['draft'])
        personal = self.root / 'personal.md'
        personal.write_text('已完成。')
        old.unlink()
        old.symlink_to(personal)
        original = pm.complete
        def late(*args):
            original(*args)
            current.write_text('new manual notes')
        with patch.object(pm, 'complete', late):
            result = self.file_item(key)
        self.assertEqual(len(result['cleanup_warnings']), 2)
        self.assertEqual(current.read_text(), 'new manual notes')
        self.assertTrue(old.is_symlink())
        self.assertEqual(personal.read_text(), '已完成。')
        self.assertEqual((self.root / 'docs/P.md').read_text(), 'accepted\n')

    def test_interrupted_partial_cleanup_recovers_other_rows(self):
        self.init()
        task = self.task()
        a, b = self.call('batch', tasks=[task], items=[
            dict(kind='progress',target=k+'.md',body=k) for k in ('one','two')
        ])['items']
        sheet = Path(self.call('sheet')['draft'])
        original = pm.atomic
        def interrupt(p, *args):
            if p.name == 'state.json' and a not in sheet.read_text():
                raise OSError('simulated crash after shortening the sheet')
            return original(p, *args)
        with patch.object(pm,'atomic',interrupt):
            self.assertTrue(self.file_item(a)['cleanup_warnings'])
        self.assertEqual(self.call('status')['cleanup_pending'], [a])
        self.call('reconcile')
        self.assertIn(b,sheet.read_text())
        self.assertFalse(self.call('read-sheet',sheet=sheet.name)['preview'])
        self.file_item(b)
        self.assertFalse(sheet.exists())

    def test_context(self):
        self.init()
        p = self.root / 'script.py'
        p.write_text('1')
        self.task(files=['script.py'])
        k = self.pack()
        t = self.call('preview', id=k)['token']
        p.write_text('2')
        self.expect_error(self.call, 'file', id=k, confirm=t)
        t = self.call('preview', id=k)['token']
        self.expect_error(self.call, 'file', id=k, confirm=t)
        self.call('file', id=k, confirm=t, historical=True)

    def test_migrations(self):
        self.init('light')
        self.task()
        v = 1
        for dest in ['standard', 'portfolio', 'light', 'portfolio', 'standard', 'light']:
            before = self.call('status')['settings']
            t = self.call('mode', to=dest)['token']
            self.assertEqual(self.call('status')['settings'], before)
            self.expect_error(self.call, 'mode', to=dest, confirm='x')
            self.call('mode', to=dest, confirm=t)
            v += 1
            self.assertEqual(self.call('status')['settings']['version'], v)
            self.assertEqual(self.call('status')['settings']['mode'], dest)
        t = self.call('mode', to='portfolio')['token']
        u = self.call('prefs', days=4)['token']
        self.call('prefs', days=4, confirm=u)
        self.expect_error(self.call, 'mode', to='portfolio', confirm=t)
        self.assertEqual(self.call('list')['ledger']['tasks']['T001']['mode'], 'light')
        self.expect_error(self.pack, kind='decision')

    def test_prompt(self):
        self.init()
        self.task()
        self.now += 3 * pm.DAY - 1
        self.assertFalse(self.call('status')['invite'])
        self.task('2')
        self.now += 1
        self.assertTrue(self.call('status')['invite'])
        self.call('invited')
        self.now += pm.DAY * 7 - 1
        self.assertFalse(self.call('status')['invite'])
        self.now += 1
        self.assertTrue(self.call('status')['invite'])
        self.pack()
        self.call('decide', id='R001', revision=1, decision='reject')
        self.assertFalse(self.call('status')['invite'])
        self.now += pm.DAY * 3
        self.assertTrue(self.call('status')['invite'])
        self.pack('T002')
        self.call('decide', id='R002', revision=1, decision='hold')
        self.now += pm.DAY * 10
        self.assertFalse(self.call('status')['invite'])

    def test_prefs(self):
        self.init(reminder='plan', schedule='周五', zone='Asia/Shanghai')
        self.task()
        self.now += 3 * pm.DAY
        self.assertTrue(self.call('status')['invite'])
        args = dict(reminder='active', schedule='周五', zone='Asia/Shanghai', job='sample')
        self.expect_error(self.call, 'prefs', **args)
        for state in ['active', 'paused']:
            args.update(verified=True, reminder=state)
            k = self.call('prefs', **args)['token']
            self.call('prefs', **args, confirm=k)
            self.assertFalse(self.call('status')['invite'])
        self.expect_error(self.call, 'prefs', reminder='never')
        args = dict(reminder='never', closed_job='sample')
        self.call('prefs', **args, confirm=self.call('prefs', **args)['token'])
        self.assertFalse(self.call('status')['invite'])

    def test_no_drafts(self):
        self.init(drafts=False)
        self.expect_error(self.task)
        self.assertIsNone(self.call('status')['can_review'])
        self.assertFalse((self.root / '.project-manager/state.json').exists())
        self.call('prefs', drafts=True, confirm=self.call('prefs', drafts=True)['token'])
        self.task()

    def test_git(self):
        self.git('init', '-b', 'main')
        self.init()
        self.assertFalse(self.git('status', '--porcelain'))
        self.assertFalse(self.git('remote'))
        check = self.call('scan')
        (self.root / '文件.md').write_text('x')
        self.expect_error(self.call, 'checkpoint', confirm=check['scan_token'])
        check = self.call('scan')
        self.assertIn('?? 文件.md', check['changes'])
        self.call('checkpoint', confirm=check['scan_token'])
        self.assertIsNotNone(self.call('scan')['previous'])
        self.task()
        self.pack()
        self.git('symbolic-ref', 'HEAD', 'refs/heads/other')
        self.expect_error(self.call, 'preview', id='R001')
        self.git('add', '-f', '.project-manager/settings.json')
        self.expect_error(self.task, '3')

    def test_isolation(self):
        self.init()
        self.task()
        p = self.root
        (p / 'x').mkdir()
        (p / 'docs').symlink_to(p / 'x')
        for target in ('/tmp/unwanted.md', '../a.md', 'AGENTS.md', '.env', 'a.sh', 'docs/out.md'):
            self.expect_error(self.pack, target=target)
        self.assertFalse(list((p / 'x').iterdir()))
        base = p / '.project-manager'
        (base / 'state.json').unlink()
        (base / 'state.json').symlink_to(base / 'settings.json')
        self.expect_error(self.call, 'status')

    def test_recover(self):
        self.init()
        self.task()
        k = self.pack()
        single = Path(self.call('export', id=k, revision=1)['draft'])
        sheet = Path(self.call('sheet')['draft'])
        old = pm.complete
        try:

            def broken(*args):
                raise OSError('simulated')
            pm.complete = broken
            self.expect_error(self.call, 'file', id=k, confirm=self.call('preview', id=k)['token'])
        finally:
            pm.complete = old
        self.assertTrue(self.call('status')['incomplete_write'])
        self.assertTrue(single.exists() and sheet.exists())
        self.expect_error(self.task, '2')
        self.call('reconcile')
        self.assertEqual(self.info()['status'], 'filed')
        self.assertFalse(single.exists() or sheet.exists())
        self.assertEqual((self.root / 'docs/P.md').read_text(), '已完成。\n')

    def test_lock(self):
        self.init()
        fd = os.open(self.root / '.project-manager', os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.expect_error(self.task)
        finally:
            os.close(fd)

    def test_cli(self):

        def run(action, d=None):
            return json.loads(subprocess.check_output([sys.executable, '-I', '-B', pm.__file__, '--root', str(self.root), action], input=json.dumps(d or {}).encode()))
        run('init', dict(mode='light', github='none', reminder='off', drafts=True))
        run('record', dict(key='abc', summary='摘要', test='通过', basis='模拟'))
        self.assertIn('1 条任务', run('status')['message'])
        self.assertEqual(run('list')['ledger']['tasks']['T001']['mode'], 'light')

    def test_due_input(self):
        self.init()
        self.task()
        k = self.pack(kind='learning')
        self.call('decide', id=k, revision=1, decision='hold', until=pm.timestamp(self.now + 60))
        self.now += 7 * pm.DAY
        self.assertFalse(self.call('status')['invite'])
        self.assertEqual(self.info()['current_status'], 'input')
        self.assertEqual(self.call('status')['counts']['待本人补充'], 1)
        self.expect_error(self.call, 'preview', id=k)
        self.expect_error(self.call, 'edit', id=k, revision=2, body='AI写的')
        self.call('edit', id=k, revision=2, body='本人补充', from_user=True)
        self.assertIn('本人补充', self.call('preview', id=k)['exact_addition'])

    def test_due_evidence(self):
        self.init()
        self.task()
        k = self.pack(kind='evidence')
        self.call('decide', id=k, revision=1, decision='hold', until=pm.timestamp(self.now + 5 * pm.DAY))
        self.now += 4 * pm.DAY
        self.assertFalse(self.call('status')['can_review'])
        self.now += pm.DAY
        self.assertTrue(self.call('status')['can_review'])
        self.assertFalse(self.call('status')['invite'])
        self.now += 3 * pm.DAY
        self.assertTrue(self.call('status')['invite'])

    def test_scan_repeated(self):
        self.git('init', '-b', 'main')
        self.init()
        f = self.root / 'a.txt'
        f.write_text('foo')
        before = self.call('scan')['scan_token']
        f.write_text('foobar')
        self.expect_error(self.call, 'checkpoint', confirm=before)
        self.assertNotEqual(self.call('scan')['scan_token'], before)

    def test_never(self):
        self.init(reminder='never')
        self.task()
        self.now += 90 * pm.DAY
        self.assertFalse(self.call('status')['invite'])
        self.assertTrue(self.call('status')['can_review'])

    def test_untracked_config(self):
        self.init()
        self.task()
        self.git('init', '-b', 'main')
        self.assertFalse(self.git('status', '--porcelain'))
        self.assertEqual(self.call('status')['context']['branch'], 'main')


if __name__ == '__main__':
    unittest.main(verbosity=2)
