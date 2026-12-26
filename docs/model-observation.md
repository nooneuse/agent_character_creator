<!-- SPDX-License-Identifier: Apache-2.0 -->

# 建模观察

想知道刘海压住了哪侧眼尾，或袖边与手之间还留了多少空隙，可以把参考图和模型放到同一个正交画面里测量。在 Studio「定稿与历史」或[静态版本对照](static-compare.md)中打开「建模观察」，也可以直接打开本机 Studio 的 `/observe.html`。只读本地文件，无需上传或打开项目。

## 在 Studio 量一次

1. 选择一份内嵌资源的 GLB 或 VRM。可加第二版，两版应同单位、同原点、同姿态。参考图支持 PNG、JPEG、WebP，可多选。载入上次导出的 JSON 可以复拍，素材的内容和顺序须相同。
2. 先取景。可输入中心坐标、范围和角度，在模型上按 Shift 拖动平移，Shift 加滚轮缩放。从静态对照跳转会带入当前镜头和已存机位。文件和显隐在此页单独选择。**先复制机位再换角度**，改变镜头会清掉模型的屏幕标记。每个机位独立选择参考图、部件和一条测线。
3. 给 A、B 起名，例如画面左肩、右肩。依次点「原图」和图中的位置，接着在模型上点同一处。标点时有局部放大镜。两版模型共用同一套坐标，只有原图等比缩放、旋转、平移。调节「叠加」核对轮廓。另找 C 点（例如胸扣）交叉检查。偏差超过 AB 间距的 5% 时提示「仅定性」，不计算模型减原图的差值。5% 是提醒阈值，姿态或透视明显不同请手动勾选「仅定性」。未标 C 会提示未校验。
4. 展开「部件」，用「点选部件」点击模型，或按名称筛选并选中开口两侧的网格。两版分开选。未选中的部件仍参与遮挡。可隐藏帽子、耳饰等定位问题，最后「全部显示」复查。分色可重复，按编号辨认。灰模开关不改变测量。
5. 切到「拖动测线」，横线量左右，竖线量上下。橙色是所选件的覆盖，青色是两侧有界的空隙。拖动白点到目标开口，或单独调整「位置」与「取样」。展开表下的各段清单，核对边界部件。对齐后点「标图两端」，在原图上点击两端，端点沿测线取值。换线或重标对齐点需重选端点。
6. 存当前 PNG 和全部机位 JSON。文件包含名称、来源摘要、机位、点位、部件清单和测量结果。共享前留意图像、文件名和部件名。要验收着色、材质与完整造型，回到静态对照。表情、运动和穿插另行复验。

## Agent 本地复拍

Node.js 22 或更新版本可以直接列出模型与初始机位。命令行读图及输出 PNG 另需本地的 `@napi-rs/canvas`，可单独安装到忽略目录。Studio 无需此依赖。

```sh
node server/observe.mjs init before.glb > model.json
npm install --prefix local/observe --no-save @napi-rs/canvas@0.1.100
export NODE_PATH="$PWD/local/observe/node_modules"
node server/observe.mjs init before.glb after.glb front.png side.png > plan.json
node server/observe.mjs run plan.json local/take01 before.glb after.glb front.png side.png
```

先用 Studio 导出的 JSON 代替 `plan.json`，或在初始方案中编辑 `views`。支持 1 至 16 个机位。模型排在前面，图片在后。输入路径只能来自命令行，工具不会根据方案中的名字打开文件。复拍校验类型、顺序与 SHA-256，忽略旧读数，输出目录必须不存在。每个机位产出按序号命名的 PNG，完整报告同时写入 `report.json` 和标准输出。用报告可再次复拍。比较新的模型版本时，先为新输入生成新方案，核对坐标、部件编号和名称后移植相应的机位和标记。

例如，下面是一份**单模型、一张正面图**的机位。请根据实际 `parts` 替换编号，确认左右界确实来自目标网格。修改单个测点高度时同步更新原图端点，未知则留空。

```json
{
  "camera": ["眼尾", 0, 1.408, 0, 0.21, 0, 0],
  "image": 0,
  "marks": [
    {"name":"左眼","image":[577,317],"model":[419.85,600]},
    {"name":"右眼","image":[679,317],"model":[780.15,600]},
    {"name":"下巴","image":null,"model":null}
  ],
  "axis":"x", "at":600, "probe":600, "ends":[275.02,886.12],
  "parts":[{"selected":["4/0","10/0"],"hidden":[]}],
  "opacity":0, "gray":false, "qualitative":false
}
```

