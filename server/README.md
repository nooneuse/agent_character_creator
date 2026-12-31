# server/ (Apache-2.0)

[对话制作](../docs/conversation.md)从 `python3 -m server.cli workflow status --id demo --expected-revision 1` 开始。HTTP 和 MCP 使用同一个服务。主持记录与计费、项目版本和返工接回分开保存。

本地核心服务（Local Core）：
- 维护 `projects/<id>/project.json` 状态、目录资产与 `revision` 乐观锁；
- 统一封装 **Tripo 官方 API**、**腾讯云 TokenHub API**、对象存储预签名上传与生图 API；
- 按[对话授权](../docs/stage-approval.md)核对通道、任务和用量，维护 `provider_task_id` 任务账本与断点续查；
- 通过独立子进程调度 `blender/` 处理脚本。
