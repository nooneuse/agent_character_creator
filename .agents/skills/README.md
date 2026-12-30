# .agents/skills/ (Apache-2.0)

Codex 与 Antigravity 共享的工程化 Skill 目录，按阶段组织工作流指引（如 `SKILL.md`）。

跨阶段沿用[对话授权](../../docs/stage-approval.md)。授权只涉及许可内的上传与付费，定稿、采用和发布另按各阶段要求处理。

## 已上线 Skills

- [阶段 1 · 参考图](character-multiview-refs/SKILL.md) — 原画、单图返修、头身四视图一致性与登记
- [阶段 2 · 候选模型](tripo-multiview-candidates/SKILL.md) — 导入、按需生成、任务找回、几何检查与用户选模
- [阶段 3 · 拆件与分组](mesh-segmentation-and-grouping/SKILL.md) — 拆件输入核对、纹理 / 材质 / 物理分组、可选绑骨标注与导出交接
- [阶段 4 · 贴图与组装](uv-texture-and-mtoon-assembly/SKILL.md) — 按组复用 UV、贴图与材质、局部视觉检查、比例调整和修补交接
- [阶段 5 · 绑骨与物理](vrm-rigging-and-springbone/SKILL.md) — 骨架检查、分件权重、SpringBone、动作与饰品跟随验收、局部返工
- [vrm-facial-expressions/SKILL.md](vrm-facial-expressions/SKILL.md) — 阶段 6：眼球眼白阶梯拉平、拓扑 Laplace 嘴唇与干净内口腔/草莓舌 MToon 替换、防拉伸平滑眼睑帘片 + 全程跟随双眼皮折线与腮红保护（`references/eye-eyelid-polish.md`）、13 预设导出及 Web Studio 6 视角/仰视实机验收
- [vrm-release-export/SKILL.md](vrm-release-export/SKILL.md) — 阶段 7：用户显式署名与 VRM 1.0 许可元信息校验、512×512 头像渲染与 Shape Keys 归零、全贴图打包与同版本 `avatar.vrm` / `avatar.blend` / `bundle.zip` 导出与二进制校验

## 按需经验参考

进入阶段时读取对应的 `SKILL.md`。任务包提供本轮输入、版本、用户要求和工具命令。仅当遇到具体问题或需要某种交付格式时，沿主流程里的链接打开相应参考。

| 阶段 | 遇到的问题 | 执行与交付 |
| --- | --- | --- |
| 参考图 | [侧发、手臂投影、左右不对称、重复部件](character-multiview-refs/references/view-consistency.md) | [对齐总览、局部清理与限流恢复](character-multiview-refs/references/reference-delivery.md) |
| 候选 | [薄片消失、单点相连、修复复查](tripo-multiview-candidates/references/geometry-review.md) | [网页导入、API 输入、下载与任务找回](tripo-multiview-candidates/references/candidate-delivery.md) |
| 拆件分组 | [网页格式拒绝、任务恢复与路线选择](mesh-segmentation-and-grouping/references/web-segmentation.md)、[运动边界、共享网格实例、饰品贴合](mesh-segmentation-and-grouping/references/motion-boundaries.md) | [分组格式、继承与清除、覆盖和导出核对](mesh-segmentation-and-grouping/references/group-draft.md) |
| 贴图组装 | [邻组串色、眼缘与唇影、材质更新](uv-texture-and-mtoon-assembly/references/surface-review.md) | [引导图、网页 UV 导入、API 预检与任务找回](uv-texture-and-mtoon-assembly/references/texture-delivery.md) |
| 比例调节 | [发型轮廓、内层露白、耳下与领口缺口](uv-texture-and-mtoon-assembly/references/hair-and-neck.md) | [保存比例、保留局部修补与返工验收](uv-texture-and-mtoon-assembly/references/proportions.md) |
| 绑骨与权重 | [骨架错位、缺少标注与校正](vrm-rigging-and-springbone/references/skeleton-checks.md)、[手指、袖口、肩部与跨腿牵扯](vrm-rigging-and-springbone/references/deformation.md) | [绑骨输入、任务恢复与表情交接](vrm-rigging-and-springbone/references/rig-delivery.md) |
| 物理与饰品 | [碰撞体引用、裙摆运动与挂点偏移](vrm-rigging-and-springbone/references/springs-and-attachments.md) | [返工差异与同帧对照](../../docs/rework.md#模型差异与同帧对照) |

### 维护约定

- 主流程保留输入输出、需要用户决定的事项、付费与版本保护、验收标准。工具已有的详细说明直接链接到项目文档。
- 影响费用或容易造成返工的选项，在对应的操作前简短提示。任务包按当前输入区分待办和待确认项。
- 经验按可观察的现象组织，说明适用条件、如何区分可能的原因、可选处理和复查方式。用相同视角或报告核对修改影响，明确未验证项。
- 将个案数据标为示例并注明出处。保留有意的不对称和运动设计。项目专用脚本、资产、绝对路径及凭据留在本地。
- 新参考从所属阶段的 `SKILL.md` 直接链接，说明何时需要。修改格式或命令时，用临时项目核对任务包与实际工具，避免两处维护同一套操作细节。
