<!-- SPDX-License-Identifier: Apache-2.0 -->

# 发束与发片走势复查

当某一段看起来像硬折、刀口或暗坑，先找到它在哪一束、哪个机位出现。提示供人和 Agent 挑选复查位置。即使提示很多，也可能有充分的造型依据。工具仅读取输入，输出图和 JSON，不移动顶点，不打美观分。做[匿名盲选](hair-review.md)时，保留初判和换边复判后再看读数。

![五束样件，依次为均匀弧线、硬折、发片单侧凹陷、发夹下的转折和平缓 S 弯。](examples/hair-flow.png)

第二、四束有相同的折角。第二束先试放松中段，第四束先看夹子、根区和受力方向。第三束只有一条边凹进去，先动这一边，复核脊线和片内亮面。

## 从哪里取线

| 证据 | 适用情形 | 能回答的问题 |
| --- | --- | --- |
| Blender 放样截面 | 保留了低密度控制笼 | 是中心、某一边、截面变化还是片内起伏？ |
| GLB 网格边 | 导出后还能沿目标边连续选点 | 细分和导出后，实际几何还有没有折角？ |
| 指定机位的可见边 | 连片旧模型、遮挡、多束叠放 | 哪一段在画面里发生转折、换边或露出？ |

三种证据可单用或合用。先看[完整造型](model-observation.md)，再挑疑点。视线从一束切到另一束时，先排查层次和遮挡。

## 运行

在仓库根目录运行 Node.js 22 或更新版本。把本轮完整评审副本放在 `$scratch/head.glb`。每换一版重新生成方案，移植机位时重新核对节点与顶点号。输出目录必须全新。

```sh
(set -C; node server/hair_flow.mjs init "$scratch/head.glb" > "$scratch/flow.json")
# 编辑 flow.json，加入手选边或可见边。也可只用放样截面
node server/hair_flow.mjs run "$scratch/flow.json" "$scratch/check-flow" "$scratch/head.glb" --png
# 同一版另有放样截面时
node server/hair_flow.mjs run "$scratch/flow.json" "$scratch/check-cage" "$scratch/head.glb" "$scratch/cages.json" --png
```

`--png` 使用[本机复拍依赖](model-observation.md#agent-本地复拍)。去掉该参数只生成 JSON。命令行只读取显式给定的输入文件。方案和可选截面记录都要与 GLB 摘要匹配。

### 放样截面

在独立的 Blender 进程中按[建模示例](../blender/README.md#hair_modelingpy)创建 `lock`。从同一场景按米、+Y 向上导出 GLB，紧接着导出控制笼。示例中的 `scratch` 为工作区内的 Path。保留完整场景和未应用修改器的编辑稿。

```python
import bpy
from blender.hair_traces import write_traces
glb = scratch / "head.glb"
if glb.exists():
    raise FileExistsError(glb)
bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB", export_apply=True, export_yup=True)
write_traces(scratch / "cages.json", glb, [(lock, "lock")])
```

传入 `(对象, "lock" 或 "sheet")`，每个对象只选一次。每束保留放样的原始顶点顺序和边连接，至少三排。发片每排依次记录起边、两边之间的三个点和终边。普通封闭束再记背脊，三角截面用三个顶点与三条边的中点组成六点。位置经对象世界矩阵转换为 glTF 坐标。控制笼可能悬在细分曲面以外。摘要绑定导出文件，仍需自行确认场景、变换、修改器和节点名对应。

`profile="bevel"` 的封闭束每排沿周长记录全部十点。从 0 起算，起边、脊、终边和背脊分别位于 0、3、6、8。正面覆盖 `strip1`～`strip6`，背面覆盖 `strip7`～`strip10`，最后一条连接点 9 与点 0。旧六点记录仍可读取。若要复查旧稿缺失的过渡点，需从原控制笼重新导出。

[双边界与分叉](../blender/README.md#双边界与分叉)示例中的对象可传 `[(fork, "fork"), (main, "lock"), (leaf, "lock")]`。共干发束或发片的 `region` 分别为 `trunk`、`first`、`second`，主干至少三排，分支从交界处起各读三排以上。单次共支持 1～128 条路径，一件共干算三条。各段弧长独立计算，不会自动诊断跨分叉处的折痕。手调后从当前顶点重读，改过拓扑则按导出网格选边。

### 手选网格边

把下例放入方案的 `edges` 数组。`part` 从方案的 `parts` 中选。顶点号是导出后该图元的 POSITION 索引，从 0 开始。至少三点，沿根到梢顺次相邻。跨 UV 缝、图元或网格时分开处理。

```json
{"part":"5/0", "vertices":[10,22,37,56]}
```

### 手选可见边

将下例放进某个 `views[i].profiles`，同一机位最多八组。先参考[正交机位与像素约定](model-observation.md)，相邻机位按实际投影重选区域。

```json
{
  "axis":"x", "rows":[300,879], "window":[405,555],
  "selected":["5/0"], "edge":"min", "minRun":3, "probe":480
}
```

- `axis=x` 时逐行从左往右看，`rows` 是扫描的行号范围，`window` 用列号圈定感兴趣区域。`axis=y` 时行列互换。范围为 0～1200，含两端。
- 在与窗口相交且宽度至少为 `minRun` 像素的可见区段里，`min` 沿最左边，`max` 沿最右边。保留整段两端，避免把窗口边界当成发梢。竖线对应上端和下端。可选脸部作为目标，追踪鬓边露出的皮肤。
- `samples` 每行的 `seen` 是符合条件的区段在窗口内占多少像素。0 表示没有检测到符合条件的可见像素。此时 `pixels` 为 null。可选 `probe` 单独测所选件之间有界的缝，未命中时 `focus` 为 null，不能记作零宽或自动移去另一条缝。
- `breaks` 保留出露、消失、换件、遮挡变化和相邻行跳动超过 8 像素的位置。发生这些变化就断开分析。用完整画面和只留选件的深度比较推测 `blockedBy`。斜掠表面、同件多个连通域或远侧发束都可能干扰判断。再转一个角度，必要时手动拆看。

## 怎样读提示

在 `report.json` 里从 `traces[].hints` 按 `id` 查 `views[].locations`。沿根到梢，`u` 是该线的相对弧长，`span` 是核对半径占总长的比例。边和脊各按自身弧长采样。宽、厚、扭转与表面检查使用两边中点的路径。`left/right` 指截面起边和终边，与角色左右无关。

- **橙圈**表示三维疑点投影落在目标件上，内部中心线仍可能被本束表面挡住。**紫圈**表示前面有其他件，按 `frontPart` 在 `parts` 中查名。画外、背景和深度难以判断的点保留状态。
- **绿色线**是手选可见边，疑似遮挡段变紫。`contours[].turns` 的青圈标投影中集中的转折。`sweeps` 的白圈只标一段内向两端均回收至少 6 像素的极值，流畅回钩也会标出。
- 在约 2.5%、6%、12% 三种跨度比较局部转角和更宽范围的转角。平顺圆弧的角度随跨度增长，硬折更集中。另看宽厚变化、扣除主弧后的截面转动，以及发片四条带状区域沿长向和横向的法线变化。单侧、单条带异常优先复核局部，多个信号常指向同一个原因。
- 阈值是排查用的经验值。控制点很少、接近尖端、像素过少、发夹压弯或夸张卷梢时尤其容易误报或漏报。没有圈也要看整体。记录值得保留的转折与证据，依据不足时另存试改稿，以同机位复拍并检查相邻角度。
