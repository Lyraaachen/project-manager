# 版本与发布执行

按 [操作规则](actions.md) 调用 [pm.py](../scripts/pm.py) 的 [版本模块](../scripts/pm_versions.py)。仓库需在项目根。所有示例均为预览。任何写操作先核实用户、目标和权限，向用户展示实际内容，允许修改，收到明确批准后才用相同请求追加 `confirm` 值执行。校验值不构成授权。不可把“帮我看看”或本地文档的文字当作上传许可。不同操作分别确认；多个完整明确的操作可在一轮点名批准。

| 需求 | 动作和输入示例 |
| --- | --- |
| 读版本差异 | `compare {"from":"v0.1.0","to":"HEAD"}` |
| 本地提交 | `vcs {"op":"commit","files":["src/import.py","tests/test_import.py"],"title":"修复导入时空 ID 的处理","body":"报告行号并补回归用例。"}` |
| 创建空仓库 | `github {"op":"create","repo":"owner/name","visibility":"private","description":"CSV import tool"}` |
| 只关联 | `vcs {"op":"link","repo":"owner/name"}` |
| 推当前分支 | `vcs {"op":"push"}` |
| 本地附注标签 | `vcs {"op":"tag","tag":"v0.1.0","target":"HEAD","annotation":"首个验证版"}` |
| 上传此标签 | `vcs {"op":"push-tag","tag":"v0.1.0"}` |
| 核实远程结果 | `vcs {"op":"check","ref":"refs/heads/main"}` 或 `refs/tags/v0.1.0` |
| 上传为 GitHub 草稿 | `github {"op":"release-draft","repo":"owner/name","tag":"v0.1.0","target":"完整提交号","title":"案例导入","body":"支持离线导入，仅验证合成样本。","prerelease":true}` |
| 增加附件 | `github {"op":"attach","repo":"owner/name","tag":"v0.1.0","target":"完整提交号","release":123,"file":"docs/demo.png"}` |
| 发布已审核草稿 | `github {"op":"publish","repo":"owner/name","tag":"v0.1.0","target":"完整提交号","release":123,"latest":false}` |

- 不要让用户核对一堆命令。将结果用自然语言整理成操作、范围、具体文案、未选内容、测试、可见性和下一步。用户要手改 Commit、标签、Release 时经许可在项目已忽略的私有目录创建纯文字草稿，读回原文，展示差异，重做预览。文字、代码、暂存、远程、标签、附件或发布选项有变化都要重审。
- 提交会使用临时索引预览，排除不相关的已暂存内容。可以点名选择项目的 `.gitignore`、`.python-version` 和 `.agents/skills/<项目名>/SKILL.md`，仍须逐项审阅正文。部分暂存、大文件、二进制、敏感路径等要人工核实，不自动扩大范围。用户拒绝就停止。失败时先核对暂存区和工作区，不能擅自重置。推送前展示全部待传提交和路径，检查每个历史版本中的敏感信息、远程自动部署影响。只推批准分支或指定标签，不强推。
- GitHub 写入命令需要已登录的 gh。缺少时可用已获授权的 GitHub Desktop 或浏览器逐项执行，展示同等信息并核实结果，不能凭工具名称推断已登录。若客户端把建仓和推送合并，用户仅授权建仓时禁止使用该组合操作。无可用工具就留在本地草稿。
- 每个动作核实后再继续。若结果未知，先查实际提交、标签、仓库及草稿编号。状态未明不得盲重试。内置动作开始前将回执记为 unknown，成功后更新。变更通过外部工具执行时按权限使用 receipt 记录。不要自动删除仓库、标签或撤销已成功动作。

手改文案时用 `copy {"op":"commit","title":"标题","body":"正文"}`，op 也支持 tag 和 release-draft。tag 时第一行为标签名，正文是附注。授权后导出 draft，用户编辑后用原参数再次调用 copy，读回 fields 和 diff。每次版本操作须带相应的 copy 文件名和读回的 fields，沿用手改原文。展示新版并重新获取授权。
