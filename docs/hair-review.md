<!-- SPDX-License-Identifier: Apache-2.0 -->

# 前发匿名盲选与换边复判

已有一版满意稿，想试改一处时，用这套流程判断值不值得换底稿。工具只在指定的新目录内留副本、判读记录和复拍图。不会采用、覆盖项目或上传。只有一个版本时，按[重建指引](../.agents/skills/mesh-segmentation-and-grouping/references/hair-rebuild.md)先独立审稿。

## 试改前

在本轮 `scratch` 内准备一份计划，分开写目标、要保留的优点、最担心的副作用和一个不参与调形的观察角度。两次判断都能看到这些文字，避免写出新旧版本、文件名或预期赢家。独立看图时，存好独立稿和自评前只使用自己的内部稿。满意稿的 Blender 工程也要另存。

```json
{
  "face": "Face",
  "goal": "颊边两尖错开，眼下的开口向下逐渐变宽。",
  "keep": "从眉外到颊边是一条连续亮面，正面眼神稳定。",
  "risk": "分叉前的主面可能捏出暗坑。",
  "held": [-55, -5]
}
```

`face` 填两份静态 GLB 中唯一、同名的脸部网格节点，优先使用脸壳。可从[观察方案](model-observation.md)核对真实节点名。工具逐图元比对世界坐标下的三角形集合，允许顶点和面重排。这个检查只覆盖指定节点的几何。脸和发连成一件时，选移动不了的独立面部锚点并手查整脸，缺少可靠锚点时改为人工对照。`held` 是水平角、仰角，单位度。

