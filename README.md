# Project Manager

**English** · [简体中文](#简体中文)

**An AI project management assistant for solo developers.** You decide what to build and when it’s ready. As you work, Project Manager helps you plan and set up the project, track progress and keep the docs up to date.

> **You**　“I’ve been working on something else for two weeks. Where did we get to?”
>
> **Assistant**　“The importer now skips duplicate rows. The tests passed on small files. We haven’t tried the full dataset yet. You put the progress bar on hold. I’d test a full import next.”

With ongoing notes, you can pick up a project in a new chat. Later, the same notes can help you explain a technical decision, show how you fixed a bug or describe your contribution in an interview.

[Get started](#get-started) · [Project files](#what-goes-where) · [Examples](#everyday-examples) · [Optional global rule](#optional-global-rule)

## What it helps with

| Your question | How the assistant helps |
| --- | --- |
| What’s worth building first? | Clarifies who it’s for, weighs up technical options and plans a first version you can test. |
| How do I get started? | Sets up a new project or checks the code, dependencies, docs and uncommitted changes in an existing one. |
| Has the assistant understood me? | Describes the intended behaviour, scope and checks before coding. You can change the plan or approve part of it. |
| Are we on track? | Breaks requirements into tasks and milestones. Tracks results, blockers and the next step on the current branch. |
| What still needs testing? | Checks each requirement against the evidence, including failures, fixes and gaps. You sign off the milestone. |
| Which docs have fallen behind? | Drafts progress notes and specific edits to outdated instructions. You can review several tasks together. |
| What’s changed since the last version? | Compares versions and prepares commits, tags and release notes for you to edit. |
| What can I show for the work? | Turns real examples into retrospectives, portfolio pieces or CV material. Checks which parts you did and where AI helped. |

## Get started

On macOS you’ll need Python 3.9 or later and an AI assistant that can load [Agent Skills](https://agentskills.io/home), read and write project files and run local scripts. The skill uses the Python standard library. New Python projects use `uv` and a local `.venv`. Web starters use Node.js. Existing projects keep their own tools.

1. On GitHub, choose **Code → Download ZIP** and unzip it. Find the inner `project-manager` folder containing `SKILL.md`, `agents/`, `references/` and `scripts/`.
2. Follow your assistant’s installation instructions for the whole `project-manager` folder. If it uses `~/.agents/skills/`, run `mkdir -p ~/.agents/skills` in Terminal, then press **⇧⌘G** in Finder, enter `~/.agents/skills/` and copy the folder there.
3. Open your project folder in your AI tool. In a new chat, select or name the `project-manager` skill and add your request. If the skill doesn’t appear, restart the tool.

If your assistant already recognises the skill, there’s no need to install it again. Back up your copy before upgrading.

**No global rule needed.** Invoke the skill explicitly when starting a task or returning in a new chat. The examples use `$project-manager`. Use your tool’s own syntax if it differs. You can reply normally as you work. Automatic selection can miss small edits. For frequent use, try the [optional global rule](#optional-global-rule).

| Try it | Send one of these to your assistant |
| --- | --- |
| Start in an empty folder | `$project-manager Help me plan a tool to organise photos by month. Leave the originals untouched.` |
| Take over a project | `$project-manager How do I run this site? Check what works and what’s missing. Don’t edit anything yet.` |
| Resume in a new chat | `$project-manager Where did I stop on this branch? What needs checking next?` |

### Set up a project

Project Manager recommends a mode and asks for three choices.

| Setting | Options |
| --- | --- |
| **Mode** | **Light** for a script, **Standard** for an app you maintain, **Portfolio** to track learning and personal contributions too |
| **GitHub** | Skip, create an empty private repository, link an existing one or decide later |
| **Review reminders** | Off for now, daily, weekdays, weekly, custom or stop suggesting them |

Decide whether to use local Git and project instructions. Choose **ongoing notes** to resume in another chat, or limit recording to **one summary** or **chat only**. Review the proposed files, contents, commands and first tasks before setup. Creating a remote or scheduling a reminder takes separate approval.

The mode stays with the project. Ask “What would change if I switched to Portfolio?” to check the impact before you decide. Earlier records carry over.

## What goes where

```mermaid
flowchart LR
    A[Plan] --> B[Set up or take over] --> C[Build and track] --> D[Test and document] --> E[Reflect and share]
```

**How far have we got?** With ongoing notes, Project Manager saves task results, checks and outstanding work locally. You can ask for progress even if you haven’t reviewed a single document.

**When do the docs change?** You choose the initial files. Later, Project Manager drafts updates as needed. In Standard mode, for example, approving the first progress note creates `docs/PROGRESS.md` if there’s no existing log. New entries go in the same file.

| Stage | File or folder | What goes in it |
| --- | --- | --- |
| Set up | `README.md` | What the project does and how to run it. Update commands and examples when usage changes. |
| Agree the scope | `docs/PRD.md` | Who it’s for, what’s in scope and how to check it. Standard and Portfolio offer this at setup. |
| Agree how to work | `AGENTS.md` · optional | Project instructions. The suggested wording lets contributors work without this skill. |
| Plan and develop | `.project-manager/` · local | Settings, tasks, milestones, results, unfinished work and pending edits. |
| Finish a feature or fix | **`docs/PROGRESS.md`** | What now works, what’s outstanding and what to tackle next. |
| Make a technical choice | `docs/DECISIONS.md` | The options, the reason for the choice and its consequences. |
| Check the result | `docs/EVALUATION.md` | What passed, what failed, what changed on retest and what’s still untested. |
| Archive evidence | `docs/evidence/` | Approved summaries of checks, examples and results. Screenshots and other attachments need permission. |
| Build a portfolio | `docs/LEARNING.md`, `docs/CONTRIBUTIONS.md` | Lessons, decisions and your part in the work, checked with you first. |

Project Manager reuses equivalent files. **Light** combines progress, usage and checks in the README or an existing log. **Standard** separates progress, tests and decisions as needed. **Portfolio** adds learning and contributions. A small change, such as renaming a button, can fit in one note in any mode.

### From a finished feature to updated docs

With ongoing notes enabled, Project Manager saves the results locally. When the feature looks ready, it asks once.

> **Assistant**　“All 12 Excel export tests passed, including the one for filenames with accents. Is the export feature finished? If so, I’ll put together the proposed documentation changes for you to review.”

If you ask for a fix, Project Manager keeps working and holds off on the list. **Once you confirm it’s finished**, Project Manager prepares the list without another prompt. If you’ve already said so, it skips the question. The project docs stay as they are until you approve the wording.

For example, here are **three proposed edits** based on a separate task to improve product search.

| Item | Destination | Proposed wording |
| --- | --- | --- |
| 1 | `docs/PROGRESS.md` | Append “Customers can search by product name. Price filters are still outstanding.” |
| 2 | `README.md` | Replace “Enter a product code” with “Enter a product name or code”. |
| 3 | `docs/EVALUATION.md` | Append “Full and partial names passed. Accented characters haven’t been tested.” |

> **You**　“Approve 1. I’ll edit 2 myself. Leave 3 for later.”

Only the progress log changes. Project Manager checks the saved text and removes its temporary draft. Edit in chat or Markdown, review the changes and approve, defer or reject each item. The same list is there if you’d rather review everything at the end of the day.

## Everyday examples

Each example stands on its own.

**Before coding**

> **You**　“Offer free delivery on orders of £50 or more after discounts.”
>
> **Assistant**　“I’ll check that the basket and checkout agree. Delivery should still cost extra at £49.99 and be free at £50. Refunds stay as they are. Shall I go ahead?”

Project Manager waits for your approval in every mode. Routine fixes and retests stay within the agreed scope. A change of scope needs a fresh decision.

**Checking progress**

> **You**　“What’s left in the first milestone?”
>
> **Assistant**　“You’ve signed off four of six tasks. Password reset is ready to try. Email delivery is blocked until we have a test account.”

**Checking a milestone**

> **You**　“Can I sign off uploads?”
>
> **Assistant**　“Valid files uploaded and unsupported formats were rejected. The log shows a timeout at 100 MB. Mobile browsers still need testing.”

**Preparing a commit**

> **Assistant**　“On `main`, I’d commit `login.html` and `tests/login.test.js` as ‘Fix the name field on the login form’. I’d leave the sample data out. Would you like to change the files or the message?”

You can edit commit messages, tags and release notes. Creating a repository, committing, pushing, tagging and publishing each need your approval.

**Preparing for an interview**

> **You**　“What could I talk about in an interview?”
>
> **Assistant**　“The booking test shows two requests for the last seat and only one booking. Did you design the locking rule, write the test or review the AI-generated code?”

**Project reviews** · Ask for a daily, weekly or monthly summary of results, decisions and outstanding work. It stays in chat unless you ask to add it to the review list.

## Returning to a project

Open the **same local folder and branch** and invoke `project-manager`. With ongoing notes, the assistant checks the agreed scope, saved results and current files. It flags changes it can’t account for, checks that tests still apply and picks up unfinished work. Deferred tasks stay on hold.

- **Status** · 🟢 Setup or ongoing notes · 🔵 Limited recording · 🟠 Something went wrong. If you’re unsure whether the skill ran, mention it explicitly.
- **Local records** · `.project-manager/settings.json` holds your choices. `state.json` in that folder keeps progress and pending edits. `reviews/` holds editable copies on request. With one-off or chat-only permission, the review list stays in the conversation. Git ignores the folder by default. A fresh clone won’t bring your notes back. Cloud storage may sync them.
- **Reminders** · By default, after three days without a review decision, Project Manager can offer a reminder when you return. If you put it off, it waits at least seven days before asking again.
- **Limits** · The skill runs when invoked. It can’t reconstruct unsaved conversations. To make changes on GitHub, sign in to the GitHub CLI (`gh`). Scheduled reminders need a scheduler. Both integrations have only been tested in simulation.

## Optional global rule

If your AI tool supports personal instructions, you can add a short rule to tell the assistant **when to use the skill**. It can still miss a request, so invoke `project-manager` explicitly if needed.

<details>
<summary><strong>Show setup steps and the rule to copy</strong></summary>

1. Open your AI tool’s personal or global instructions.
2. If your tool uses an instructions file, open or create it in the location it specifies. Adapt `$project-manager` in the rule below to your tool’s invocation syntax.
3. Back up your instructions. Append **one language version** below, keep your existing instructions and start a new chat.

```markdown
## Project management

- Use $project-manager to start or take over a project.
  In a managed project, use it before resuming work or making changes.
  Follow the skill’s workflow.
- Even for one file, check the project root for
  .project-manager/settings.json or an explicit agreement to use the skill.
- Skip ordinary questions. For one-off scripts or edits outside
  managed projects, use the skill only if I ask.
- If the skill is required but fails to load or run, or its result
  cannot be verified, explain the problem and stop.
```

Try asking “Where did we get to?” in a managed project. Look for the branch and saved progress in the reply. To undo the change, remove the block and open a new chat. Nothing needs to go in your shared repository.

</details>

---

## 简体中文

[English ↑](#project-manager) · [快速开始](#快速开始) · [项目文件](#项目进度和文档存在哪里) · [使用示例](#日常使用示例) · [可选全局规则](#可选全局规则)

**Project Manager 是一个面向个人开发者的 AI 项目管理助手。** 你提出想法、做关键决策、验收成果。助手在协助你写代码的同时，帮你规划和创建项目、跟进任务、记录开发过程、更新项目文档。

> **你**　“这两周我在忙另一个项目，上次做到哪儿了？”
>
> **助手**　“导入时已经能跳过重复行。小文件测试通过了，整批数据还没试过。你上次暂缓了进度条，建议接下来先验证整批导入。”

开启持续记录后，换个聊天也能接着做。以后整理作品集或准备面试，还能从这些记录里找出当时遇到的难题、为什么这样解决、怎样验证，以及你亲自做了什么。

### 它能帮你做什么

| 开发中遇到的问题 | 助手会怎么做 |
| --- | --- |
| 只有一个想法，从哪开始？ | 梳理目标用户和需求，比较技术方案，划出首版功能和验收标准。 |
| 新项目需要哪些文件？接手旧项目呢？ | 按项目类型建目录、配环境。接手时先查代码、依赖、文档和未提交改动，沿用现有工具。 |
| 担心 AI 理解错需求？ | 写代码前先说明预期效果、要改和不改的范围、怎么验收。你可以改方案或只批准一部分。 |
| 做到哪了，下一步做什么？ | 把需求拆成任务和里程碑，跟进当前分支的进度、卡点和下一步。 |
| 怎么知道功能真的做好了？ | 对照需求逐项核对测试依据，指出失败原因、修复结果和没测到的地方，由你决定是否验收。 |
| 改了功能，哪些文档也要更新？ | 拟好进度记录，找出过时的使用说明，给出具体改法。多次开发可以一起审核。 |
| 和上个版本有什么区别？ | 比较版本，整理要提交的文件，拟好可修改的提交信息、标签和发布说明。 |
| 做完了，怎么讲清楚自己的贡献？ | 根据真实开发记录整理复盘、作品集和简历素材，区分你做的工作和 AI 提供的协助。 |

### 快速开始

在 Mac 上需要 Python 3.9 或更高版本，以及能加载 [Agent Skills](https://agentskills.io/home)、读写项目文件并运行本地脚本的 AI 助手。Skill 只用 Python 标准库。新建 Python 项目用 `uv` 和独立的 `.venv`，网页模板用 Node.js。接手已有项目沿用原来的环境和工具。

1. 在 GitHub 点击 **Code → Download ZIP**。解压后找到内层的 `project-manager` 文件夹，里面有 `SKILL.md`、`agents/`、`references/` 和 `scripts/`。
2. 按所用 AI 工具的说明安装整个 `project-manager` 文件夹。如果工具使用 `~/.agents/skills/`，在终端运行 `mkdir -p ~/.agents/skills`，再在访达按 **⇧⌘G**，输入 `~/.agents/skills/`，把文件夹复制进去。
3. 在 AI 工具中打开项目目录，新建聊天，选择或点名使用 `project-manager`，再写你想做的事。如果找不到这个 Skill，重启工具再试。

如果 AI 助手已经能识别这个 Skill，就不用再装一份。升级前先备份旧版。

**不改全局规则也能用。** 开始新任务或换个聊天时，明确调用这个 Skill。下文用 `$project-manager` 举例，如果你的工具使用其他调用方式，请按实际用法替换。后续按正常对话回复即可。只靠自动识别可能漏掉小改动，经常用可以加一条[可选全局规则](#可选全局规则)。

| 想做什么 | 可以直接这样说 |
| --- | --- |
| 在空目录建项目 | `$project-manager 我想按月份整理照片。先帮我规划最简单能用的版本，别动原图。` |
| 接手已有项目 | `$project-manager 帮我看看这个网站怎么运行、哪些功能能用、还缺什么。先别改文件。` |
| 换个聊天继续 | `$project-manager 上次这个分支做到哪儿了？接下来还要验证什么？` |

#### 第一次设置项目

助手会根据项目规模推荐管理模式，并请你选择三项设置。

| 设置 | 可选项 |
| --- | --- |
| **管理模式** | 小脚本选**轻量**，长期维护的应用选**标准**，还想积累学习和个人贡献记录选**作品集** |
| **GitHub 仓库** | 不创建 / 新建空的私有仓库 / 关联已有仓库 / 以后再定 |
| **定时审核提醒** | 暂不开启 / 每天 / 工作日 / 每周 / 自定义 / 不再建议 |

你还可以决定是否启用本地 Git、添加项目约定，以及选择**持续记录、仅保存一次摘要或仅对话**。希望跨聊天接着做，就选持续记录。创建前可以预览文件正文、环境命令和首批任务。建远程仓库和开启定时提醒分别确认。

模式按项目固定。想调整时可以问“切到作品集模式会多记录什么？”看过影响、确认后再切换，原有记录保留。

### 项目进度和文档存在哪里

```mermaid
flowchart LR
    A[规划首版] --> B[新建或接手] --> C[开发与进度跟踪] --> D[验收与文档维护] --> E[复盘与展示]
```

**现在做到哪了？** 开启持续记录后，每次开发的结果、验证情况和遗留问题先保存在项目本地。即使还没审过文档，也可以随时问进度。

**进度文档什么时候建？** 初始化时先选好基础文件。以标准模式为例，如果项目还没有进度文档，第一次批准进度稿时才创建 `docs/PROGRESS.md`，以后在同一份文档里接着写。

| 什么时候 | 文件或目录 | 记录什么 |
| --- | --- | --- |
| 建项目、用法变化时 | `README.md` | 项目用途、运行方法。功能或命令变化后，更新说明和示例。 |
| 确定首版范围、需求变化时 | `docs/PRD.md` | 给谁用、做哪些功能、怎样算通过。标准和作品集模式在初始化时提供。 |
| 约定协作方式时 | `AGENTS.md`（可选） | 项目内的开发约定。使用默认模板时，没装这个 Skill 的人也能参与开发。 |
| 排计划、日常开发时 | `.project-manager/`（本地） | 项目设置、任务、里程碑、开发结果、中断点和待审内容。 |
| 完成功能、修复问题后 | **`docs/PROGRESS.md`** | 做成了什么、还有哪些问题、下一步做什么。 |
| 有重要技术取舍时 | `docs/DECISIONS.md` | 考虑过哪些方案、为什么这样选、有什么影响。 |
| 功能验证或里程碑验收时 | `docs/EVALUATION.md` | 通过项、失败原因、修复后的复测结果和未验证范围。 |
| 决定保留测试依据时 | `docs/evidence/` | 经你同意归档的测试样例和结果摘要。截图等附件另行授权。 |
| 整理作品集时 | `docs/LEARNING.md`、`docs/CONTRIBUTIONS.md` | 由你核实的学习收获、个人贡献和 AI 协助的部分。 |

已有同类文档会优先沿用，初始化时不用建一堆空文件。**轻量**把进度、用法和验证合成一条，放进现有日志或 README。**标准**按需分开记录进度、测试和决策。**作品集**再加上学习与个人贡献。只改按钮文案这样的小事，也可以合成一条记录。

#### 一个功能做好后，哪些内容会写入文档

以开启持续记录的项目为例。临近收尾，助手判断已达到约定要求时，会汇报结果并问一次。

> **助手**　“Excel 导出的 12 项测试都通过了，包括中文文件名。结果已保存在本地。这次开发可以算完成了吗？确认后，我会整理文档更新清单供你审核。”

还要改就接着调试，先不整理。**你确认完成后，助手会直接整理清单**，不用再说一次“帮我整理”。如果你已经明确说开发完成，也不会重复问。正式文件要等你看过具体内容、批准后才会改。

换个例子，商品搜索功能更新后，助手根据任务记录和测试结果，列出 **3 项待你审核的文档修改**。

| 编号 | 目标文件 | 准备怎么改 |
| --- | --- | --- |
| 1 | `docs/PROGRESS.md` | 追加“已支持按商品名称搜索，价格筛选尚未实现。” |
| 2 | `README.md` | 将“输入商品编号”替换为“输入商品名称或编号”。 |
| 3 | `docs/EVALUATION.md` | 追加“完整名称、部分名称搜索通过，带重音符号的字符还没测。” |

> **你**　“第 1 条通过，第 2 条我自己改，第 3 条暂缓。”

这次只更新进度文档，核实写入成功后清理对应临时稿。你可以在聊天或 Markdown 编辑器里改稿，看过新版再批准，也可以暂缓或拒绝。随手审和晚上集中审用的是同一份清单，没审完的下次还在。

### 日常使用示例

下面是几个互相独立的场景。

**写代码前，确认需求**

> **你**　“订单优惠后满 100 元免运费。”
>
> **助手**　“我会让购物车和结账页按同一规则计算。优惠后 99.99 元仍收运费，刚好 100 元免运费，两处都要验证。退款规则保持不变。可以开始吗？”

三种模式都会先等你确认。范围内的调试和复测不用反复问，范围变化时再确认。

**查进度，找出卡点**

> **你**　“第一阶段还差多少？”
>
> **助手**　“6 项任务里你已验收 4 项。密码重置可以试用了，邮件发送还缺一个测试账号。建议先验收密码重置。”

**验收里程碑**

> **你**　“文件上传可以验收了吗？”
>
> **助手**　“正常文件能上传，不支持的格式也能拦截。日志显示上传 100 MB 文件会超时，手机浏览器还没测。”

**准备一次提交**

> **助手**　“准备在 `main` 分支提交 `login.html` 和 `tests/login.test.js`，标题是‘修复登录表单的姓名字段’，不包含样例数据。文件范围或文案需要调整吗？”

提交信息、标签和发布说明都能先改再确认。建仓、提交、推送、打标签和发布分别授权。

**准备面试**

> **你**　“预约系统里有什么值得在面试时讲？”
>
> **助手**　“可以讲怎么避免重复预约。测试显示两人同时预订最后一个座位时，只有一人成功。你负责的是设计锁定规则、编写测试，还是审核 AI 生成的代码？”

**定期复盘**　可以让助手按天、周或月汇总成果、技术取舍和遗留问题。日报、周报和月报默认只在聊天里展示。想留作审核时，说“加入待审清单”即可。

### 换个聊天继续项目

回到**同一个本地项目目录和分支**，用 `$project-manager` 开始新对话。开启持续记录后，助手会核对已批准的范围、上次结果和当前文件，指出来源不明的改动、需要复测的地方，再从中断处接着做。暂缓的任务继续保留。

- **运行状态**　🟢 初始化或持续记录，🔵 记录权限受限，🟠 运行异常。拿不准是否调用时，直接点名使用。
- **本地记录**　`.project-manager/settings.json` 存项目设置，同目录的 `state.json` 存进度和待审内容。需要手改时才在 `reviews/` 生成可编辑副本。仅一次或仅对话时，清单只在聊天里展示。Git 默认忽略这个目录，重新克隆仓库不会带回记录，网盘仍可能同步。
- **审核提醒**　默认有待审内容满 3 天没处理，下次使用项目时助手可以询问是否设置提醒。选择稍后再问，至少间隔 7 天。
- **使用限制**　Skill 在调用时工作，无法还原没保存的聊天。写入 GitHub 需要已登录的 `gh` 客户端，定时通知需要调度工具。这两项外部集成目前仅做过模拟测试。

### 可选全局规则

如果所用的 AI 工具支持个人全局规则，可以加一条规则，只提醒助手**什么时候调用 Skill**。加了也可能漏掉个别请求，遇到这种情况仍可手动调用 `project-manager`。

<details>
<summary><strong>展开查看添加步骤和可复制的规则</strong></summary>

1. 打开 AI 工具的个人指令或全局规则设置。
2. 如果工具使用配置文件，按它指定的路径打开或新建文件。将下方的 `$project-manager` 换成该工具支持的调用写法。
3. 备份原有规则，保留原有内容，把下面这段追加到末尾。**中英文选一版即可。** 保存后新建聊天。

```markdown
## 项目开发与管理

- 新建、接手项目，或在已管理项目中继续工作、做任何修改时，
  先调用 $project-manager，遵循它的工作流程。
- 即使只改一个文件，也先找到所属项目根目录，
  检查 .project-manager/settings.json 或明确启用管理的约定。
- 普通问答、未纳入管理的临时脚本和单次修改，
  默认不启用项目管理，除非我明确要求。
- 应调用但无法加载、执行失败或结果无法核实时，
  说明原因并暂停。
```

可以在已管理的项目里试着问“上次做到哪儿了？”看看回复中有没有核对当前分支和已保存的进度。想取消时，删除刚追加的部分再开新聊天。这段规则只放在个人配置里，无需提交到项目仓库。

</details>
