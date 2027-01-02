<!-- SPDX-License-Identifier: Apache-2.0 -->
# 第五阶段 · 用动作参照指导修形

第 5 页生成 Agent 任务包后，由 Agent 取景、生图、看图、修形和复验。用户决定定稿和接回。工具不编辑权重、不选稿、不外发模型。手动绑定、仅检查骨架、只读验收和纯物理调整不启动生图。

## 先保留本轮底稿

- 初绑、旧角色明确重绑、试做候选都用本轮第一次自动传权重的 VRM。先做[骨架检查](../.agents/skills/vrm-rigging-and-springbone/references/skeleton-checks.md)，保留同版场景与预览，再动局部权重。试做先出未加局部修形的候选。保护旧成果按[影响预览](stage-impact.md)执行，历史接回稿仅用于复核。
- [局部返工](rework.md)用该工作区已认可的改前配对，不重绑。只给目标及牵连区取景。已用同一底稿、动作和相机生成过的图直接复用。续修沿用本轮额度和证据。旧工作区用「继续返工」更新计划，保留原验收档位。
- 用[姿态库](pose-references.md)留样，先看完整造型和连续动作，再做[全身快查](body-motion.md)，对照[全身关键姿态](rig-first-pass.md)补盲。分左右记录初见的问题、帧段、物理状态和要保护的动作。拍到的清晰问题和用户圈出的问题同等处理。先核对本稿，避免用历史修法代替判断。

## 准备取景

命令在仓库根目录执行。示例的 `before`、`after` 分别指向留存的修前 VRM 与本次实际交付 VRM。输出用全新子目录，普通制作在项目 `work/`，返工在副本 `scratch/`。下文示例的 `out` 即上述目录。

```sh
node server/rig_art.mjs prepare "$before" "$out/motion-in"
node server/rig_art.mjs status "$out/motion-in"
```