- `camera` 沿用静态对照的名称、中心 XYZ（米）、正交范围（米）、水平角、仰角（度）。`image` 是从 0 开始的图片序号，无图填 null。每版模型的 `parts` 使用「节点序号/图元序号」。选中与隐藏可重叠，隐藏优先。`opacity` 从 0 到 1。
- `marks.image` 使用解码后原图像素，`marks.model` 使用 1201 × 1201 观察画布。左上为原点，向右、向下为正。`axis=x` 时 `at` 为行号，`probe` 为列号，`axis=y` 时反过来。两者取整数 0～1200。`ends` 是对齐画布上沿测量轴由小到大的手标端点，报告中的 `reference.imagePixels` 反算回原图。
- `results` 与机位一一对应。`fit.transform` 为 Canvas 形式的图到画布变换，`fit.residual` 为 C 点误差除以 AB 间距。`readings` 按模型顺序列出 `coverage`、`gaps` 和白点所在的 `focus`。碰到画框的覆盖标记 `clipped`。开口缺一侧或白点落在覆盖上时 `focus` 为 null，不能当成零宽。空隙指所选件之间的可见投影，里面可以有脸、衣物等其他几何。
- `startMm`、`endMm` 相对 AB 中点，缺模型标志点时相对画面中心。`widthMm` 是净宽，`ratio` 为净宽除以 AB 间距。原图毫米值通过 AB 推算。`secondMinusFirst` 和 `modelMinusReference` 分别记录两侧有符号偏移和宽度变化。正面左界正移、右界负移表示两侧向内收。先检查边界零件，再决定是否改形。
- 在每个像素中心对双面三角网格做深度测试，边界位于相邻像素之间。精度参照 `mmPerPixel`，小于一个像素的碎缝可能漏测。按 glTF 默认姿态和权重读取，最多四个骨骼影响，透明贴图按不透明几何处理。暂不支持压缩网格、实例、稀疏顶点属性。VRM 特有约束、材质和动画未执行。图上间距不能替代三维截面、碰撞检测或审美判断。

## 按头发任务复拍

做[匿名盲选与换边复判](hair-review.md)时先留好初判与复判。常规复拍图会显示文件名、分色和读数，揭晓后再与下述报告交叉核对。可疑转折可用[发束与发片走势复查](hair-flow.md)沿根到梢定位，分开看三维控制笼、导出网格边和画面里的可见边。

在仓库根目录运行任务包给出的两条命令。第一条使用 `hair` 代替 `init`，按模型联合范围生成整头灰模、正面分色、左右斜面、两侧、后脑、头顶和仰视九个画面。独立看图模式只传新稿，其他模式先原件再副本。参考图排在模型后面。也可以单独试用。

```sh
node server/observe.mjs hair original.glb candidate.glb front.png > views-1.json
# 在观察页载入相同素材与方案，调好局部、选件、测线和对齐点，另存 checked.json
node server/observe.mjs run checked.json hair-check-1 original.glb candidate.glb front.png
```

默认不猜参考图的方向或眼睛坐标。先按实际朝向调整机位，必要时复制放大局部。分色按照各模型自己的部件顺序，两版同色未必是同一件。未选件、未标点时按形状复核。换稿后重新生成方案并核对部件编号，保留旧方案与图。

例如要看[鬓发之间的留白](../.agents/skills/mesh-segmentation-and-grouping/references/front-hair-cases.md)，复制同一机位，在眼下、中段和颊下分别放置测线。逐条移动测点到同一条缝，记录两边是哪一束、谁先让开、缝怎样变宽。测点落到发束上时先看遮挡和各段清单。正面吻合也要回到未参与调形的斜侧，看发束的亮面和眼神。独立建发先检查新稿，另存自评后再打开原件对照。

返工任务按轮次读取工作区内的 `scratch/hair-check-N/report.json`，首次 N 为 1。每轮最终出图前移开已有的同名输出，保留初稿。刷新检查时会核对报告中的模型与所用项目参考图摘要。有效报告的机位可在静态对照打开，显隐、分色和测线仅在观察页及复拍图中显示。报告留在本地，不参与采用判定。

## 面部布线复拍

在第三阶段任务包里复制命令。选件名与本次两份完整静态头部对应。示意如下。

```sh
node server/observe.mjs face '["head__Lid_L","head__Lid_R"]' original.glb candidate.glb > face-views-1.json
node server/observe.mjs run face-views-1.json face-check-1 original.glb candidate.glb
```

从两个版本选件的联合范围生成正面、接触边分色、左右斜前、左右侧与两侧斜仰灰模。保留周围零件参与遮挡。按实际朝向、眼角和唇缝调整机位与测线，连片头模需另设局部特写。Studio 按轮次读取 `scratch/face-check-N/report.json`。报告与本次模型摘要匹配时把机位加入静态对照。视角和读数用于定位，表情动作留到第六阶段复验。
