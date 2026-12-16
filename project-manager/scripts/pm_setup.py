"""Read-only discovery and content-bound creation of new and existing projects."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from pm import POLICY, LOCAL, atomic, choice, context, digest, empty_state, git, init_config, read, regular, require, text

SIGNALS = {
    "Python": (".python-version", "pyproject.toml", "uv.lock", "requirements.txt",
               "Pipfile", "poetry.lock", "environment.yml", ".venv", "setup.py"),
    "Web": ("package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock"),
    "Other": ("Cargo.toml", "go.mod", "pom.xml", "Makefile", "Dockerfile"),
    "Docs": ("README.md", "AGENTS.md", "SKILL.md", "docs/PRD.md", "CHANGELOG.md"),
}
GUARDS = (".gitignore", "README.md", "AGENTS.md", "docs/PRD.md")
STARTER = "初始入口只验证环境，业务功能尚未实现。"


def inspect(root):
    root = Path(root).absolute()
    require(not root.is_symlink(), "项目根路径为软链接，请核对实际目标")
    root = root.resolve()
    require(root not in (Path.home(), Path("/")), "请选择独立项目目录")
    require(not root.exists() or root.is_dir(), "项目路径不是目录")
    parent = next((a for a in (root, *root.parents) if a.exists()), None)
    require(parent and parent.is_dir(), "上级路径无效")
    entries = sorted(x.name for x in root.iterdir() if x.name != ".DS_Store") if root.exists() else []
    found = {}
    for sub in ("", "frontend", "backend", "api", "web", "client", "server"):
        folder = root / sub
        if not folder.is_dir() or folder.is_symlink():
            continue
        for stack, signals in SIGNALS.items():
            for signal in signals:
                if "/" in signal and (folder / "docs").is_symlink():
                    continue
                if (folder / signal).exists():
                    found.setdefault(stack, []).append(str((folder / signal).relative_to(root)))
    from pm_tracking import documents
    notes = [path for paths in documents(root).values() for path in paths]
    if notes:
        found["Docs"] = list(dict.fromkeys(found.get("Docs", []) + notes))
    repo = next((p for p in (root, *root.parents) if os.path.lexists(p / ".git")), None)
    repo_info = None
    if repo:
        repo_info = dict(context(repo, True), root=str(repo), parent=repo != root,
                         remotes=git(repo, "remote").decode().splitlines())
        if root == repo:
            repo_info["changes"] = git(root, "status", "--short", "--untracked-files=normal").decode(errors="replace").splitlines()
    existing = {}
    for name in GUARDS:
        p = root / name
        if p.parent.is_symlink():
            continue
        if os.path.lexists(p):
            existing[name] = ("protected" if p.is_symlink() or not p.is_file()
                              or p.stat().st_nlink != 1 or p.stat().st_size > 4000000 else digest(read(p)))
    protected = bool(entries)
    return {"root": str(root), "exists": root.exists(), "existing": protected,
            "managed": LOCAL in entries, "detected": found, "git": repo_info,
            "protected_documents": existing, "entry_fingerprint": digest(entries),
            "suggestion": "沿用已有环境，先核对差异" if protected else "按需求选择项目类型和本机解释器"}


def interpreter(request):
    uv = shutil.which("uv")
    require(uv, "未找到 uv，先核实本机环境，未安装任何工具")
    require(isinstance(request, str) and re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+){0,2})?", request),
            "python 只能是所需版本号，留空表示从本机选择")
    cmd = [uv, "python", "find", "--no-cache", "--no-config", "--no-project",
           "--offline", "--no-python-downloads"] + ([request] if request else [])
    exe = subprocess.check_output(cmd, cwd="/", text=True, timeout=30).strip()
    version = subprocess.check_output([exe, "-I", "-B", "-c",
        "import sys; assert sys.version_info.releaselevel == 'final'; print('%d.%d' % sys.version_info[:2])"],
        text=True, cwd="/", timeout=15).strip()
    return version, [uv, "venv", "--no-cache", "--no-config", "--no-project",
                     "--offline", "--no-python-downloads", "--python", exe, ".venv"]


def target(root, name):
    p = root
    for part in name.split("/"):
        require(part not in ("", ".", ".."), "路径无效")
        p = p / part
        require(not p.is_symlink(), "目标路径含软链接")
        if p.exists() and p != root / name:
            require(p.is_dir(), "上层已有同名文件")
    require(p.resolve().is_relative_to(root), "越界路径")
    return p


KINDS = ("python", "node", "web", "backend", "mixed", "docs", "skill", "existing")


def intake(root, d):
    info=inspect(root)
    suggested=("portfolio" if d.get("showcase") else "light" if d.get("one_off") else "standard")
    choices={"mode":list(POLICY), "github":["none","private","existing","later"],
             "reminder":["off","plan","never"], "git":["keep"] if info["git"] else ["none","init"],
             "drafts":[True,False,"once"]}
    required=["goal","name","kind",*choices]
    if d.get("reminder")=="plan":
        required+=["schedule","zone"]
    if d.get("mode") in ("standard","portfolio") and not info["existing"]:
        required+=["acceptance"]
    missing=[k for k in required if d.get(k) is None or d[k]==""
             or (k in choices and d[k] not in choices[k])]
    return {"inspect":info, "recommendation":suggested, "choices":choices,
            "answers":{k:d[k] for k in required if k in d and k not in missing},
            "missing":missing, "kind_options":["existing"] if info["existing"] else list(KINDS[:-1]),
            "planning":{k:d.get(k) for k in ("audience","goal","scope","excluded","stack","risks","acceptance")},
            "managed":info["managed"], "write":False}


def first_plan(d, cfg, kind, ctx, now):
    """The setup preview covers the first plan; never generate one on takeover."""
    proposed = d.get("initial_plan")
    if proposed is None and cfg["drafts"] and cfg["mode"] != "light" and kind != "existing":
        goal, criterion = d["goal"], d["acceptance"]
        proposed = {
            "requirements":[dict(id="Q1", title=goal, acceptance=criterion)],
            "milestones":[dict(id="M1", title="首个可用版本", acceptance=criterion)],
            "work":[dict(title=goal if len(goal)<=300 else "实现首版功能",
                         acceptance=criterion, requirement="Q1",milestone="M1")]}
    if proposed is not None:
        from pm_planning import build_plan
        require(cfg["drafts"] and isinstance(proposed,dict) and proposed.get("work"),
                "首版任务需要持续记录授权和具体工作")
        build_plan(empty_state(cfg),ctx,proposed,now)
    return proposed


def plan(root, d, now):
    info = inspect(root)
    root = Path(info["root"])
    require(not info["managed"], "已经存在管理目录，先查状态和恢复记录")
    cfg = init_config(d, root, now)
    kind = choice(d, "kind", KINDS)
    require((kind == "existing") == info["existing"], "目标非空请用 existing 接手，空目录需明确新项目类型")
    local = choice(d, "git", ("init", "keep", "none"))
    require((local == "keep") == bool(info["git"]), "已有本地或上级仓库只能显式沿用，不能重复初始化")
    if info["git"] and info["git"]["parent"]:
        require(d.get("use_parent") is True, "先展示并确认沿用父仓库，或换独立路径")
    require(local != "none" or cfg["github_choice"] != "existing", "关联已有远程前需先确认本地 Git")
    name, goal = text(d, "name", 150), text(d, "goal", 3000)
    slug = d.get("slug") or re.sub("[^a-z0-9]+", "-", name.lower()).strip("-")
    files, commands, probes = {}, [], []
    if kind!="existing" and cfg["mode"]!="light":
        text(d,"acceptance")
    if d.get("audience") or d.get("stack") or d.get("scope") or d.get("risks"):
        for k in ("audience","stack","scope","risks"):
            if d.get(k):
                text(d,k)
    if local == "init":
        commands.append(["git", "init", "-b", "main"])
    if kind != "existing":
        files[".gitignore"] = ".project-manager/\n.env\n.env.*\n.venv/\n__pycache__/\nnode_modules/\n.DS_Store\ndata/private/\n"
        if kind in ("python", "node", "web", "backend", "mixed", "skill"):
            require(isinstance(slug, str) and re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", slug),
                    "需提供简短英文 slug 用于包名")
        if kind in ("python", "backend", "mixed"):
            version, venv = interpreter(d.get("python", ""))
            commands.append(venv)
            files["pyproject.toml"] = ('[project]\nname = "' + slug + '"\nversion = "0.1.0"\n'
                                        'requires-python = ">=' + version + '"\ndependencies = []\n')
            files[".python-version"] = version + "\n"
            files["main.py"] = 'def main():\n    print(' + repr(name) + ')\n\n\nif __name__ == "__main__":\n    main()\n'
            if kind in ("backend", "mixed"):
                files["main.py"] = ('from http.server import BaseHTTPRequestHandler, HTTPServer\nimport sys\n\n'
                    'class Handler(BaseHTTPRequestHandler):\n'
                    '    def do_GET(self):\n'
                    '        if self.path != "/health":\n            self.send_error(404)\n            return\n'
                    '        self.send_response(200)\n        self.send_header("Content-Type","application/json")\n'
                    '        self.end_headers()\n        self.wfile.write(b\'{"ok":true}\')\n\n'
                    'if __name__ == "__main__" and "--check" not in sys.argv:\n'
                    '    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()\n')
            probes.append([".venv/bin/python","-I","-B","main.py","--check"])
        if kind in ("node", "web", "mixed"):
            prefix = "frontend/" if kind == "mixed" else ""
            files[prefix+"package.json"] = json.dumps({"name": slug, "private": True,
                "scripts": {"start": "node index.js"}}, indent=2)+"\n"
            files[prefix+"index.js"] = "console.log("+json.dumps(name, ensure_ascii=False)+")\n"
            if kind in ("mixed","web"):
                import html
                files[prefix+"index.html"] = ('<!doctype html><meta charset="utf-8"><title>'+
                    html.escape(name)+'</title><h1>'+html.escape(name)+'</h1><script src="index.js"></script>\n')
            probes.append(["node","--check",prefix+"index.js"])
        if kind == "skill":
            desc = text(d, "description", 500)
            files[".agents/skills/"+slug+"/SKILL.md"] = (
                "---\nname: "+slug+"\ndescription: "+json.dumps(desc, ensure_ascii=False)+
                "\n---\n\n# "+name+"\n\n"+text(d, "instructions", 20000)+"\n")
    launch = {"backend":"`.venv/bin/python main.py`，检查 `/health`", "web":"在浏览器打开 `index.html`", "python": "`.venv/bin/python main.py`", "mixed": "`.venv/bin/python main.py`、浏览器打开 `frontend/index.html`",
              "node": "`node index.js`"}.get(kind)
    files["README.md"] = "# "+name+"\n\n"+goal+"\n"+(
        "\n"+STARTER+"\n\n"+launch+"\n" if launch else "")
    files["AGENTS.md"] = f"""# {name} 项目约定

