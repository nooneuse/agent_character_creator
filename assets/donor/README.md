# assets/donor/ (CC0-1.0)

本目录中的所有素体模型文件、骨架预设与导出验证资产均适用 **CC0 1.0 Universal (Public Domain Dedication)**（见 [LICENSE-CC0.txt](LICENSE-CC0.txt)）。

## 素体契约（VRM 1.0 Donor Contract）

- **来源（Clean-Room Provenance）**：由洁净室脚本 [donor_build.py](../../blender/donor_build.py) 基于 Blender 5.2.3 LTS RC + **MPFB2（Build `20261010`）** CC0 核心基础网格与 `mixamo_unity` 标准骨架生成，并经作者基于 [donor-mpfb-editable.blend](donor-mpfb-editable.blend) 精调二次元少女体型比例后导出，不参考、不提取任何受限第三方素体。
- **体型定位**：**二次元少女比例（手调精修 v2）**（T-pose，接地 `Z = 0.000 m`，总高 `1.600 m`）——线条顺滑的窄肩细腰、饱满胸臀轮廓、协调修长腿身比与利落四肢。
- **骨架标准**：严格使用 **VRM 1.0 标准 52 根人形骨骼**（`hips`、`spine`、`chest`、`upperChest`、`neck`、`head`、左右肩臂手及 30 根手指骨、左右腿脚；眼/下颌辅助骨合并至 `head`），并已配置并通过 `vrm1.humanoid.human_bones.bones_are_correctly_assigned()` 校验。
- **权重范围**：提供对称、平滑过渡的躯干、肩膀、颈部、骨盆及四肢蒙皮权重，并完成 `limit=4` 与全顶点归一化审计；下游角色绑定由自动化流程对目标手型做手指局部自动权重并与手腕平滑混合。

## 已验收指标（`donor-vrm.blend`）

| 指标 | 实测结果 |
| --- | --- |
| 尺寸（W × D × H） | `1.481 m × 0.280 m × 1.600 m` |
| 肩宽 / 腰宽 / 胯宽 | `0.267 m` / `0.247 m` / `0.313 m`（`肩/胯 = 0.852`，`腰/胯 = 0.787`） |
| 腿长占比 / 小腿占比 | 腿占身高 `56.3%`（`0.563`）；小腿占整腿 `51.5%`（`0.515`） |
| 网格规模 | `13,380` 顶点 / `13,378` 面（纯皮肤网格，已移除 MPFB 辅助片） |
| 骨骼数量 | `52` 根 VRM 1.0 标准命名骨骼 |
| 未绑定顶点数 / 最大权重数 | `0` / `4`（已归一化） |
| 8 格极限动作目视验收 | T-pose 正/侧/背、双臂高举、高抬腿 90°、躯干前屈扭转、张手与自然握拳（拇指弯曲 `99.2°` 扣合）均流畅无穿插 |

## 可复现构建命令

```bash
# 从手调 MPFB2 参数文件重建 VRM 1.0 素体：
/Applications/Blender.app/Contents/MacOS/Blender --background \
  --python blender/donor_build.py -- \
  --from-editable assets/donor/donor-mpfb-editable.blend \
  --output assets/donor/donor-vrm.blend \
  --target-height 1.60
```
