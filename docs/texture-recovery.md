<!-- SPDX-License-Identifier: Apache-2.0 -->

# 贴图返回后的分件恢复

在第 4 阶段的「组装模型」中执行组装时，Blender 对照第 3 页的 `work/parts_classified.blend` 和各组实际输入。原始 GLB 和分类场景保持不变。和以往一样，组装会更新工作场景和预览，覆盖前先看[制作状态](stage-impact.md)。

## 怎么看结果

展开右侧的「上次组装 · 分件恢复」可查看每组的输入网格数、输出件数和匹配三角面数。更换输入后需重新组装才有新结果。有待复核项时自动展开，旧项目缺少报告时不显示此栏。

| 结果 | 含义 | 建议 |
| --- | --- | --- |
| 已恢复 | 返回件合并或打散了原分件，按第 3 页的顶点与三角面重建，并带回逐面材质和面角 UV | 看接缝、内外表面和小配件，确认可动物件仍是独立网格 |
| 已保留 | 逐面核对证明每个返回网格恰好对应一个原件 | 沿用返回网格并补回标注 |
| 复核 | 匹配不确定、使用了局部修模兼容路径，或缺少 UV、底色贴图等 | 先看该组原因。灰模或纯色材质可能符合本轮设计 |

匹配成功只说明几何归属有依据。底色图检测不能判定串色、透明效果或贴图质量。定稿前仍要查看[组装局部视图](assembly-inspection.md)。进入第 5 页后再验证权重和物理运动。

## Agent 读取与排查

`POST /api/projects/<id>/assemble` 和项目查询都返回 `assembly_params.part_recovery`，磁盘文件为 `work/assembly_params.json`。按纹理组读取，包含自定义组。

- `status` 为 `restored`、`retained`、`local_edit` 或 `review`。同时核对 `textured_groups`、`clay_fallback_groups` 和 `warnings`。检查 `input_meshes`、`output_parts` 与 `expected_parts`。件数相等本身不能确认归属。
- `source_triangles`、`returned_triangles` 和 `matched_triangles` 记录分类场景、返回件和唯一匹配的三角面数。面数不同或预检提前结束时不做严格匹配。此时匹配数为 0。完成匹配计算后，`max_relative_error` 记录候选面角逐轴误差相对于组最长边的最大值，`winding_resolved` 记录用朝向区分的面数。
- `unmatched`、`ambiguous` 和 `competing` 分别表示找不到对应面、有多个同等候选、多个原面争用一个返回面。查看 `reason` 和 `examples`。示例的 `part` 是分类场景对象名，`triangle` 是该对象内从零开始的 Blender `mesh.loop_triangles` 索引。
- `uv_parts` 是带 UV 的输出件数。检查 `materials`、`base_images`、`missing_base_color` 和 `material_groups`。按 `physics_groups` 和 `rig_parts` 初筛标注，必要时对照原件逐个检查 `acc_orig_name`、`acc_physics_group`、`acc_rig_group` 与 `acc_material_group`。
- 有歧义先核对输入版本、是否重新拓扑和是否有重合面。保留原件，在副本上局部处理后重验。未能证明归属的组合网格只保留预览用的近似分组，不能凭物体排列顺序决定整件绑骨。

## 匹配边界

在包围盒逐轴拟合前，双方分别居中，按各自最长边等比归一化。用面中心找候选，比较三角形三角点的六种排列，逐轴误差上限为组最长边的 0.004%。只有其他确定匹配的面提供了一致的绕序证据，才用朝向区分正反重合面。检查整个组的一一对应关系后再替换。

重建沿用原始顶点连接和导出的三角划分。四边面可能沿导出对角线拆开，以便两侧带不同的 UV 和材质。按返回件面角转移 UV 层、法线和材质，不要求固定分辨率。无法安全转移的情况（如需要重建的返回件带顶点色、形态键或 UV 层不一致）会保留返回网格并提示复核。上身发生面数变化时仍可尝试既有的单部件局部修模兼容路径，单独标为 `local_edit`。
