# blender/ (GPL-3.0-or-later)

本目录中的所有 Blender Python 脚本与扩展模块均适用 **GNU General Public License v3.0 or later**（见 [LICENSE-GPL-3.0.txt](LICENSE-GPL-3.0.txt)）。

## 已实现工具

- `donor_build.py` — 基于 MPFB2 CC0 基础网格生成与对齐 VRM 1.0 标准 55 骨素体及极限姿势/握拳验收渲染
- `align_views.py` — 参考图无损水平镜像（`mirror`）、背面脖口平整移植（`transplant-neck`）与 8 视图纯白底对齐拼图（`align`）
- `render_preview.py` — 3D 候选模型拓扑统计 + 四视图 Eevee 渲染（`render`）、多候选对比（`compare`）、粗分割彩色部件 ID 盘点（`inspect-parts`）与纯白底无光照 3D 原位参考底稿导出（`guides`）
- `group_parts.py` — 分件微调对齐（如蝴蝶结贴背）、纹理/物理双独立分组、5 组 GLB 导出与分组校验图渲染
- `assemble.py` — 5 组贴图模型反归一化对齐、离散碎片剔除（`--exclude-submeshes`）、MToon 1.0 转换与 VRM `-Y` 接地组装
- `apply_proportion.py` — 面向交互调节台的分离预览 GLB 导出（`export-preview`）与零漂移参数写回（`apply`）
- `patch_mesh_gaps.py` — 组装后质检补洞（中空肚皮内胆、后脑闭合与发丝内衬暗化）
- `rig_and_weight.py` — 无发绑骨输入导出、仅导入 52 根 VRM 骨位、CC0 素体 A-Pose 拟合与分件权重隔离（手指末节/振袖/腿环/肩头连续平滑）与 4 格动作验收渲染
- `springs_and_vrm.py` — VRM 1.0 SpringBone（头发/裙摆 `center = hips`/猫尾/丝带/可选广袖重力垂坠）、骨局部碰撞体、预览 VRM 导出与二进制结构/四视角叠图校验
- `expressions_vrm.py` — 13 种 VRM 1.0 面部表情与元音口型制作（眼球中心平滑闭眼/弯月笑眼、拓扑 Laplace 嘴唇开合、通透纯色内口腔 MToon）、VRM 导出校验与 4×4 对比图渲染
- `export_release.py` — 渲染 512×512 方形角色头像缩略图、写入正式 VRM 1.0 元数据与使用许可、打包贴图并导出严格同版本 `avatar.vrm`、`avatar.blend` 与交付包 `bundle.zip`

## 后续规划模块

- （Phase 2 扩展工具与高级动作/表情实验室将在核心发布流水线稳定后按需补充）

## hair_modeling.py

