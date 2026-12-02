# Agent Character Creator — Agent 工作准则（Codex / Antigravity 通用）

在开始开发或制作任务前，请先阅读 [docs/mvp-spec.md](docs/mvp-spec.md) 与 [LICENSING.md](LICENSING.md)。

## 1. 洁净室与许可边界

- **严禁复用受限代码与资产**：不得从 Charakuru 或其他非兼容许可项目中复制代码、Skill 文案或提取素体（`weighted-body.blend` 等）。
- **保持目录许可隔离**：
  - `server/`、`mcp/`、`web/`、`.agents/`、`docs/` 遵循 **Apache-2.0**；
  - `blender/` 遵循 **GPL-3.0-or-later**，严禁将 `bpy` 脚本直接打包进 Apache-2.0 运行时进程，应保持独立子进程/命令行调用；
  - `assets/donor/` 遵循 **CC0-1.0**。

## 2. 架构与安全铁律

- **外部网络请求与密钥收口**：所有外部 API 调用（Tripo 官方 API、腾讯云 TokenHub API、对象存储预签名上传、外部生图 API）及 API Key 读取，必须统一封装在 `server/`（Local Core）内部。Agent 不得在终端里拼接 `curl` 直接调付费接口或暴露密钥。
- **防重复扣费**：提交外部付费任务前必须先展示供应商、接口、输入版本与任务数供用户确认（`confirmed=true` 才下单），并在请求发出后立即记录 `provider_task_id`；恢复中断工作时优先调用 `provider_job_sync`。
- **防误覆盖**：读写 `projects/<id>/project.json` 时必须携带 `expected_revision`，发现版本不一致立即停止写入并同步最新状态。

## 3. Blender 与 CC0 素体契约

- `blender/` 中的权重与物理脚本仅依赖 **VRM 1.0 标准 55 根人形骨骼命名与层级**，不得硬编码绑定某一个具体素体的私有拓扑或路径。
- 外部绑骨接口（Tripo / TokenHub）返回的 FBX **仅用于读取骨骼位置**，严禁覆盖本地已完成分件和贴图的网格与材质。
- 裙摆默认配置 `center` 锚定到 `hips`，验收时需验证走路与**静止左右横拖**下的穿模与翻折表现。

## 4. 阶段 Skills 入口（`.agents/skills/`）

- 阶段 1（正交参考图制作与登记）：[.agents/skills/character-multiview-refs/SKILL.md](.agents/skills/character-multiview-refs/SKILL.md)
- 阶段 2（多视图 3D 候选生成与质检）：[.agents/skills/tripo-multiview-candidates/SKILL.md](.agents/skills/tripo-multiview-candidates/SKILL.md)
- 阶段 3（粗分割与纹理/物理双分组）：[.agents/skills/mesh-segmentation-and-grouping/SKILL.md](.agents/skills/mesh-segmentation-and-grouping/SKILL.md)
- 阶段 4（Smart UV、防串色 4K 贴图、MToon 组装与头身比例调节台）：[.agents/skills/uv-texture-and-mtoon-assembly/SKILL.md](.agents/skills/uv-texture-and-mtoon-assembly/SKILL.md)
- 阶段 5（VRM 1.0 绑骨、分件权重隔离、SpringBone 物理与在线验收）：[.agents/skills/vrm-rigging-and-springbone/SKILL.md](.agents/skills/vrm-rigging-and-springbone/SKILL.md)
- 阶段 6（VRM 1.0 13 表情 Shape Keys、眼线同步闭合、拓扑防拉伸口腔与实机口型验收）：[.agents/skills/vrm-facial-expressions/SKILL.md](.agents/skills/vrm-facial-expressions/SKILL.md)
- 阶段 7（正式 VRM 1.0 元信息写入、512×512 缩略图与同版本 `avatar.vrm` / `avatar.blend` / `bundle.zip` 发布打包）：[.agents/skills/vrm-release-export/SKILL.md](.agents/skills/vrm-release-export/SKILL.md)
