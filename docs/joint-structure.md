<!-- SPDX-License-Identifier: Apache-2.0 -->
# 结构定位 · 这个折点由哪片网格带动？

先看[关节复查](rig-joints.md)的原动作、分件、深度和截面。比如蹲底时，髋部金边旁有个小坑。先确认轮廓落在上身还是大腿，最内收的点可能在转折旁。再查哪几根骨骼带动它，隔壁的布料是否在同一处拉开。**大权重、权重突变和深内折都不能单独证明成因。**

## 从画面找到原边

1. 在第 5 页单份预览的「全身关键姿态 → 关节复查」选择取样帧或定点复查，打开「结构定位」。选角色自身左右。对两稿分别定位，用[关节变化](joint-diff.md)建立跨稿对应。保持原造型，测量时关闭物理。
2. 切换机位、指标和主点或旁点。持续内收优先跟踪 `lossPoint`。右列橙点标出所选机位可见的实测点。另一机位仍展示自己测得的点。左列读数描述整项投影，不能代替单点位移。点击图片回放原动作。
3. 展开端点和两圈邻域。看哪个分件、哪些权重和边长随动作变化。两片衣服贴在一起、同一件的 UV 分界和真正需要同步权重的接缝可能几何同位，要分别看动作意图与相对运动。膝窝接触时也要看膝盖外侧是否仍有支撑。
4. 先描述观察，再提出待验证的解释。比如“这个点跟随大腿和骨盆，在屈髋时靠近骨轴，先验证两者的权重分配”。若只见金边明暗突变，先对照灰模、法线与贴图。不要照着标记改形，也不要把内侧挤压直接当作外侧塌陷。

