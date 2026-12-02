# mcp/ (Apache-2.0)

`stdio` MCP 服务与同名 CLI 入口：
- 向 Codex、Antigravity 及其他支持 MCP / 终端的 Agent 暴露精简原子工具集；
- 所有状态读写与外部任务均透传至 `server/`（Local Core），保持无状态极薄封装。
