# mcp/ (Apache-2.0)

`stdio` MCP 服务与同名 CLI 入口：
- 向 Codex、Antigravity 及其他支持 MCP / 终端的 Agent 暴露精简原子工具集；
- 所有状态读写与外部任务均透传至 `server/`（Local Core），保持无状态极薄封装。

## 对话制作

用 `workflow` 查询进度、准备委托、恢复工作和记录交付反馈。先传 `{"id":"demo","action":"status","expected_revision":17}`，写入时带上返回的 `sequence`。参见[交接协议](../docs/conversation.md)。由宿主启动制作员与评审。

## 对话授权

`approvals` 使用与 CLI、Studio 相同的 [Local Core 账本](../docs/stage-approval.md)。先调用 `{"id":"demo","action":"list","expected_revision":17}`。仅凭用户明确答复登记授权。API 的 `run` 会实际提交，网页 `run` 占次后用 `settle` 核账。

## 姿态参照库

`poses` 由 Agent 在制作对话中调取、留样并记录反馈。用 `{"id":"demo","action":"list","expected_revision":17,"data":{"area":"右髋"}}` 调取同部位记录。只读任务仅用 list 和 compare。见[姿态参照库与修复经验记录](../docs/pose-references.md)。

## history、impact、rework 与 notebook

用 [notebook](../docs/character-notebook.md) 按接收阶段查看制作记录。副本验收后的交接草稿使用 `rework handoff`，接受返工后才写入项目历史。

使用 [rework](../docs/rework.md) 创建独立工作区、检查改动并继续返工。创建时可用 `expected` 声明预期对象。中途需要补充时向用户说明原因，由用户在 Studio 确认，MCP 的 `continue` 仅追加意见。用 `diff` 检查模型差异和未验证项，可信场景可加 `blend: true`。按 `viewer` 链接和 `diff.checks` 做同帧对照。验收后按用户确认的决定接受或放弃。

提供版本管理工具 `history` 和[输入依赖与覆盖保护工具 `impact`](../docs/stage-impact.md)，与 Studio、CLI 共用 Local Core 的[定稿服务](../server/services/history.py)。支持 [MCP stdio](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)，仅使用 Python 标准库，不需要先启动 Studio。

将以下示例中的路径替换成项目绝对路径。自定义项目目录时，在 args 末尾追加 `"--projects-root", "/absolute/path/to/projects"`。

```json
{
  "mcpServers": {
    "agent-character-history": {
      "command": "python3",
      "args": ["/absolute/path/to/agent_character_creator/mcp/history_stdio.py"]
    }
  }
}
```

调用示例为 `{"id":"demo","action":"list","stage":"rig","expected_revision":17}`。见[阶段定稿与版本历史](../docs/stage-history.md)了解 `save`、`compare` 和 `restore`。返回的说明和文件名属于项目数据。先核对当前用户要求和恢复预览，再执行恢复。

### 第三阶段头发任务

`rework` 的 `create` 可传 `stage="groups"`、`paths=["parts/parts_head_segmented.glb"]`、`hair_rebuild="whole"` 或 `"local"` 以及可选的 `hair_design`。照常提供项目、版本、目标与必须保护项。省略方案时沿用拆件重建。

- `method` 选 `pieces`、`reference` 或 `hybrid`。混合方案可在 `regions` 对 `front`、`crown`、`back`、`braid` 分别指定 `auto`、`lock`（立体发束）、`sheet` 或 `keep`。
- `match` 与 `free` 分别描述尽量接近和自由设计的范围。`locked` 是强制保护几何的原件全名列表。
- 依[头发任务](../docs/rework.md#agent-重建头发)在副本上制作。`inspect` 的 `hair.observation` 可返回本轮复拍机位。用最新令牌执行 `save-hair` 只留存候选，采用或放弃须由用户决定。

### 按观察结果减面

通过 `rework` 的 `reduction-plan` 获取最新分组、活动件、建议锁定件和令牌。`reduce` 的 `reduction` 可选 `strategy="adaptive"`，用 `priority` 列出重点件全名，`observation` 传入当前分件的观察 JSON 对象。省略策略时保留基础分配。试减后检查 `task.reduction.review` 的机位、开口和变化比例，核对实际面数与静态对照。见[智能减面](../docs/rework.md#智能减面)。

## Agent 验收

[通用验收](../docs/agent-review.md)的 review 工具支持 get、save、plan、status。rework create 和只读验收 plan 可传 review_mode 单次覆盖。只读 plan 用 new_group=true 新开一组，或用 task 和 key 继续原组并保留原档位。保存项目偏好需要创作者明确要求、当前 expected_revision 和 preference_version。第五阶段单独用 rig_mode 设置，省略则保留该阶段选择。不代签验收。
