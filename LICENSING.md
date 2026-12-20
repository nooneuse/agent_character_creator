# 多许可分层说明（Monorepo Licensing Policy）

本仓库采用单仓多许可结构，按目录明确划分协议边界，确保工程扩展性与 Blender / 资产生态的合法合规。

## 许可矩阵

| 目录 / 模块 | 适用许可证 | 许可文本位置 | 说明 |
| --- | --- | --- | --- |
| 仓库根目录及 `server/`、`mcp/`、`web/`、`.agents/`、`docs/` | **Apache-2.0** | [LICENSE](LICENSE) | 主套件逻辑、协议接口、前端界面、CLI、MCP 与工作流文档。 |
| `web/motions/*.bin` | **CC BY 3.0 / CC BY 4.0** | [分文件署名与改编说明](web/motions/README.md) | ACCAD 与 100STYLE 动作数据独立授权，随 Studio 本地加载，不写入角色发布包。 |
| `blender/` | **GPL-3.0-or-later** | [blender/LICENSE-GPL-3.0.txt](blender/LICENSE-GPL-3.0.txt) | 依赖 Blender `bpy` API 的独立 Python 脚本与扩展模块，由本地服务通过独立子进程调用。 |
| `assets/donor/` | **CC0-1.0** | [assets/donor/LICENSE-CC0.txt](assets/donor/LICENSE-CC0.txt) | 基于 MPFB2 / MakeHuman CC0 基础资产独立制作的开源权重素体及元数据。 |
| `gallery/` | **各角色模型自带 VRM Meta 许可** | 各角色目录下的 `README.md` 与 `.vrm` 元数据 | 示范角色资产遵循其作者指定的 VRM 授权条款（非 `Apache-2.0`）。 |

## Clean-Room（洁净室）声明

- 本仓库所有代码、脚本、工作流提示词（`AGENTS.md` / `skills/`）以及 `assets/donor/` 中的权重素体均独立编写或基于合规 CC0/开源上游制作。
- 严禁从 Charakuru 或任何受专有/Source-Available 限制的套件中复制、翻译、提取或派生代码、Skill 文案、素体网格、骨架权重或示例资产。

## 用户产出物归属

- 使用本套件制作并导出的角色模型、贴图、`.blend` 与 `.vrm` 属于用户本人产出，本套件不主张任何所有权或分成要求。
- 用户输入原画、第三方模型资产及外部 AI/3D 生成服务（如 Tripo、TokenHub 等）的使用权利，仍需分别遵守其各自的服务条款与许可协议。
