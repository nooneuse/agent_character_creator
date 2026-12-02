# Agent Character Creator

独立、开源、跨 Agent（兼容 Codex 与 Antigravity）的 3D 角色制作套件，覆盖从原画到可编辑 `.blend` 与可用 **VRM 1.0** 的完整流程。

详细设计见：[精简 MVP 规格书](docs/mvp-spec.md) · 许可边界见：[LICENSING.md](LICENSING.md) · 示范角色见：[Gemini Chan v1.0.0](gallery/gemini-chan/README.md)

## 核心特性

- **五标签页 Web Studio 工作流**：浏览器内贯通 `1. 参考图审校`、`2. 选模与 API`、`3. 分件与分组`、`4. 头身比例`、`5. VRM 验收发布`，并支持直接新建项目与本地资产上传。
- **七阶段模块化 Agent Skills**：`.agents/skills/` 完整沉淀正交参考图、多视角 3D 候选、分件双分组、Smart UV + 4K MToon 贴图组装、VRM 1.0 绑骨与 SpringBone、13 表情 Shape Keys 以及正式打包发布全流程。
- **按步骤自由混搭 + 防误扣费**：各阶段支持在 Tripo 官方 API（国内/国际）、腾讯云 TokenHub API、手动下载上传与本地 Blender 之间切换；默认采用 `confirmed=false` 安全 Dry-Run 预检与 `revision` 乐观锁。
- **洁净室单仓多许可**：主套件采用 `Apache-2.0`，独立 Blender 子进程脚本采用 `GPL-3.0-or-later`，内置标准 VRM 1.0 权重素体采用 `CC0-1.0`，展廊示范角色遵守各自 VRM Meta 授权。

## 目录结构

```text
agent_character_creator/
├── server/          # 本地核心服务：项目状态、外部 API 适配、任务账本与 Web API (Apache-2.0)
├── web/             # 5 标签页本地 Web Studio 前端：审图/选模/分组/调比例/物理表情预览/发布 (Apache-2.0)
├── .agents/skills/  # Codex 与 Antigravity 共享 7 阶段工作流技能 (Apache-2.0)
├── blender/         # 独立 Blender Python 子进程处理脚本 (GPL-3.0-or-later)
├── assets/donor/    # 基于 MPFB2/MakeHuman 独立制作的 CC0 权重素体 (CC0-1.0)
├── gallery/         # 示范角色作品展廊（含 Gemini Chan v1.0.0，各自遵循 VRM Meta 许可）
├── mcp/             # stdio MCP 接入说明与配置约定 (Apache-2.0)
└── docs/            # 规格书与工程文档 (Apache-2.0)
```

## 快速启动

1. **启动 Web Studio（需本地安装 Blender 4.x/5.x，可选配置环境变量）**

```bash
export TOKENHUB_API_KEY="your_tokenhub_key"   # 可选：腾讯云 TokenHub API Key
export TRIPO_API_KEY="your_tripo_key"         # 可选：Tripo v3 API Key（或使用 *_KEY_FILE 指定路径）

python3 -m server.web_server --host 127.0.0.1 --port 8788
```

2. 打开 `http://127.0.0.1:8788/?tab=refs` 即可新建角色或加载本地 `projects/<id>/` 项目。

3. **运行单元测试**

```bash
python3 -m unittest discover -s server -p "test_*.py" -v
```
