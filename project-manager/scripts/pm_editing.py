"""Local editable review sheets and release copy. Editing never authorises an operation."""
import difflib
from pathlib import Path
import re

from pm import LOCAL, atomic, current_status, digest, draft_path, read, regular, require, text


def location(root,name):
    require(re.fullmatch(r"(sheet|copy)-[0-9a-f]{20}\.md",name),"草稿名称异常")
    folder=root/LOCAL/"reviews"
    require(not (root/LOCAL).is_symlink() and not folder.is_symlink(),"草稿目录异常")
    return folder/name


def guard(root,item):
    if item.get("sheet"):
        require(digest(read(location(root,item["sheet"])))==item["sheet_hash"],
                "整份清单有手改内容，请先读取差异并导入")


def remember(item, path, body):
    """Track superseded manual exports by exact name and content, never by glob."""
    item.setdefault("exports", {})[path.name] = digest(body.encode())


def without_entry(raw, key):
    # Keep the other sections verbatim, including user edits and deferred entries.
    prefix, *sections = raw.split(b"<!-- pm:")
    keep = [s for s in sections if not s.startswith((key + " ").encode())]
    require(not prefix.strip() and len(keep) == len(sections)-1, "清单分段异常")
    return b"".join(b"<!-- pm:" + s for s in keep)


def retire(root, key, item):
    """Queue only the exports of a verified filing in the same save as its receipt."""
    copies = item.pop("exports", {})
    path = draft_path(root/LOCAL, key, item.get("manual_revision", item["version"]))
    if path.exists() or path.is_symlink():
        copies[path.name] = digest(item["body"].encode())
    if item.get("sheet"):
        copies[item["sheet"]] = item["sheet_hash"]
    for field in ("sheet", "sheet_revision", "sheet_header", "sheet_hash", "manual_revision", "replace"):
        item.pop(field, None)
    if copies:
        item["cleanup"] = {name: {"before": stamp} for name, stamp in copies.items()}


def prepare_sheets(root, items):
    # Save the expected hash before shortening a sheet so a crash is recoverable.
    for key, item in items.items():
        for name, job in item.get("cleanup", {}).items():
            if "after" in job or not re.fullmatch(r"sheet-[0-9a-f]{20}\.md", name):
                continue
            try:
                raw = read(location(root, name))
                if digest(raw) == job["before"]:
                    remaining = without_entry(raw, key)
                    job["after"] = digest(remaining) if remaining else None
            except (ValueError, OSError):
                pass  # cleanup reports any conflict after the receipt has been saved.


def cleanup(root, items):
    """Run after saving the receipt. A failed cleanup never retries the document write."""
    warnings = []
    for key, item in items.items():
        if item["status"] != "filed" or not item.get("cleanup"):
            continue
        for name, job in list(item["cleanup"].items()):
            try:
                is_sheet = re.fullmatch(r"sheet-[0-9a-f]{20}\.md", name)
                if is_sheet:
                    path = location(root, name)
                else:
                    match = re.fullmatch(re.escape(key) + r"-r([0-9]+)\.md", name)
                    require(match, "草稿名称异常")
                    path = draft_path(root/LOCAL, key, int(match[1]))
                require(not path.parent.is_symlink() and not (root/LOCAL).is_symlink(), "草稿目录异常")
                raw = read(path) if regular(path) else None
                after = job.get("after")
                if raw is not None and digest(raw) != after:
                    require(digest(raw) == job["before"], "文件有新改动，已保留")
                    remaining = without_entry(raw, key) if is_sheet else b""
                    if remaining:
                        require(digest(remaining) == after, "清单已变化")
                        atomic(path, remaining, raw)
                    else:
                        require(read(path) == raw, "草稿已变化")
                        path.unlink()
                if after:
                    require(digest(read(path)) == after, "清单需核实")
                    for other in items.values():
                        if other.get("sheet") == name and other["sheet_hash"] == job["before"]:
                            other["sheet_hash"] = after
                        if other.get("exports", {}).get(name) == job["before"]:
                            other["exports"][name] = after
                del item["cleanup"][name]
            except (ValueError, OSError) as exc:
                warnings.append(f"{key} · {name} 清理未完成，{exc}")
        if not item["cleanup"]:
            del item["cleanup"]
    folder = root/LOCAL/"reviews"
    if not warnings and not (root/LOCAL).is_symlink() and not folder.is_symlink() and folder.is_dir():
        try:
            folder.rmdir()  # Only succeeds if empty.
        except OSError:
            pass
    return warnings


def changes(a,b):
    return "".join(difflib.unified_diff(a.splitlines(True),b.splitlines(True),
                                        fromfile="原稿",tofile="手改稿"))