在仓库根目录运行，使用[复拍工具的本机依赖](model-observation.md#agent-本地复拍)。以下命令假设已把计划存为 `$scratch/plan.json`，底稿为 `$scratch/good.glb`。输出目录须全新。项目路径或文件名不写进计划。

```sh
r="$scratch/cheek-01"
node server/hair_review.mjs start "$r" "$scratch/good.glb" "$scratch/plan.json"
# 现在试改，另存同坐标、同姿态的完整头部
node server/hair_review.mjs pair "$r" "$scratch/trial.glb"
```

## 先看两次，再看细节

1. 只看 `pair/blind/` 的 `brief.json` 和编号图片。第一张看完整轮廓，第二张看预留视角，其他角度复核眼神与主面。两版共用取景、灰模和光照。后几张按脸部范围取景，长马尾不会把脸挤小。
2. 将本轮的 `ballot.json` 另存到 `$scratch/first.json` 填写。保留 `id`。分别给 A 和 B 填 `ready`（可以继续 yes、有问题 no、证据不足 unsure）、`goal` 与 `keep`（两项的可见依据）。再填 `prefer`（A、B、mixed 各取一部分、neither 都需重做、tie 相当、unsure 待查）和 `evidence`（决定性的画面与理由）。
3. 提交初判后只看 `cross/blind/`，用那里的新模板按当前左右位置再判断一次。可让未见过前次结果的审阅者只接触该目录。熟悉角色时可能认出旧稿，请记录这一限制。匿名处理只隔离展示信息，同一本地目录的操作者仍能打开原始材料。

```sh
node server/hair_review.mjs vote "$r" "$scratch/first.json"
# 查看 cross/blind/ 并另存第二张选票
node server/hair_review.mjs vote "$r" "$scratch/second.json"
# 查看 check/details/，画面已回到初判的 A、B 排列
node server/hair_review.mjs reveal "$r"
```

看 `reveal/record.json` 的 `record`。其中保留预写目标、两份摘要、机位、两张选票、排列和一致性。`comparison.afterSwap` 已经换算回初判列号。`changed` 列出可继续判断有变的列。偏好或任一列的判断改变都会使 `stable` 为 false。一致也可能两案都不理想。

## 留下取舍

用 `reveal/decision.json` 模板另存 `$scratch/choice.json`。填下一步 `next`（base、trial、mix、rebuild 或 unsure）、改善 `gain`、退步 `loss`、只移植一项会选什么 `transfer` 和理由 `reason`。若改判，说明哪项新证据改变了结论。

```sh
node server/hair_review.mjs finish "$r" "$scratch/choice.json"
```

初稿与试改稿分别保存在 `base.glb`、`pair/trial.glb`，取舍在 `finish/record.json`。要回退时，取满意稿及对应编辑工程另开试做副本，保留两案。每一轮另起目录。重新出图前先核对留存版本。整头保护、正式复拍和交给创作者的[静态对照](static-compare.md)仍须完成。

## 可选的局部与测线

若已确定要复查的区域，可在计划中加入 `details` 数组。不填时复判后自动给出预留机位的灰模与分色。下面是一项局部的写法，按当前角色重选机位与节点。

```json
{
  "camera": ["颊边", 0, 0.831, 0.117, 0.352, -85, -5],
  "selected": ["FringeFrame", "FringeWisps"],
  "lines": [["x", 780, 630], ["x", 815, 630], ["x", 870, 630]]
}
```

最多 10 项。每项可附 32 条 `[轴, 位置, 测点]`，坐标沿用 1201 像素的[观察画布](model-observation.md)，不含标题栏。只在两稿都存在的同名节点上设测线。未选件仍参与遮挡。`check/details/readings.json` 中 `owners` 为各列开口两边的节点名。没有命中时留空，节点变化时保留各自读数并省去直接相减。即使同名，连片网格也要目视确认测到了同一条缝。

`visibleSelection` 按初判 A、B 的顺序报告这个局部里能否看到至少一个选件。为 false 时，画外或完全遮挡的局部要另选机位复查。两次投票和揭晓仍会保留。

图按双面三角形几何渲染，灰模按屏幕深度增强接缝对比。细分密度、投影和遮挡都会影响亮暗。用原材质、邻角和掠射光复核可疑折痕。表情、运动、后续绑定效果另验。

## 两稿会不会漏掉同一个结构？

试改前把[结构检查](hair-structure.md)输出的 `review-fields.json` 中的 structures 放进计划，与 goal、held 同级。也可手填 1～4 项。旧计划省略此项时，画面和选票格式不变。

```json
{"structures":[{"question":"外束是否盖住内层的起点？","camera":["交界",0,0.31,0.13,0.19,-48,-9]}]}
```

只写中性的可见关系。问题文字会原样出现在两轮的 brief.questions 中，避免版本、文件名、零件编号或预期赢家。工具在常规画面后按顺序追加整头同机位灰模特写，用结构序号代替机位名。两轮都按当前列分别填写 A.structures 和 B.structures，顺序与问题一致。每项填写 state 和 evidence，例如 `{"state":"unsure","evidence":"夹子遮住交界，需从另一侧看"}`。能看见写 seen，证据支持确实缺少写 missing，出框或被挡住写 unsure。

揭晓后 comparison.structures 的 initial 和 afterSwap 都按初判 A、B 列出。sharedOmission 的两个布尔值分别表示初判和复判是否两列都写了 missing。判断改变会令 stable 为 false。两轮稳定也可能共同漏项。结合局部与切面区分造型缺失、解释有误和证据不足，在取舍理由里交代是保留、局部重建还是回到结构粗稿。工具不按票数自动选稿。

## 能看见的结构，造型也合适吗？

新生成的 `review-fields.json` 带有 `qualityReview: true`。把它和 `structures` 一起合入计划。手写计划也可开启，省略开关时兼容旧选票。试改前先写出两稿都可能有的问题，例如“遮住发尖后，眼高的主面有没有向耳侧凹进去”。在 `risk` 中每行写一项，评审时独立看每一列。

开启后，两轮逐项填写 `state`、`quality` 和 `evidence`。例如下方的发束可以追到根部，仍需调整中段。

```json
{"state":"seen","quality":"revise","evidence":"右侧内缘可追到额角，外缘在眼高向后折，斜侧看不到支撑点。"}
```

- `pass` 表示有证据支持保留，限 `seen`。需要调整写 `revise`，证据不足写 `unsure`。说明决定判断的角度和局部。整稿的 `ready` 另判。
- 揭晓后，`comparison.structures[i].quality` 的 `initial` 和 `afterSwap` 都按初判列序排列。两轮的 `sharedRevision` 分别标出两列均需修改的情况。即使 `stable` 为 true 且没有共同缺项，两稿也可能在同一处都有问题。逐项看双方的证据，确认具体缺点是否相同。
- 在取舍的 `loss` 中把已知退步、诊断新发现的问题逐行写明。疑似弯折先查遮挡是否换件，再看两条边与主脊。额角、颊前、耳前的细束分别追到第一次露出的位置。把允许保留的造型和理由记下来。

## 复查最终导出件

`finish` 只记录试做取舍。修过的整头要重新打开检查。下面两步也可用于已有的完整旧评审。每次换模型用新的复拍目录。

```sh
out="$scratch/cheek-final-01"
node server/hair_review.mjs recheck "$r" "$scratch/final.glb" "$out"
# 另存并填写 $out/report.json
node server/hair_review.mjs resolve "$out" "$scratch/final.glb" "$scratch/filled.json"
```

`recheck` 核对脸部锚点，按原顺序复拍，左列 A 为底稿，右列 B 为最终导出。每个结构问题另加水平转动 15° 的邻角，锚点与画幅不变。看不清时补拍或记为未决。原始两票的逐项证据在 `prior`，按初判列序阅读，`initial` 标出原列身份。复拍无法代替完整的保护检查、网格相交检查或动态验收。

保留摘要和问题顺序。风险、退步各按非空行列出，随后是原结构问题。逐项填写 `original` 原角度证据、`neighbor` 邻角证据和 `status`。已修写 `fixed`，决定保留或核实风险未发生写 `kept` 并说明依据，未解决或证据不足写 `open`。例如“左侧第 8 图可见外睫，主弧顺下”和“第 12 图转向正面后眼睛渐露，发根无断头”。

`resolve` 核对模型、记录和复拍图，另存 `resolution/record.json`，列出仍为 `open` 的问题。由审阅者决定是否继续修订，工具不自动通过或接回。
