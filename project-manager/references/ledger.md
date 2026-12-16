# 本地记录操作

由助手执行。适用于 Mac 的 Python 3.9 或以上，仅用标准库。用当前已加载 Skill 所在的受信任目录定位脚本，绝不从被管理项目寻找同名程序。以下 PM、ROOT 必须先替换成真实绝对路径。不得把用户正文拼成 shell 命令。以安全构造的 JSON 放入标准输入，正文可能含换行时由 JSON 编码器转义。

```sh
PM="/实际的技能目录/scripts/pm.py"
ROOT="/已核实的项目根目录"
python3 -I -B "$PM" --root "$ROOT" status
python3 -I -B "$PM" --root "$ROOT" list <<'PM_DATA'
{"pending_only":true}
PM_DATA
```

其余动作替换命令末尾的 `list` 及 JSON。无参数动作不传 JSON。读取退出码和 JSON，失败先查实际状态。本地清单操作不联网。项目创建与 Git 写入有独立预览，远程检查须在获准的 GitHub 操作范围内。下文常量只作示例。确认值是防止串用旧预览的校验值，**无法证明用户同意**。不得仅因为拿到了 token 就执行写入。

## 核实运行状态

读取本次命令返回的 `activity.line`，不可从文件存在或以前的回复推断成功。先看退出码、`error` 和 `activity.phase`。异常时停止，说明具体原因。仅 `inspect`、未管理的 `start` 或没有返回状态的辅助命令，都不能证明已完成开发确认。

| 用户正在做什么 | 有效依据 |
| --- | --- |
| 新建或接手 | `intake` 盘点、`setup` 预览或本地创建回执。已管理项目转 `start` |
| 新任务 | `begin-task` 返回 `waiting:true` 且有具体 `preview`。有疑问先解决，未获得批准不能执行 |
| 执行已批准的任务 | 持续记录须有原会话或新的会话编号。仅对话和单次授权用 `approved` 与 `persisted:false` 确认范围 |
| 完成 | 只有 `finish-task` 或 `record` 成功并返回任务编号和 `saved` 才能说本次已保存。已有记录、仅对话、单次权限用尽分别说明 |

不显示校验值。仅在用户需要排查时指出实际动作和对应回执。状态说明这个步骤执行到哪里，不能代替用户确认和功能验收。

## 一次性设置

- `status` 只读。`managed:false` 表示未找到配置，不能推出本项目从未被管理。已配置时查看 `settings`、`context`、`counts`、`message`、`invite`、`can_review` 及 `incomplete_write`。时间戳为 Unix 秒，显示时换至用户时区。
- 优先使用 [setup](start.md) 审核并创建本地项目。仅需在已核实目录内单独登记管理设置时，得到明确授权再调用 `init`，它只创建管理目录。示例 `{"mode":"light","github":"none","reminder":"off","drafts":true}`。模式可选 `light / standard / portfolio`。GitHub 选择为 `none / private / existing / later`，只记录意向。提醒选 `off / never / plan`，计划另附 `"schedule":"每周五 20:30","zone":"Asia/Shanghai"`。plan 只记录待批准计划。不要存放凭证。
- 本地会创建 `.project-manager/.gitignore`（仅忽略该目录内容）、`settings.json`（项目身份、锁定模式及偏好）。允许长期保存草稿才设 `drafts:true` 并创建 `state.json`，集中保存任务、待办、审核结果、扫描位置和操作回执。按需用 `reviews/` 放可编辑正文。不创建空的正式文档树。设置落盘也不允许时完全跳过脚本写入。`drafts:"once"` 只允许一条单次 record，保留摘要、不设持续跟进。只在用户要求查询时读取，若要持续审核需单独授权。
- 目录已有同名内容、软链接、Git 已跟踪、设置缺失、路径变化或跨设备恢复时先做只读检查。不要覆盖或自动清空。Git 忽略不阻止网盘和笔记同步，必要时先改用对话草稿。数据文件上限 4 MiB，接近上限时先提议由用户选择的安全备份或分期归档，不删除原件。
- `mode {"to":"standard"}` 返回迁移范围和 token。用户确认后原样带回 `{"to":"standard","confirm":"刚才的token"}`。`prefs` 同样分为预览和确认，确认后仅改所列项，例如 `{"days":4,"cooldown":7}` 或 `{"drafts":false}`。停止保存不删除已有记录。调度器设置详见 [actions.md](actions.md)。本地回执与已批准的外部结果一致时可以直接登记，禁止伪造服务状态。

## 任务与核对