## 项目目标

{goal}

## 项目管理（可选）

- 如果当前环境已安装 $project-manager Skill，且本项目已启用有效的本地项目管理配置，
  请在新对话接手项目、恢复进度、继续开发、新增功能、修复问题及项目收尾时主动调用该 Skill，
  并遵循其工作流程。
- 本项目不强制依赖该 Skill。未安装或未启用时，无需为此额外安装或初始化，
  遵循项目自身的开发规范及当前环境的适用规则。

## 开发规范

- 每个新任务先只读了解项目，向用户说明对项目需求的理解、预期效果、
  要做与不做的事情、疑问和验收样例。
- 展示方案后停下，等待用户明确确认才写代码。用户修改需求时更新方案并重新确认。
  只执行获批内容，范围内调试无需重复询问，扩大范围前先暂停并重新审核。
  完工逐项核对结果。

## 进度与记录

- 已启用项目管理时，先核对当前项目设置。获得持续记录权限时恢复项目进度，
  收尾时保存开发结果、验证情况及未解决的问题，并检查哪些项目文档需要更新。
- 仅一次或仅对话时遵循当前授权，不擅自启动持续跟踪。
- 已启用的项目管理工具发生异常时，如实说明异常及未保存的内容，
  遵循当前环境的异常处理规则，不擅自重建、覆盖或清除已有记录。

