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