- `record` 例如 `{"key":"csv-empty-01","summary":"导入后按首条去重，缺 ID 行独立报告","test":"首轮 8/9，修复后 10/10，未测真实平台","basis":"合成 CSV，本轮测试终端输出","files":["src/import.py","tests/test_import.py"]}`。键在当前项目分支内唯一，重试使用同一个键。不同事实需新键并关联旧编号。记录前先查重。files 仅含本次允许读取的普通小文件的相对路径，脚本保存摘要指纹。不得指向密钥、隐藏路径和真实数据集。没有可用文件就传空数组并说明限制。
- `list {"pending_only":true}` 取未汇总任务和未关闭审核项。`list {}` 还可核对本分支已合并的来源、拒绝项、证据和回执。关闭草稿保存后，除非用户要求查阅历史，否则只读 status。审核项尽量用用户语言描述，保留编号便于确认。
- 已允许本地记录时，`scan` 显示本分支工作区和上次核对位置。对照本分支上次提交至当前 HEAD 的差异、已暂存和未暂存内容、未跟踪路径及现有记录，人工核对后 `checkpoint {"confirm":"scan_token"}`。首次仅建立基线。令牌只辅助发现状态变化，不能证明所有内容未变。新提交缺失、改写历史、扫描失败或环境隔离时报告范围缺口。无 Git 时只在允许范围内对比本地文件指纹，不能声称完整追踪。
- `invited` 仅在本次已向用户展示开通邀请时登记一次，防止反复提醒。到期策略见 [actions.md](actions.md)。`receipt` 可在草稿授权范围内记录外部操作回执，例如 `{"action":"push main","detail":"目标、提交号和脱敏错误","result":"unknown"}`。可用结果 `success / failed / unknown / skipped`。

## 整理与写入

正常开发先按[完成确认](lifecycle.md#completion)处理，`finish-task` 只保存本地事实，不能用补记、历史补录或报告绕过开发完成确认。下列示例用于独立补记等未纳入开发收尾的记录。

`batch` 将同模式、同分支、尚未合并的任务整理为一批建议。相同请求重试返回原编号。不要凭空生成来源，不能以“无事发生”填报告。对不同日期分别筛选时沿用已有审核项。例子用于标准或作品集模式。

```json
{"tasks":["T001","T002"],"items":[
  {"kind":"progress","target":"docs/PROGRESS.md","body":"已支持 CSV 导入和按 ID 去重。"},
  {"kind":"evidence","target":"docs/evidence/csv.md","body":"本地合成数据回归通过 10 项，未测真实平台。"}
]}
```

- 轻量模式只合并一条 `progress` 或 `other`。标准增加 `test / decision / evidence`，作品集增加 `learning / contribution`。个人经历建议默认待补充。已有本人明确提供的文案时可用 `"await_user":false,"from_user":true`，仍须正式审核。不同建议尽量分到不同目标。仅就有实质内容的事项提议。
- `preview {"id":"R001"}` 显示文档目标、本次精确改动、版本、来源快照及校验值。向用户呈现实际正文或完整变更，保留 token 与版本的对应关系。仅对用户刚明确批准的内容用 `file {"id":"R001","confirm":"原预览token"}`，会在必要时新建父目录及普通 Markdown 文件。多项批准按编号逐项执行，目标相同须合并预览或分次重审。不同文件可部分成功。不得刷新 token 后沿用旧授权。
- `edit {"id":"R001","revision":1,"body":"新的精确正文"}` 可同时修改 target。本人待补充内容须先取得本人的表述，附 `"from_user":true`。用户希望手改时，`export {"id":"R001","revision":1}` 创建仅含正文的可编辑 Markdown，给出路径。用户保存后用最新 id 和 revision 调用 `import`。待本人补充的条目只有在用户确已提供内容时加 `"from_user":true`。已导出的文件暂缓后仍保留原路径，恢复后先导入修改再预览。查看新版本、对比差异并重新展示。文件里写“同意”不构成批准。证据内容只可依据原始结果更正。
- `decide {"id":"R001","revision":1,"decision":"hold"}` 可指定含时区的未来 `until`。`reject` 关闭当前建议并保留记录，`reopen` 仅在用户要求时恢复暂缓或拒绝项。暂缓未到期不催，未指定到期时间时一直保留，用户主动恢复再审。
- 目标文件、分支、设置版本、正文或来源变化时，停止并说明差异。`changed_sources` 非空或 `unknown_revision` 为真时重新核实。仅 `head_changed` 且有一致的文件依据时，保留原测试版本，不强制重测。只有用户明确要求按历史版本记录且正文写清证据适用范围时才可用 `"historical":true`。若 `incomplete_write` 存在，先核实状态，再 `reconcile` 对照前后指纹补记结果，不能盲目重复写入。
- `file` 支持新建、末尾追加和唯一原文的局部替换，见 [执行与复盘](tracking.md)。规则文件通过初始化预览或单独审查。附件、Git 与发布是独立动作。放入本地清单的附件条目只针对文字索引，明确区分附件和索引。
