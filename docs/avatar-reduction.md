<!-- SPDX-License-Identifier: Apache-2.0 -->

# 整身预算与只读试减

这条本地路径只生成副本，沿用返工目录、CLI、MCP 和 Studio 只读对照。只对自己信任的 Blender 场景运行。准备已登记且与工作文件一致的 VRM 预览和可编辑场景。使用项目实际版本号。单组 UV 前减面仍用[第三阶段智能减面](rework.md#智能减面)。

## 第六页面部试减

**首次制作**时，在「制作方式」勾选生成后另做面部减面副本。默认关闭。基础表情仍走原有备份与覆盖确认。导出后核对 13 项有效绑定，按已识别的脸皮和口腔网格尝试保留约 80% 的选中件面数。失败、取消或放弃试减均保留未减版。切换项目或版本后请从对应项目重新打开。

**已有表情**时，在「试演检查」或「局部精修」点「面部试减」，直接使用当前登记的同版 Blend 和 VRM。按表情绑定选件并填写选中件合计保留面数，可预览整身净收益。旧文件缺少分区记录时，建议仅根据有效眨眼或元音绑定及面数估算，请核对是否包含眼妆等细件。已优化件默认不勾选。

CLI 示例使用项目的当前版本。先读清单，手动方案替换 token、件名和目标。MCP 传同名操作和 `face_reduction` 对象。首次生成后也可将第二条的参数改为 `--face-reduction '{"automatic":true}'`。

```sh
python3 -m server.cli rework expression-plan --id demo --expected-revision 3
python3 -m server.cli rework expression-reduce --id demo --expected-revision 3 \
  --face-reduction '{"token":"清单返回的 token","parts":["LidL","LidR"],"target":2800}'
```

目标按两面递减，未选件不参与分配。查看 `task.expression_reduction` 的局部与整身实得面数、峰值、未达标和缺失绑定。试减只生成返工副本。无法对应的形态键会保留或阻止试减，未达目标的候选只能对照。调整时从未减版再试。

用「比较模型」核对配对差异。打开只读验收的「表情结构检查」，默认用同版未减稿做原件对照。结合峰值姿态复查过渡、眼线、肤色、口型、侧脸、视线与联动。只对最终交付派审一次，沿用[任务验收模式](agent-review.md)。用户在 Studio 采用后，备份和登记覆盖同版场景与预览，在 `source_meta.expression_reduction` 中标记优化件和文件摘要。原生成网格图只作未减版历史，减面后以导出 VRM 为准。可在「定稿与历史」恢复。

## 让 Agent 分配

以下用示例项目和版本号。CLI 的 `--avatar` 与 MCP 的 `rework.avatar` 使用同一份 JSON。

```sh
python3 -m server.cli rework avatar-plan --id demo --expected-revision 3 \
  --avatar '{"brief":{"mode":"exact","target":80000}}'
```

- 在返回的 `directory` 里看 `shape.png`、`ids.png` 的正面、侧面和背面，用 `parts.json` 的节点名、RGB 和可见性对照。静态采样需要 Node 22.14+，失败时保留基础分配并提示。编号是当前输入内唯一的节点名。面数含预览中活动场景内的所有网格，外部未装入的附件不计入。
- `brief` 由创作者给定。可选 `exact` 精确面数、`limit` 上限或 `percent` 整数保留百分比。比例按母版四舍五入到整数后精确匹配。`editable` 限定允许变更的分件，`locked` 指定锁定件，`focus` 指定软重点，三者均为名称数组。修改限制后重新试算。输入身份包含项目、版本、登记文件摘要和采样结果。
- 先看模型在 Studio 中的原材质和动作，再调整本地 `template.json` 的**副本**。保留 token 与 brief。空的 edits 使用自动分配。也可逐件填写整数定额 quota、重点 focus、必须保留的 Blender 顶点编号 pins 和理由 reason。顶点编号须来自同版原始场景，不能用 VRM 导出索引代替。没有指定定额的可动件共同承担余数。分件定额达到原数时该件原样保留。
- 例如把下面的列表写入 edits，对应名称、面数及奇偶性须按当前模型替换。

```json
[
  {"part":"Ribbon","quota":820,"reason":"保住领口褶线，复看侧面"},
  {"part":"Sleeve","focus":true,"reason":"抬臂时保持袖山轮廓"}
]
```

```sh
python3 -m server.cli rework avatar-reduce --id demo --expected-revision 3 \
  --avatar "$(cat my-plan.json)"
```

返回的 `task.avatar` 包含逐件原数、分配、实得、保护原因或拒绝折叠统计。总数及每个硬配额均经 VRM 回读才判定 met。只折叠内部边，每次移除两面，每件至少保留 12 面或原有的更小面数。精确数奇偶性冲突会在试算时说明。实际可减量还受形态键、网格属性、接缝、蒙皮梯度、UV 和邻件接触限制。部分网格可能无法减到目标。普通多图元网格、未知修改器等不支持的结构保留或停止试做。显式选择的形态键网格可包含多个材质区，要求各图元材质互异、形态键表一致。固定材质边界并分区回读顶点与形变。

## 保持总面数，重新优化

先用 `rework list --stage rig` 找到前稿工作区，或直接使用上一步的 `task.workspace`。重新取模板。

```sh
python3 -m server.cli rework avatar-plan --id demo --expected-revision 3 \
  --avatar '{"previous":"替换为工作区编号"}'
```

沿用前稿实得数作为精确目标。保留上一轮限制，默认取回上一轮 edits。调整时提交**完整** edits，删除某条即可将该件恢复为自动。再执行 avatar-reduce。几何始终取自母版。新稿的 delta 对照前稿实得。用 `rework inspect`、`diff` 和返回的只读 viewer 逐项对照，也可按已有流程 discard。整身候选不能用 accept 接回。现阶段不改变第六、七页或发布行为。

## 做一次受控对照

固定当前母版、简化器、可动范围、保护点及实得数。只改变预算表。将两次返回的 directory 分别传入以下命令，最后一个参数必须是新目录。

```sh
node server/avatar_pairs.mjs "$FIRST" "$SECOND" "$OUT"
```

只把 images 内的编号图交给首看者。制作方保留 key.json。五个固定机位包含两个未用于自动分配的斜角，另有一对同图。逐对记录能否看出区别、偏好、依据和不确定项，封存意见再揭示顺序。该工具只做灰模静态对照，不含原材质、动作和物理。需要独立评审时沿用[验收策略](agent-review.md)。

复看受益部位与让面处，尤其是贴图插值、跨件接缝、动作露出、头发与衣物碰撞。用既有动作和表情视图复核抬臂、握拳、行走、深蹲、急停、裙摆横拖和视线混合等受影响项。局部 UV 扇区保护不保证纹理插值不变。新重面保护不能代替动态穿插检查。面数达标与观感、运行性能分开判断。

## 指定形态键网格试减

默认锁住所有形态键网格。先查 `parts.json` 的 `eligible`，仅将明确要试的件名写入 `brief.morphs`。只做局部试验时，`editable` 填同一组名字，避免从其他部位补差。目标仍按**整身导出三角面**计算。示例中原整身 100,000 面，打算只在一对眼睑上合计减少 500 面。

```json
{
  "brief": {
    "target": 99500,
    "editable": ["LidL", "LidR"],
    "morphs": ["LidL", "LidR"]
  }
}
```

照常运行 avatar-plan 和 avatar-reduce。工具按实际 VRM 预设绑定生成中性、单键、过渡、情绪与开合、方向与眨眼混合的去重样本。线性返回路径与去程共用对应采样点。以 Blender 原有三角化结果为基准，每次折叠检查局部朝向，并用同一组重心坐标复查被删顶点在各姿态的误差。形态键顶点和导出增量都要能追溯到原件。

- 只支持可映射到已知预设的相对形态键。未识别键、驱动、带动画数据的键、非 Basis 相对关系、当前非零值及超出采样规模的网格会拒绝或保留。使用 Blender 自带 NumPy，无需额外安装三角化库。
- 报告 `poses`、`peak_pose`、`peak_error`、`error_limit`。误差为本次采用的折叠过程中，已抽查顶点在世界坐标下的最大重建偏差。阈值按局部中性包围盒对角线的 0.2% 试设。分配预算是软目标，硬配额用 quota。
- 样本是局部线性形变探测，未模拟运行时覆盖规则、眼骨运动、法线着色、跨件遮挡和连续时间。使用现有表情检查复看峰值帧、唇缘、眼线闭合、对角视线和原材质。保留原稿，不能以计数或误差达标代替视觉验收。