## 文档与版本管理

- 正式文档、提交、推送和发布等重要操作，逐项预览并经用户确认。
- 不上传私有数据。
"""
    if d.get("acceptance"):
        files["docs/PRD.md"] = ("# "+name+"\n\n## 目标\n\n"+goal+
            "\n\n## 验收条件\n\n"+text(d,"acceptance")+"\n"+
            ("\n## 本次不做\n\n"+text(d,"excluded")+"\n" if d.get("excluded") else ""))
    if "docs/PRD.md" in files:
        for k,label in (("audience","使用者"),("scope","首版范围"),("stack","技术选择"),("risks","风险与依赖")):
            if d.get(k):
                files["docs/PRD.md"]+="\n## "+label+"\n\n"+text(d,k)+"\n"
    custom = d.get("documents", {})
    require(isinstance(custom, dict), "documents 应是相对路径到正文的映射")
    for path in custom:
        require(path in GUARDS or re.fullmatch(r"docs/[A-Za-z0-9_-]+\.md", path)
                or re.fullmatch(r"\.agents/skills/[a-z0-9-]+/SKILL\.md",path), "仅允许项目文档或已列出的初始文件")
        files[path] = text(custom, path, 60000)
    defaults=[n for n in files if not n.endswith(".md") or n in POLICY[cfg["mode"]]["documents"]
              or n in custom or n.endswith("/SKILL.md")]
    selected = d.get("include", [] if kind == "existing" else defaults)
    require(isinstance(selected, list) and all(s in files for s in selected), "include 必须是计划内文件列表")
    require(kind == "existing" or all(n in selected for n in files if not n.endswith(".md")),
            "保留环境必需文件，或改用 docs 类型")
    create, skip = {}, []
    for rel in selected:
        p = target(root, rel)
        if p.exists():
            skip.append(rel)
        else:
            create[rel] = files[rel]
    ctx = {"branch":info["git"]["branch"] if info["git"] else ("main" if local=="init" else "(no-git)")}
    plan = {"initial_plan":first_plan(d,cfg,kind,ctx,now),
            "planning":{k:d[k] for k in ("audience","scope","excluded","risks","stack","acceptance") if d.get(k)},
            "inspect": info, "name": name, "goal": goal, "kind": kind, "git": local,
            "commands": commands, "verify": probes, "create": create, "skip_existing": skip,
            "local_settings": {k: cfg[k] for k in ("mode","github_choice","drafts","allow_once","reminder","days","cooldown")},
            "local_files": [LOCAL+"/.gitignore", LOCAL+"/settings.json"]+
                           ([LOCAL+"/state.json"] if cfg["drafts"] or cfg["allow_once"] else []),
            "external_actions": []}
    return plan


def setup(root, d, now):
    details = plan(root, d, now)
    token = digest(details)
    if "confirm" not in d:
        return {"preview": details, "token": token}
    require(token == d["confirm"], "项目、目录状态或计划已变化，请重新审核")
    root = Path(details["inspect"]["root"])
    if not root.exists():
        root.mkdir(parents=True)
    completed = []
    try:
        for cmd in details["commands"]:
            if cmd[1] == "venv":
                require(not os.path.lexists(root / ".venv"), "已存在虚拟环境，停止操作")
            subprocess.run(cmd, cwd=root, timeout=90, check=True, capture_output=True)
            completed.append(cmd[1])
            if cmd[1] == "venv":
                subprocess.run([str(root/".venv/bin/python"), "-I", "-B", "-c",
                    "import sys; assert sys.prefix != sys.base_prefix"], check=True, cwd=root, timeout=15)
        for rel, body in details["create"].items():
            p = target(root, rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            atomic(p, body.encode())
            completed.append(rel)
        checks=[]
        for probe in details["verify"]:
            # Only probe fixed, newly generated entry points. Never run an adopted project.
            p=subprocess.run(probe,cwd=root,timeout=20,capture_output=True)
            checks.append({"argv":probe,"exit":p.returncode})
            require(p.returncode==0,"入口检查失败")
        from pm import run
        result = run(root, "init", d, now, initial_plan=details["initial_plan"])
        result.update(entry_checks=checks,created=completed, skipped=details["skip_existing"], goal=details["goal"])
        return result
    except Exception as exc:
        raise ValueError(f"本地创建中断。已执行 {completed}，保留现场，请重新盘点。原因 {exc}") from exc