def sheet(root,v,cfg,ctx,d,now,importing):
    if not importing:
        ids=d.get("ids",[k for k,x in v["items"].items() if current_status(x,now) in ("open","input")])
        require(ids and len(set(ids))==len(ids),"没有可导出的审核项或编号重复")
        rows=[]
        for key in ids:
            x=v["items"][key]
            guard(root,x)
            if x.get("sheet"):
                related={k for k,y in v["items"].items() if y.get("sheet")==x["sheet"] and current_status(y,now) in ("open","input")}
                require(related<=set(ids),"请一起导出原清单中所有可编辑项")
            require(current_status(x,now) in ("input","open"),"先恢复暂缓项")
            path=draft_path(root/LOCAL,key,x.get("manual_revision",x["version"]))
            if regular(path):
                require(read(path).decode()==x["body"],"已有逐项手改稿，请先导入")
            require("<!-- pm:" not in x["body"],"正文中不能出现分段标记")
            rows.append(f'<!-- pm:{key} r{x["version"]} {x["target"]} -->\n{x["body"]}\n')
        body="\n".join(rows).encode()
        name="sheet-"+digest([cfg["project"],ctx["branch"],digest(body)])[:20]+".md"
        path=location(root,name)
        path.parent.mkdir(exist_ok=True,mode=0o700)
        if regular(path):
            require(read(path)==body,"保留现有手稿，请先核对")
        else:
            atomic(path,body)
        for key in ids:
            x=v["items"][key]
            if x.get("sheet") and x["sheet"] != name:
                x.setdefault("exports", {})[x["sheet"]] = x["sheet_hash"]
            x.update(sheet=name,sheet_hash=digest(body),sheet_revision=x["version"],
                     sheet_header=f'{key} r{x["version"]} {x["target"]} -->')
        return {"draft":str(path),"ids":ids,"sheet":name}
    name=text(d,"sheet")
    path=location(root,name)
    raw=read(path)
    segments=raw.decode().split("<!-- pm:")
    require(not segments[0].strip(),"请只编辑各段正文")
    seen=set()
    before={k:x for k,x in v["items"].items() if x.get("sheet")==name}
    require(before,"未找到对应分支的清单")
    updates={}
    for seg in segments[1:]:
        header,body=seg.split("\n",1)
        key=header.split()[0]
        require(key not in seen and key in before,"条目范围已变，核对原稿")
        seen.add(key)
        x=before[key]
        require(header==x["sheet_header"],"请勿编辑编号、版本和目标文件")
        body=text({"body":body.rstrip("\n")},"body",60000)
        if x["body"].rstrip("\n")!=body:
            require(current_status(x,now) in ("open","input"),"不能修改已关闭或暂缓项")
            require(x["version"]==x["sheet_revision"],"当前条目已更新，请合并最新版本")
            p=draft_path(root/LOCAL,key,x.get("manual_revision",x["version"]))
            if regular(p):
                require(read(p).decode()==x["body"],"检测到另一份逐条编辑")
            updates[key]={"revision":x["version"],"diff":changes(x["body"],body),"body":body}
    require(seen==set(before),"清单条目缺失，未修改任何记录")
    token=digest([ctx,cfg["project"],digest(raw),updates,before])
    if "confirm" not in d:
        return {"preview":updates,"token":token}
    require(token==d["confirm"],"清单已变")
    for key,x in before.items():
        x["sheet_hash"]=digest(raw)
        if key in updates:
            if current_status(x,now)=="input":
                require(d.get("from_user") is True,"待本人补充内容需由本人提供")
            p = draft_path(root/LOCAL,key,x.get("manual_revision", x["version"]))
            if regular(p):
                remember(x, p, x["body"])
            x.update(body=updates[key]["body"],version=x["version"]+1,status="open",at=now)
            x.pop("manual_revision",None)
            x["sheet_revision"]=x["version"]
    return {"edited":list(updates),"filed":[]}


def copy_text(root,cfg,ctx,d):
    op=text(d,"op")
    require(op in ("commit","tag","release-draft"),"请选择提交、标签或发布文案")
    title=text(d,"title",255)
    body=d.get("body","")
    require("\n" not in title and isinstance(body,str),"第一行只写标题或标签名")
    original=title+"\n\n"+body
    name="copy-"+digest([cfg["project"],ctx["branch"],op,original])[:20]+".md"
    p=location(root,name)
    p.parent.mkdir(exist_ok=True,mode=0o700)
    if not regular(p):
        atomic(p,original.encode())
    edited=read(p).decode()
    heading,rest=edited.split("\n\n",1)
    require(heading.strip() and "\n" not in heading,"标题和正文用一个空行分隔")
    fields={"tag":heading,"annotation":rest} if op=="tag" else {"title":heading,"body":rest}
    return {"draft":str(p),"copy":name,"fields":fields,"diff":changes(original,edited)}

