# .agents/skills/ (Apache-2.0)

Codex 与 Antigravity 共享的工程化 Skill 目录，按阶段组织工作流指引（如 `SKILL.md`）。

## 已上线 Skills

- [character-multiview-refs/SKILL.md](character-multiview-refs/SKILL.md) — 阶段 1：原画分析、8 视图参考图生成（含防“水母罩”/“僵尸手”规则、限流降级、镜像修图）、对齐拼图与资产登记
- [tripo-multiview-candidates/SKILL.md](tripo-multiview-candidates/SKILL.md) — 阶段 2：Tripo v3 / TokenHub `P2-20260801`（`quad=true`）多视图 3D 生成、防重扣费与 5 分钟 URL 过期落盘、Blender 4 视图质检与候选采用
- [mesh-segmentation-and-grouping/SKILL.md](mesh-segmentation-and-grouping/SKILL.md) — 阶段 3：`mesh/segment`（`v2.0-20260430`）粗分割、彩色部件 ID 质检、悬空配饰贴合微调、纹理/物理双独立分组与 `groups.json` 持久化
- [uv-texture-and-mtoon-assembly/SKILL.md](uv-texture-and-mtoon-assembly/SKILL.md) — 阶段 4：白底 3D 原位底稿防串色、双视角 `mesh/uv` + 4K `models/texture`、MToon 1.0 拼装、交互式头身比例调节台与腰腹/颅内质检补洞
- [vrm-rigging-and-springbone/SKILL.md](vrm-rigging-and-springbone/SKILL.md) — 阶段 5：无发绑骨输入与只读骨骼回填、CC0 素体权重隔离（手/指尖、振袖、腿环、肩头平滑）、VRM 1.0 SpringBone 与广袖重力垂坠、Web Studio 在线物理与姿态验收
- [vrm-facial-expressions/SKILL.md](vrm-facial-expressions/SKILL.md) — 阶段 6：眼球眼白阶梯拉平、拓扑 Laplace 嘴唇与干净内口腔/草莓舌 MToon 替换、防拉伸平滑眼睑帘片 + 全程跟随双眼皮折线与腮红保护（`references/eye-eyelid-polish.md`）、13 预设导出及 Web Studio 6 视角/仰视实机验收
- [vrm-release-export/SKILL.md](vrm-release-export/SKILL.md) — 阶段 7：用户显式署名与 VRM 1.0 许可元信息校验、512×512 头像渲染与 Shape Keys 归零、全贴图打包与同版本 `avatar.vrm` / `avatar.blend` / `bundle.zip` 导出与二进制校验
