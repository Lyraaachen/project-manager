"""Review exact Git and GitHub operations. No background publishing."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from pm import LOCAL, choice, context, digest, read, require, safe_path, text
from pm_tracking import relevant


def invoke(root, args, *, data=None, env=None, allowed=(0,)):
    environment={k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
    environment.update(GIT_LITERAL_PATHSPECS="1", GIT_TERMINAL_PROMPT="0", GH_PROMPT_DISABLED="1",
                       GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    if env:
        environment.update(env)
    proc=subprocess.run(args,capture_output=True,cwd=root,env=environment,input=data,timeout=90)
    require(proc.returncode in allowed, "操作未确认成功。请核对目标、权限和实际状态，不自动重试")
    return proc.stdout


def g(root,*args,**kw):
    return invoke(root,["git","-c","core.fsmonitor=false",*args],**kw).decode().rstrip("\n")


def ref(root,value):
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*",value) and ".." not in value, "版本名格式有误")
    return g(root,"rev-parse","--verify","--end-of-options",value+"^{commit}")


def compare(root,d):
    left,right=[ref(root,text(d,k,256)) for k in ("from","to")]
    return {"from":left,"to":right,"commits":g(root,"log","--oneline",left+".."+right),
            "changes":g(root,"diff","--stat","--no-ext-diff",left,right),
            "paths":g(root,"diff","--name-status","--no-ext-diff",left,right)}


def check_repo(root):
    require(Path(g(root,"rev-parse","--show-toplevel")).resolve()==root, "请在对应的 Git 根目录独立审核版本操作")
    require(not g(root,"ls-files","--unmerged"), "请先解决现有冲突")
    for name in ("MERGE_HEAD","REBASE_HEAD","CHERRY_PICK_HEAD","REVERT_HEAD","rebase-apply","rebase-merge"):
        require(not (root/g(root,"rev-parse","--git-path",name)).exists(), "存在尚未结束的 Git 操作，请先核对现场")


def publishable_path(name):
    return (name in (".gitignore", ".python-version") or
            bool(re.fullmatch(r"\.agents/skills/[a-z0-9][a-z0-9-]{0,62}/SKILL\.md",name)) or
            relevant(name))


def paths(root,d):
    names=d.get("files")
    require(isinstance(names,list) and names and len(set(names))==len(names),"请逐个列出文件")
    for n in names:
        require(isinstance(n,str) and n not in ("",".","..") and not n.startswith(("-","/"))
                and not set(Path(n).parts).intersection({"..",".git",LOCAL})
                and publishable_path(n),"不能选择隐私目录、管理文件或越界路径")
        p=root/n
        require(p.resolve().is_relative_to(root) and p.resolve()==p and not p.is_symlink(),"不能选择软链接")
        require((p.is_file() and p.stat().st_nlink==1) or (not p.exists() and
                (g(root,"ls-files","-z","--",n)==n+"\0" or
                 g(root,"ls-tree","--name-only","-z","HEAD","--",n,allowed=(0,128))==n+"\0")),
                "需选择明确的普通文件或已跟踪的删除项")
    return names


def commit_plan(root,d,ctx):
    require(not ctx["branch"].startswith("("), "请先确认目标分支")
    names=paths(root,d)
    staged=g(root,"diff","--cached","--name-only","-z").split("\0")
    for n in names:
        if n in staged:
            require(not g(root,"diff","--no-ext-diff","--name-only","--",n),"选中文件有部分暂存，请先拆分")
    title=text(d,"title",256).strip()
    body=d.get("body","")
    require(isinstance(body,str) and "\n" not in title and "\0" not in body, "请检查标题和正文")
    objects=(root/g(root,"rev-parse","--git-path","objects")).resolve()
    with tempfile.TemporaryDirectory() as td:
        obj=Path(td)/"objects"
        obj.mkdir()
        env={"GIT_INDEX_FILE":str(Path(td)/"index"),"GIT_OBJECT_DIRECTORY":str(obj),
             "GIT_ALTERNATE_OBJECT_DIRECTORIES":str(objects)}
        git=lambda *args:g(root,*args,env=env)
        git("read-tree",ctx["head"] or "--empty")
        git("add","-A","--",*names)
        diff=git("diff","--cached","--no-ext-diff","--no-textconv","--no-color","--full-index","--binary")
        changed=git("diff","--cached","--no-renames","--name-only","-z").split("\0")
        require(diff and set(names)==set(changed)-{""}, "文件为空、被忽略或不是实际改动，请重新选取")
        require(len(diff)<350000 and "GIT binary patch" not in diff,"大文件或二进制内容请单独审核")
        tree=git("write-tree")
    return {"title":title,"body":body,"files":names,"diff":diff,"tree":tree,
            "staged_excluded":[x for x in staged if x and x not in names],
            "index":digest(g(root,"ls-files","-s","-z"))}


def remote_url(root):
    url=g(root,"remote","get-url","--all","origin")
    push=g(root,"remote","get-url","--push","--all","origin")
    require(url==push and "\n" not in url and (re.fullmatch(
        r"(https://github\.com/|git@github\.com:)[\w.-]+/[\w.-]+", url)
        or (Path(url).is_absolute() and Path(url).is_dir())), "仅支持单一、读写一致的 GitHub 地址或本地测试仓库")
    require(g(root,"config","--bool","--get","remote.origin.mirror",allowed=(0,1))!="true","不允许镜像推送")
    return url


def remote_refs(root,target):
    return {line.split("\t")[1]:line.split("\t")[0] for line in
            g(root,"ls-remote","origin",target,target+"^{}").splitlines()}


def repo_id(d):
    name=text(d,"repo",210)
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][\w.-]*",name),"请使用 owner/repository 格式")
    return name


def tag_ref(root,d):
    name=text(d,"tag",180)
    require(not name.startswith("-") and re.fullmatch("[a-zA-Z0-9][A-Za-z0-9._/-]*",name),"标签无效")
    target="refs/tags/"+name
    g(root,"check-ref-format",target)
    return target


def plan_git(root,d,ctx):
    op=choice(d,"op",["commit","tag","link","push","push-tag"])
    check_repo(root)
    if op=="commit":
        return commit_plan(root,d,ctx)
    if op=="tag":
        tag=tag_ref(root,d)
        require(not g(root,"tag","--list",tag[10:]),"标签已经存在，不能覆盖")
        return {"ref":tag,"target":ref(root,text(d,"target")),"annotation":text(d,"annotation")}
    if op=="link":
        require("origin" not in g(root,"remote").splitlines(),"origin 已存在，不能替换")
        return {"name":"origin","url":"https://github.com/"+repo_id(d)+".git","push":False}
    url=remote_url(root)
    if op=="push-tag":
        target=tag_ref(root,d)
        oid=g(root,"rev-parse","--verify",target)
        tip=ref(root,target)
        require(not remote_refs(root,target),"同名远程标签已存在")
        branches=g(root,"ls-remote","--heads","origin").splitlines()
        require(any(line.split()[0]==tip for line in branches) or any(
                    g(root,"merge-base",tip,line.split()[0],allowed=(0,1,128))==tip for line in branches),
                "目标提交尚未核实属于远程分支，不能借标签暗中推送历史")
        return {"url":url,"ref":target,"oid":oid,"target":tip,"previous":None}
    require(ctx["head"] and not ctx["branch"].startswith("("),"请先选择有提交的本地分支")
    target="refs/heads/"+ctx["branch"]
    old=remote_refs(root,target).get(target)
    head=ctx["head"]
    require(old!=head,"目标已同步，无需重复推送")
    if old:
        g(root,"merge-base","--is-ancestor",old,head)
    span=old+".."+head if old else head
    commits=g(root,"log","--reverse","--format=%H %s",span).splitlines()
    files=sorted(set(g(root,"log","--format=","--name-only","--no-renames","-z",span).split("\0"))-{""})
    require(all(publishable_path(n) for n in files),"推送历史含隐藏或私有路径，需单独核实，不自动上传")
    return {"ref":target,"url":url,"oid":head,"previous":old,"commits":commits,"files":files,
            "impact":"只推此分支，可能触发工作流或部署"}


def execute_git(root,op,p,ctx):
    if op=="commit":
        names=p["files"]
        msg=p["title"]+("\n\n"+p["body"] if p["body"] else "")
        untracked=[n for n in names if (root/n).is_file() and not g(root,"ls-files","-z","--",n)]
        if untracked:
            g(root,"add","--",*untracked)
        check=commit_plan(root,p,ctx)
        require(check["tree"]==p["tree"] and context(root,True)==ctx, "提交前内容变化，保留当前暂存区")
        g(root,"commit","--only","--cleanup=verbatim","-F","-","--",*names,data=(msg+"\n").encode())
        commit=ref(root,"HEAD")
        require(g(root,"rev-parse","HEAD^{tree}")==p["tree"] and
                g(root,"log","-1","--format=%B")==msg.rstrip("\n"), "提交后的内容或文案需人工核对")
        return {"commit":commit,"remaining":g(root,"status","--short")}
    if op=="tag":
        g(root,"tag","-a","--cleanup=verbatim","-F","-",p["ref"][10:],p["target"],
          data=(p["annotation"]+"\n").encode())
        require(ref(root,p["ref"])==p["target"], "标签目标不符")
        return {"tag":p["ref"],"target":p["target"]}
    if op=="link":
        g(root,"remote","add","origin",p["url"])
        require(remote_url(root)==p["url"], "关联结果需核实")
        return {"linked":p["url"]}
    g(root,"-c","push.followTags=false","push","--porcelain","--recurse-submodules=no",
      "origin",p["oid"]+":"+p["ref"])
    require(remote_refs(root,p["ref"]).get(p["ref"])==p["oid"], "远程尚未核实")
    return {"pushed":p["ref"],"oid":p["oid"]}


def gh_api(root,path,method="GET",payload=None,missing_ok=False):
    require(shutil.which("gh"),"本机没有 gh，请改用 GitHub 已授权的界面并逐项核对")
    cmd=["gh","api","--hostname","github.com","--method",method,path]
    if payload is not None:
        cmd.extend(["--input","-"])
    proc=subprocess.run(cmd,cwd=root,capture_output=True,input=json.dumps(payload).encode() if payload is not None else None,
                        env=dict(os.environ, GH_PROMPT_DISABLED="1"),timeout=45)
    if proc.returncode and missing_ok and b"HTTP 404" in proc.stderr:
        return None
    require(proc.returncode==0, "无法核实 GitHub 响应，请查看实际状态")
    return json.loads(proc.stdout)


def plan_gh(root,d):
    op=choice(d,"op",("create","release-draft","publish","attach"))
    repo=repo_id(d)
    endpoint="repos/"+repo
    owner,name=repo.split("/")
    account=gh_api(root,"user")["login"]
    if op=="create":
        require(gh_api(root,endpoint,missing_ok=True) is None,"同名仓库已存在")
        return {"repo":repo,"account":account,"path":"user/repos" if account==owner else "orgs/"+owner+"/repos",
                "payload":{"name":name,"description":d.get("description",""),
                           "private":choice(d,"visibility",["private","public"])=="private","auto_init":False}}
    check_repo(root)
    require(remote_url(root).split("github.com")[-1].lstrip("/:").removesuffix(".git").lower()==repo.lower(),
            "仓库与 origin 不符")
    tag=tag_ref(root,d)
    refs=remote_refs(root,tag)
    target=ref(root,text(d,"target"))
    require(refs.get(tag+"^{}",refs.get(tag))==target,"远程标签不存在或提交不符")
    info=gh_api(root,endpoint)
    p={"repo":repo,"account":account,"private":info["private"],"tag":d["tag"],"target":target}
    if op=="release-draft":
        require(not gh_api(root,endpoint+"/releases/tags/"+d["tag"],missing_ok=True),"该版本已存在")
        p.update(title=text(d,"title",255),body=text(d,"body",60000),prerelease=d.get("prerelease") is True)
    else:
        require(type(d.get("release")) is int and d["release"]>0,"需要远程草稿编号")
        path=endpoint+"/releases/"+str(d["release"])
        data=gh_api(root,path)
        require(data["draft"] and data["tag_name"]==d["tag"],"需确认正确的远程草稿")
        p.update(path=path,title=data["name"],body=data["body"],prerelease=data["prerelease"],
                 assets=[{k:a.get(k) for k in ("id","name","size","digest","updated_at")} for a in data["assets"]])
        if op=="attach":
            filename=text(d,"file")
            require(relevant(filename),"附件路径不适合发布")
            blob=read(safe_path(root,filename))
            require(not any(a["name"]==Path(filename).name for a in p["assets"]),"不能覆盖同名附件")
            p.update(file=filename,size=len(blob),sha256=digest(blob))
        else:
            p.update(latest=d.get("latest") is True)
            require(not (p["latest"] and p["prerelease"]), "预发布不能设为最新正式版本")
    return p


def execute_gh(root,op,p):
    if op=="create":
        data=gh_api(root,p["path"],"POST",p["payload"])
        require(data["full_name"].lower()==p["repo"].lower() and data["private"]==p["payload"]["private"],
                "请核实仓库名及可见性")
        return {"repository":data["html_url"],"private":data["private"]}
    if op=="release-draft":
        args=["gh","release","create",p["tag"],"--repo","github.com/"+p["repo"],"--draft",
              "--verify-tag","--title",p["title"],"--notes-file","-"]
        if p["prerelease"]:
            args.append("--prerelease")
        link=invoke(root,args,data=p["body"].encode()).decode().strip()
        results=gh_api(root,"repos/"+p["repo"]+"/releases?per_page=100")
        match=[r for r in results if r["draft"] and r["tag_name"]==p["tag"] and r["name"]==p["title"]
               and r["body"].rstrip()==p["body"].rstrip()]
        require(len(match)==1,"请查找草稿，不要重复上传")
        return {"draft":match[0]["id"],"url":link}
    if op=="attach":
        path=safe_path(root,p["file"])
        require(digest(read(path))==p["sha256"],"附件变化")
        invoke(root,["gh","release","upload",p["tag"],str(path),"--repo","github.com/"+p["repo"]])
        assets=gh_api(root,p["path"])["assets"]
        require(any(a["name"]==path.name and a["size"]==p["size"] and
                    a.get("digest") in (None,"sha256:"+p["sha256"]) for a in assets),"请核对附件")
        return {"attached":path.name}
    result=gh_api(root,p["path"],"PATCH",{"draft":False,"make_latest":str(p["latest"]).lower()})
    require(not result["draft"] and result["tag_name"]==p["tag"],"请人工核实发布结果")
    return {"published":result["html_url"]}


def dispatch(root,action,d,ctx,cfg,state,now,persist):
    if action=="compare":
        check_repo(root)
        return compare(root,d)
    if action=="vcs" and d.get("op")=="check":
        target=text(d,"ref")
        require(re.fullmatch(r"refs/(heads|tags)/[a-zA-Z0-9._/-]+",target),"请提供完整远程引用")
        return {"url":remote_url(root),"remote":remote_refs(root,target)}
    require(not state.get("intent"), "先核实上次中断的写入")
    plan=plan_git(root,d,ctx) if action=="vcs" else plan_gh(root,d)
    op=d["op"]
    copy=d.get("copy")
    if copy:
        from pm_editing import location
        require(op in ("commit","tag","release-draft") and copy.startswith("copy-"),"手改稿类型有误")
        heading,body=(plan["ref"][10:],plan["annotation"]) if op=="tag" else (plan["title"],plan["body"])
        require(read(location(root,copy)).decode()==heading+"\n\n"+body,"手改稿变化，需重新读取")
    token=digest([cfg["project"],cfg["version"],ctx,action,op,plan,copy])
    if "confirm" not in d:
        return {"preview":plan,"context":ctx,"operation":op,"token":token}
    require(d["confirm"]==token,"代码、暂存区、远程、附件或文案已变，请展示新预览")
    receipt={"action":op,"token":token,"at":now,"branch":ctx["branch"],"result":"unknown",
             "object":{k:plan[k] for k in ("ref","oid","repo","tree","target","tag","file") if k in plan}}
    if cfg["drafts"]:
        state["receipts"].append(receipt)
        persist()
    result=execute_git(root,op,plan,ctx) if action=="vcs" else execute_gh(root,op,plan)
    if cfg["drafts"]:
        receipt.update(result="success",detail=result)
        persist()
    return {"operation":op,"verified":result}