「导出测量与结构」保留本动作的测量和已打开的结构，`index` 指向当前案例，`selectedPoint` 记录面板展开时所选的点。Agent 也可用[本地取景环境](rig-first-pass.md#取景和回看)直接探查指定帧，无需用户手动标注。用新的输出目录，返工只写副本的 `scratch/`。

```sh
node server/rig_views.mjs "$model" "$new_dir" --structure crouch:left:hip:181 raise:right:shoulder:96
```

沿用 `--joints` 的定点语法、图和报告。只有显式请求才生成结构。核对 `manifest.json` 的模型、动作库和文件摘要。每个动作报告的 `cases[].structure` 存下面的数据。缺选区或缺读数查 `missing`，缺测不能当作没有异常。

## 如何读结构数据

| 字段 | 含义与使用范围 |
| --- | --- |
| `schema: 1`、`source`、`reference` | 锁定 VRM SHA、动作、帧率、帧、物理、侧别、关节与机位。平举参考为 raise F0。 |
| `points[]` | 用 view、metric、index 回到原读数。part、edge、t 定义原始图元上的有向边与插值位置。focus 是默认查看点，primary 是该读数的主点。 |
| `vertices`、`parts` | ids 和 rings 中的数字只在本条结构内索引 vertices。顶点的 id 指向 parts，vertex 是该图元的顶点号。bindM 为绑定坐标，restM 为平举坐标，单位米。禁止把这些编号直接套到 Blender、另一稿或另一帧的选区索引。 |
| `weights`、`influences` | 原顶点按骨骼列出名称、VRM 人形角色和权重份额。沿边插值供解释。实际位置始终先对两个端点做蒙皮，再沿边插值。 |
| `links`、`extremes` | 在原三角边上从两个端点走两圈。weightShift 为逐骨权重差绝对值之和的一半。局部最大差和长短比极值可落在不同边。比值仅比较平举长度大于 1.2 mm 的边。 |
| `seams`、`jointSeam` | 在选区内查绑定或平举相距不超过 0.01 mm 的不同顶点，包括同图元分裂点。共用顶点缓冲区时，各图元只计入自身三角形引用的顶点，保留原编号。另保留整关节的接缝线索，可能在别处。只记录，不焊接、不跨件扩圈。空数组仅代表本选区未发现，null 表示未完成。 |
| `poses`、`trace`、`lengthMm` | 同一序号对应同一姿态。frame 为 null 时是平举参考。另含本动作首尾、指定帧与邻帧、相关关键姿态和深蹲双向取样。worldM 为米，边长和半径为毫米。inwardMm 为平举半径减当前距骨轴半径，正值表示内收。轨迹不保证每帧可见。 |

## 供 3C-2 使用的试验约定

结构定位只读。需要验证假设时另运行[权重试验](weight-trial.md)。结构数据中的 `trial` 固定为 `notRun`。只有带提示的主点、支撑可见、邻域可核对且两端有共同骨骼对时才可能有 `experiment`。检查 `limits`，遇到自然内折、两侧宽度或跨帧指标、遮挡、分层、远处旁点、截断、同位点、对侧或选区外影响、辅助骨或权重歧义，保留原证据，暂不列试验。平静帧和普通旁点仍用于回查。

- **逐条检查支撑**。同一机位、同一指标的每个旁点都要与主点比较，包括未持续内收的旁点。跨图元、当前距离超过骨段长度的 20% 或平举距离超过 30% 时，给这条读数标记 `separate`。主点的 `supportGaps` 记录相关旁点的 index、是否跨件和两种距离（mm）。其他读数独立判断。
- **复查截面**。当前帧或平举参考只要有一个截面自交，标记 `selfIntersection`，该侧关节本帧的所有机位都暂不列试验。仍可查看原始轨迹和其他截面。
- **复现**。重新核对模型、动作库、机位、原边、绑定坐标、端点权重和原始读数。先看两侧完整网格，特别是选区外的接缝和共用缓冲区。身份或归属不明就停止。Studio 单独导出的数据需重新核实本地动作库。
- **限定变量**。seeds 是端点，context 是可另查的第一圈，boundary 是保持不动的第二圈。transfers 每项是一个共同角色对。maxSymmetricFraction 取两端在这两根骨上的最小份额，仅限制对称试验幅度，不建议用满。0.02 表示两个百分点。第一圈逐点另核可用份额，不能照抄端点上限。
- **四次对照**。按 protocol.controls 在隔离内存中保留基线、反向、正向、还原。每次从同一基线开始，只测试一个骨对，正向从第二个角色转给第一个，反向相反。保持权重和、非负、原影响集合及其他通道，失败也要还原并逐项核对。
- **分别记录**。每次保留实际变动顶点和份额，按 protocol.track 同时记录固定点与重新测得的轮廓、可见性和接触。轮廓换边时分别追踪两点。复查两侧与进出动作、历史反馈、支撑和接缝。按[姿态优先级](agent-rigging.md#姿态优先级)单列 P00，再查站立、半蹲和蹲底。一处响应只能支持局部假设。不能据此自动修形、判定通过或接回。

## 可选历史回归

公开测试使用合成网格。若本机已有[关节复查](rig-joints.md)的五份历史样本，按下面的别名指定各自 VRM 及全新的输出根目录。可同时设置 `ACC_JOINT_HISTORY` 与先前独立取样核对模型及动作库。帧号只适用于这组案例。

```sh
out="$ACC_JOINT_STRUCTURE_HISTORY"
: "${out:?请指定本地输出目录}"
node server/rig_views.mjs "$bottom" "$out/bottom" --structure crouch:left:hip:181 crouch:right:hip:181 crouch:left:hip:180 crouch:left:hip:182
node server/rig_views.mjs "$half" "$out/half" --structure crouch:right:hip:236 crouch:right:hip:248 crouch:left:hip:64 crouch:left:knee:75
node server/rig_views.mjs "$step" "$out/step" --structure crouch:right:hip:236 crouch:right:hip:248
node server/rig_views.mjs "$raised" "$out/raised" --structure raise:left:shoulder:96 raise:right:shoulder:96 raise:left:shoulder:7 pickup:left:elbow:122
node server/rig_views.mjs "$revised" "$out/revised" --structure crouch:right:hip:236 crouch:right:hip:248 crouch:left:hip:181 crouch:right:hip:181 crouch:left:hip:64 crouch:left:knee:75 raise:left:shoulder:96 raise:right:shoulder:96 raise:left:shoulder:7 pickup:left:elbow:122
ACC_JOINT_STRUCTURE_HISTORY="$out" node --test server/test_joint_structure_history.mjs
```

覆盖蹲底及邻帧、半蹲折点旁、接近站立时的双机位、肩腋混合影响和膝肘内折。历史模型、画面与报告留在本机。