与 [rig_views](rig-first-pass.md#取景和回看) 共用 Playwright、Chromium 和 Studio 动作引擎。可用 `ACC_CHROME` 指定浏览器，`ACC_RIG_MODULES` 指向已备好的 Studio JS 依赖目录，按文件名读取。不指定依赖目录时先载入 Studio 的 CDN 脚本，浏览器离线后才载入内嵌资源的 VRM 与本地动作。无工具时仍在 Studio 复查动作，明确记录缺少的参照，不替用户安装软件或另走付费服务。

| 固定槽位 | 默认动作与帧 | 方位 / 俯仰 | 必须看清 |
|---|---|---|---|
| shoulder | raise 84 | 14° / −7° | 左肩峰、腋下、袖山到胸侧 |
| elbow | wave 58 | 0° / 0° | 右肘内折与外侧承托 |
| hip | squat 117 | 122° / 6° | 左髋、近侧腿根和远侧露出部分 |
| knee | crouch 225 | 90° / 1° | 左膝与上下腿相接处 |
| hand | wrist 90 | 45° / 0° | 左前臂、腕口、掌缘到全部指尖 |
| torso | lift 126 | 74° / 0° | 同一张中看胸前下缘、腰腹到髋，保留上臂遮挡 |

默认物理关闭，每槽输出原材质 `-native.png`、诊断分色 `-color.png`。分色由主导骨和分组产生，权重变化也会移动颜色边界。原材质和实际网格用于判断缺面、串色和遮挡。检查所有输入，尤其是取景有无截指、远侧肢体是否可辨。**预约前**可以调整同一动作的侧别、帧、角度、缩放或偏移，重新取景无需生图。

有配置时给 `prepare` 追加 JSON 文件路径。下例针对特殊袖口预留一张自主图。按初检发现一次规划，允许零张。使用动作库已有的动作与帧，`region` 支持 whole、headNeck、torso 及 left/right 加 Arm、Sleeve、Elbow、Hand、Hip、Leg、Foot。自主槽位按顺序叫 extra1、extra2 等。

```json
{
  "extraLimit": 2,
  "overrides": {"hand":{"zoom":1.18,"x":0,"y":0.02}},
  "extras": [
    {"reason":"右袖遮住腕口，正面看不到内折","focus":"腕口与袖口关系",
     "mode":"wrist","region":"rightHand","frame":90,"angle":-55,"zoom":1.1}
  ]
}
```

- 只有局部返工可以用 `{"only":["hand"]}` 缩小固定范围。目标在六处之外时可用空 `only` 加有理由的 `extras`。禁止为每个微调、稿件或复验重置额度。
- 自主补图上限默认 2，用户可在第 5 页改为 0、5 等非负整数。任务包和返工创建或继续接口使用 `rig_art_extra_limit`。用户在对话明确改变上限时，生图前由 Agent 用用户指定值更新任务包或继续返工，保持原验收档位和已用次数。配置写入相同的 `extraLimit`。额度仅限宿主内置生图，不是外部上传或付费许可。

## 一张图回答一个问题

先查看每张底图。每次仅为准备生成的一个槽位执行以下操作。

```sh
node server/rig_art.mjs reserve "$out/motion-in" torso
# 在宿主内置 GPT Image 使用返回的 inputs 和 prompt，一次生成一张 PNG。
node server/rig_art.mjs record "$out/motion-in" torso "$generated"
node server/rig_art.mjs status "$out/motion-in"
```

1. `reserve` 独占本目录的槽位。按返回顺序提供已看过的本地文件，明确图一是唯一编辑底图。可补充此角色实际剪裁、缺陷或保护部位。不要给历史修好稿、整板对照图和带标记的诊断图。工具只管理本地证据，实际调用由 Agent 执行。中断先查状态。reserved 查找原输出，recorded 直接复用，不重复调用。失败仍占次，无法恢复就列缺口。
2. 胸腹默认采用实验 F。第二张 `torso-rigid.png` 用同模型绑定姿态三角形，按胸骨当前世界变换乘静置世界变换的逆投回原相机。它不沿用受损的蒙皮形变。**只借用胸廓原有体型和厚度**。选区依赖主导骨及分件标注，可能夹带袖片或露出截口。不得把截面、刚性腰腹或缺件画回目标。无胸骨、空图、遮挡或选区错误时据实记缺，仍复查原材质及另一机位。
3. 只有破碎到无法辨认才在预约前改用实验 G。在 `overrides.torso.mask` 给出 1024 方图左上原点的局部多边形，例如 `[[330,480],[440,450],[495,585],[350,595]]`，按实图描绘。工具生成灰色提示图，保留未遮原图。核对前景手臂、头发和远腿，遮挡不准就取消遮罩。G 和 F 共用一个槽位。优先防止将胸廓厚度延伸到腹部。
4. 逐张写下可信的轮廓、失真与未验证项。若生成图吞掉一角绿色远腿，保留真实遮挡，只采信近侧过渡。若改了关节角度、身形、构图或服装，排除相应局部。整张不可用则标未验证。不按像素距离或颜色面积自动判优。

## 合并与复验

把每处可用目标落实到副本，先处理 P00。用[按问题选入口](agent-rigging.md#按问题选入口)定位骨位、支撑、接缝、权重或遮挡。保留有效局部，遇到反复退步换假设。整合到同一场景后重新导出，先独立看完整动作，再逐稿运行下列命令。

```sh
node server/rig_art.mjs compare "$out/motion-in" "$after" "$out/motion-out"
```

比较使用同一动作库、帧和修前相机矩阵，禁止为新稿自动追踪居中。各 `-compare.png` 从左到右为修前分色、生成参照、当前分色、修前与当前原材质。生成图可能改变构图，拼图保持其宽高比。锁相机不保证骨架或投影仍可比，骨位、尺度、遮挡变化需要另查。复看原点、变化后的轮廓、反侧、邻角、出入动作、保护姿势和物理开关。检查整体 P00、衣物、发束、挂点，裙摆还要看行走与静止左右横拖。图像再接近也不能代替动态验收。

## 交付记录

先按[验收协议](agent-review.md)填写文件、覆盖、未验项、openP00 和本稿首看图。任务含 `rigArt` 时，`self` 另填 `rigComparison`，每个送验 VRM 用对应的 role。目录相对 `work/` 或 `scratch/`，多稿共享底稿，每稿有自己的输出目录。下面是屈腕局部返工的字段示例。

```json
{
  "rigComparison": [{
    "role":"preview","source":"motion-in","comparison":"motion-out",
    "checks":{"hand":{"result":"different","check":"掌缘顺接，保留参照误删的小指；反侧及回正未见断口。"}}
  }]
}
```

覆盖全部计划槽位。逐图填 match、different 或 unverified 和实际观察。意图合理的偏差可说明理由，结构问题仍单列。缺图标 unverified。整组无法取证可用 `{"role":"preview","unavailable":"原因"}`。仅局部非人体形变任务可用 `{"role":"preview","notApplicable":"只调发束物理"}`。工具将缺图、未验证及缺少随动依据列入关键缺证。生成图和拼图不能进入独审首看，封存后再给评审两目录和同版证据。提交前用 status 复核摘要。试做不派正式验收，同样保留参照与结论。由创作者定稿和接回。
