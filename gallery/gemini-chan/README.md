# Gemini Chan v1.0.0 — 示范角色作品（Gallery Showcase）

使用 **Agent Character Creator**（阶段 1 ~ 阶段 7 全流程）从原画三视图独立制作、装配、绑骨、配置 13 套 VRM 1.0 表情与 20 条 SpringBone 物理链后正式导出的示范角色模型。

<p align="center">
  <img src="thumbnail.png" alt="Gemini Chan 512x512 角色头像" width="260" />
</p>

## 模型资产与技术指标

| 项目 | 详情 |
| --- | --- |
| 模型文件 | [`avatar.vrm`](avatar.vrm) (`28,793,444` 字节 / `27.5 MiB`) |
| 协议规范 | VRM 1.0 (`VRMC_vrm`, `VRMC_springBone`, `VRMC_materials_mtoon`) |
| 人形骨骼 | **52** 根 VRM Humanoid 骨骼 |
| 绑定表情 | **13** 组 VRM 1.0 表情（`neutral` 外加 `happy`、`angry`、`sad`、`relaxed`、`surprised`、`blink`、`blinkLeft`、`blinkRight` 与 `aa`/`ih`/`ou`/`ee`/`oh` 口型） |
| 物理系统 | **20** 条 SpringBone 物理链 + **9** 个碰撞体（头发、裙摆、后背飘带与猫尾动态） |
| 材质数量 | **328** 个 MToon 材质（含独立口腔阴影与透明外描边修复） |
| 校验清单 | [`release_check.json`](release_check.json) · [`release_manifest.json`](release_manifest.json) |

> 注：配套可编辑原工程 `.blend` 与完整分发包 `bundle.zip` 体积较大，不包含在 Git 代码库中，可通过 GitHub Releases 分发。

## 过程展示

### 原画参考三视图
<p align="center">
  <img src="concept_three_view.jpg" alt="Gemini Chan 参考三视图" width="720" />
</p>

### 13 组 VRM 1.0 实机表情验收矩阵
<p align="center">
  <img src="expressions_13_grid.png" alt="Gemini Chan 13 组表情实机渲染网格" width="760" />
</p>

## 角色模型授权说明（VRM 1.0 Meta）

本目录中的角色模型及预览图 **不适用** 仓库代码的 `Apache-2.0` 协议，请严格遵守嵌入在 `avatar.vrm` 内的 VRM 1.0 Meta 授权条款：

| 字段 | 设定值 |
| --- | --- |
| 模型名称 (`name`) | `Gemini Chan` (`1.0.0`) |
| 原作者 (`authors`) | `rorospica` |
| 参考鸣谢 (`references`) | `zipzippipe` |
| 化身使用范围 (`avatarPermission`) | `onlySeparatelyLicensedPerson`（仅限获单独授权者使用） |
| 商业用途 (`commercialUsage`) | `personalNonProfit`（仅限个人非营利使用） |
| 署名要求 (`creditNotation`) | `required`（必须署名） |
| 原模型再分发 (`allowRedistribution`) | `false`（禁止再分发） |
| 模型修改 (`modification`) | `prohibited`（禁止二改再发布） |
