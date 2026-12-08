# Gemini Chan Sweater v1.0.0 — 示范角色作品（Gallery Showcase）

使用 **Agent Character Creator**（阶段 1 ~ 阶段 7 全流程）从原画三视图独立制作、分件分组、MToon × PBR 分组混搭、绑骨、配置 13 套 VRM 1.0 表情（含眼白/眼皮帘与随动双眼皮褶皱精修）与 23 条 SpringBone 物理链后正式导出的示范角色模型。

<p align="center">
  <img src="thumbnail.png" alt="Gemini Chan Sweater 512x512 角色头像" width="260" />
</p>

## 模型资产与技术指标

| 项目 | 详情 |
| --- | --- |
| 模型文件 | [`avatar.vrm`](avatar.vrm) (`52,872,168` 字节 / `50.4 MiB`) |
| 协议规范 | VRM 1.0 (`VRMC_vrm`, `VRMC_springBone`, `VRMC_materials_mtoon`) |
| 人形骨骼 | **52** 根 VRM Humanoid 骨骼 |
| 绑定表情 | **13** 组 VRM 1.0 表情（`neutral` 外加 `happy`、`angry`、`sad`、`relaxed`、`surprised`、`blink`、`blinkLeft`、`blinkRight` 与 `aa`/`ih`/`ou`/`ee`/`oh` 口型；含 3/4 视角凹陷眼白平滑、`28×16` 不透明眼皮帘与 `28×4` 随动双眼皮褶皱精修） |
| 物理系统 | **23** 条 SpringBone 物理链 + **9** 个碰撞体（长发、针织毛衣袖摆、百褶裙、饰带与猫尾动态） |
| 材质数量 | **17** 个材质（**15** 个 MToon + **2** 个 glTF PBR 混搭材质；脸/发/手/腿皮肤与领结为柔和卡通 MToon，毛衣、百褶裙与乐福鞋保留 PBR 质感） |
| 校验清单 | [`release_check.json`](release_check.json) · [`release_manifest.json`](release_manifest.json) |

> 注：配套可编辑原工程 `.blend` 与完整分发包 `bundle.zip` 体积较大，不包含在 Git 代码库中，可通过 GitHub Releases 分发。

## 过程展示

### 原画参考三视图
<p align="center">
  <img src="concept_three_view.jpg" alt="Gemini Chan Sweater 参考三视图" width="720" />
</p>

### 13 组 VRM 1.0 实机表情验收矩阵
<p align="center">
  <img src="expressions_13_grid.png" alt="Gemini Chan Sweater 13 组表情实机渲染网格" width="760" />
</p>

## 角色模型授权说明（VRM 1.0 Meta）

本目录中的角色模型及预览图 **不适用** 仓库代码的 `Apache-2.0` 协议，请严格遵守嵌入在 `avatar.vrm` 内的 VRM 1.0 Meta 授权条款：

| 字段 | 设定值 |
| --- | --- |
| 模型名称 (`name`) | `Gemini Chan Sweater` (`1.0.0`) |
| 原作者 (`authors`) | `rorospica` |
| 参考鸣谢 (`references`) | `zipzippipe` |
| 化身使用范围 (`avatarPermission`) | `onlySeparatelyLicensedPerson`（仅限获单独授权者使用） |
| 商业用途 (`commercialUsage`) | `personalNonProfit`（仅限个人非营利使用） |
| 署名要求 (`creditNotation`) | `required`（必须署名） |
| 原模型再分发 (`allowRedistribution`) | `false`（禁止原模型再分发） |
| 模型修改 (`modification`) | `allowModificationRedistribution`（允许二改再发布） |
| 补充许可链接 (`otherLicenseUrl`) | [`https://creativecommons.org/licenses/by-nc-sa/4.0/`](https://creativecommons.org/licenses/by-nc-sa/4.0/)（CC BY-NC-SA 4.0） |
