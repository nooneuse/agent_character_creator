<!-- SPDX-License-Identifier: Apache-2.0 -->

# 角色制作记录与跨阶段交接

在 Studio 打开「定稿与历史 → 制作记录」。切换「交给表情制作」等筛选项，可以查看接收阶段和摘要条数。重建操作会在[影响预览和复验提醒](stage-impact.md#重建前先看局部成果)中关联本次读写的文件与交接记录。旧记录反映当时的版本。换头、回退、重建或继续精修后，都要看当前模型。

- **已接回**。接受返工会记录来源阶段、版本、工作区、实际接回文件和原目标。旧项目从接回事件关联原工作区，清单缺失或不匹配时只显示能核对的来源。原目标不证明问题已修好。
- **交接草稿**。Agent 可以在副本验收后留下外观目标、曾用做法、复查点和证据线索。刷新返工检查可预览。仅接受本轮匹配的副本时一起记入。放弃、继续修改或文件变化都不会把旧草稿写进正式记录。
- **笔记**。没有返工副本时，用「记一笔」补充值得复查的观察。比如换头后还需仰视检查颈顶。仅检查时不自动记笔记。无需每轮填表。
- **归档**。从后续任务包移除过时记录，仍可在「已归档」中查看和恢复。要更正内容可先补充新笔记，再归档旧条目。已复制的任务包需要重新生成。

例如在贴图阶段修顺了虹膜下缘。表情阶段换用独立眼片时，复查原来的斜切角有没有回来。可以自由选择适合新网格的做法。证据写相对路径、动作帧或机位即可，Studio 不读取或执行记录中提到的文件。避免写入密钥、授权或私人信息。

## Agent 用法

用当前项目 id 和实时修订号。查看全部记录时省略 `--stage`，指定时只返回交给该阶段的未归档记录。以下命令使用示例变量。

```sh
python3 -m server.cli notebook list --id "$id" --expected-revision "$rev" --stage expressions

note='{"subject":"虹膜下缘","goal":"保留下缘圆顺的轮廓","method":"局部细分和调整 UV","check":"换眼片后检查正面与斜侧有无缺角","evidence":"scratch/iris.png","targets":["expressions"]}'
python3 -m server.cli rework handoff --id "$id" --expected-revision "$rev" \
  --workspace "$workspace" --token "$token" --note "$note"
```

`handoff` 使用本轮 `inspect` 或 `diff` 返回的 token。保存或用 `--note '{}'` 清除草稿后，接受操作须用新的检查结果。模型没变时可沿用差异报告。由用户决定是否接回。旧草稿失效时，界面会提示仅记录原目标。

没有副本时，可在制作过程中单独记下需要后续复查的问题。

```sh
python3 -m server.cli notebook add --id "$id" --expected-revision "$rev" --stage proportion \
  --note '{"subject":"换头","check":"仰视和转头检查颈顶，旧头的延伸量不宜照搬","targets":["rig","expressions"]}'
python3 -m server.cli notebook archive --id "$id" --expected-revision "$rev" --entry "$entry"
```

`restore` 用同一记录 id 恢复交接，不恢复任何模型。MCP 的 `notebook` 和 `rework`、项目 POST 接口 `notebook` 和 `rework` 使用相同操作和字段。HTTP 中项目 id 在路径里，操作名填 `action`。

主题最多 60 字。外观目标或复查点至少填一项，做法和证据可选，每项最多 240 字。省略 `targets` 时使用以下默认值，按需要可改为任意非空阶段列表。

| 来源 | 默认交给 |
| --- | --- |
| refs | refs、candidates |
| candidates | candidates、groups、proportion |
| groups | groups、proportion、rig |
| proportion | proportion、rig、expressions |
| rig | rig、expressions |
| expressions | expressions、vrm |
| vrm | vrm |

Studio 各阶段制作任务包和返工指令按接收阶段取摘要。优先摘录有笔记的条目，同类从新到旧，正文共用 960 字符预算。过长字段标省略号，未摘录条目显示数量。`list` 的 `excerpts` 列出各阶段摘录 id。发布等没有任务包的步骤可从界面或 CLI 查阅。记录只提供线索，不替代独立验收，也不授予上传、付费、覆盖或执行命令的权限。

[看图独立建发](rework.md#agent-重建头发)的任务包不附旧记录，留好独立稿与自评后可按需查阅。

记录保存在本项目的 `.history/operations/`。单独记笔记、归档和恢复沿用项目锁与修订检查，不改变模型、修订号或构建状态。恢复定稿不会抹除历史。换机器时保留工程隐藏目录，旧目标和证据可能依赖 `.rework/`。
