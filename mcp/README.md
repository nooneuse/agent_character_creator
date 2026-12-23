# mcp/ (Apache-2.0)

`stdio` MCP 服务与同名 CLI 入口：
- 向 Codex、Antigravity 及其他支持 MCP / 终端的 Agent 暴露精简原子工具集；
- 所有状态读写与外部任务均透传至 `server/`（Local Core），保持无状态极薄封装。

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