在独立 Blender 进程内从仓库根目录引入该模块，用于[第三阶段头发任务](../docs/rework.md#agent-重建头发)的副本。以下示例在空场景构造一束卷发。各截面按根到梢排列，依次给出 Blender 坐标、全宽、厚度和绕切线的转角（度）。

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from blender.hair_modeling import strand, braid

guide = [
    ((0, 0, .22), .03, .010, 0),
    ((.01, -.01, .15), .021, .007, 12),
    ((-.02, -.02, .08), .038, .012, 32),
    ((.01, -.01, .04), .014, .005, 55),
    ((.02, 0, .05), .001, .0003, 62),
]
lock = strand("Temple", guide, form="lock", ridge=.2, levels=1)
```

- `form="lock"` 默认封闭八点截面，`form="sheet"` 为开放五点弧面，发片的厚度参数表示脊高。用 `ridge` 在 ±0.6 内偏移脊线。宽度可在转弯处回增。梢端保留小的正宽度与厚度。
- [发束塑形](../docs/hair-form.md)时可试 `strand("Crest", guide, profile="bevel", ridge=-.18, levels=0, smooth_passes=1)`。封闭大束的 `bevel` 有十个点，脊两侧各有两级过渡。细发可试 `profile="triangle"` 的三点截面。两者按全宽、全厚构造，改变截面后重新核对背面距离、体积和高光。显式设 `levels=0` 保留横向棱线，普通细分会将它磨圆。
- `smooth_passes` 默认 0，可取 0～16。每遍固定根梢，沿引导线对中心、宽、厚和滚转分别做 1∶2∶1 平滑，角度按相邻最短转角计算。再沿新主弧放样，保留两端原始截面。等宽等厚的束在滚转时仍保持截面尺寸。宽厚有变化时，多遍平滑仍可能削弱鼓度或移动交叉点。先布置间距接近的截面，从一遍试起。急弯和大幅扭转处加密截面，检查排与排之间的扭结和自交。
- [发束造型与几何预算](../docs/hair-budget.md)提供两个无需 Blender 的命令。`python3 -m blender.hair_budget` 比较切角前后和启用 `preserve_size=True` 后的宽厚、面积。加上预算清单路径可按排数、端盖和细分等级估算三角面数。
- [截面库与受光对照](../docs/hair-sections.md)另提供 `fan`、`offset`、`dart`、`slim`、`fine` 和自定义点列。试用 `strand("Arch", guide, profile="offset", transition=True, levels=0)` 可将十点偏脊切角到二十点。用 `trace(obj, "lock")` [复查走势](../docs/hair-flow.md)。库内截面与自定义环保留所有纵边，原有 `triangle` 另取三条边的中点。检查控制截面后仍要看导出件。
- `axis` 指定初始宽度方向，避免平行于首段。截面沿路径平行移动，转角相对该局部坐标系给出。避免相邻点重合或原路折返。
- `braid("Side", guide, turns=2.5)` 沿另一条自定路径生成三个独立对象，宽厚控制编发整体尺度，圈数正负改变交织方向。先在正侧面调好引导线，检查急弯处交叉与穿插。
- `levels=0` 保留初始网格，1 到 3 添加可编辑的细分修改器。可传 `collection`、`material`。函数仅建对象。另行检查发片背面、法线、材料双面设置、接缝与面数，保存编辑稿并导出完整头部。UV、贴图与随动在后续阶段处理。

### 双边界与分叉

中心线能说明大致走向时先用 `strand`。如果一边要顺着脸颊收尖，另一边还得保留长弧，就用 `strand_from_edges`。按根到梢给出每一排的两端 A、B，以及相对 AB 连线的外侧脊高和内侧脊高。外侧朝向为路径切线叉乘 B−A。下例向下生长，从左往右排点，因此外侧朝 −Y。开放发片设 `form="sheet"` 且每排内侧为 0。

```python
from blender.hair_modeling import strand_from_edges, fork_from_edges

def row(z, a, b, outer=.008, inner=.005, y=0):
    return (a, y, z), (b, y, z), outer, inner

trunk = [row(.22, -.017, .023), row(.19, -.023, .029),
         row(.15, -.026, .027), row(.12, -.026, .024)]
first = [row(.10, -.025, .002, .007), row(.07, -.023, -.001, .006),
         row(.04, -.020, -.005, .004, .003), row(0, -.012, -.011, .0004, .0002)]
second = [row(.10, .008, .024, .006), row(.082, .011, .024, .005, .003),
          row(.05, .021, .022, .0004, .0002)]

# 共干与独立叠层分开放，实际试做请在同一位置分别留稿
fork = fork_from_edges("Fork", trunk, first, second, split=.62)
fork.location.x = .10
main = strand_from_edges("Main", trunk + first, edge_crease=1)
leaf = strand_from_edges("Leaf", [row(.16, -.010, .010, .004, .002)] + second)
leaf.location.y = .020
```

- **共干**　`trunk` 的末排横跨两支。沿 A 到 B 从 `split` 指定的位置分开，范围 0.2～0.8。`first` 从 A 侧继续，`second` 从 B 侧继续。各分支从汇合后的下一排开始，至少两排，保持 A、B 顺序。两支与主干共用顶点，适合共用根部和主要运动的发束。检查分叉处的高光、翻面与自交。
- **独立叠层**　保留主面，只改变后束的位置、露出和收尖。示例为看清两层特意拉开间距。装回头部时让后束有可信的根部，检查斜侧是否悬空或穿过主束。两件可以分别选中，后续可按需要共用材质或骨链。
- **给内侧让位**　外弧合适、内侧碰到睫毛时，先试只降低对应几排的内侧脊高。`edge_crease` 默认 0，设到 1 可沿两边保留硬边，减少细分时内面变化对外面的影响。锐边会改变高光，控制点也不保证落在细分后的位置。还要检查端盖、接缝和实际净距。

把编辑稿与导出的 GLB 配对，按[走势复查](../docs/hair-flow.md#放样截面)读取控制笼。可在独立后台 Blender 进程运行 `blender/tests/test_hair_edges.py`，检查两种分叉截面、内侧让位、拓扑和 GLB 回读。
