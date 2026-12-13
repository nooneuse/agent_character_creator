# Agent Character Creator — 后续功能规划（Roadmap）

本清单记录已完成 v1.0 初始发布后的界面与能力增强计划，按开发依赖与性价比排列，便于分阶段迭代实现。

---

## 1. 统一设置中心与本地 API Key 文件配置（基础设施优先级 #1）

- **用户痛点**：目前仅依赖环境变量（`TOKENHUB_API_KEY`、`TRIPO_API_KEY`、`TOKENHUB_KEY_FILE`、`TRIPO_KEY_FILE` 等）配置密钥，切换环境或打开 Web Studio 时不够直观。
- **规划设计**：
  - 复用 `.gitignore` 已忽略的 `local/config.json` 持久化用户的本地设置（API Key 文件路径、默认通道、Blender 可执行文件路径等），绝不进入 Git 版本库。
  - 在顶部导航栏右上角新增 **「设置」** 抽屉 / 弹窗，统一管理 `TokenHub`、`Tripo 国内站`、`Tripo 国际站`、`Gemini` 等通道：
    - 支持填写本地密钥文件路径（如 `~/Documents/.../key.txt`）或直接选择使用环境变量，前端仅回显脱敏路径与布尔状态（`已配置 (文件)` / `已配置 (环境变量)` / `未配置`），不回传明文密钥。
    - 可按需一键测试连通性 / 查询就绪状态。
  - 经过一次全局设置后，第 1～3 步各流程页只需保留「选用哪个已配置的通道」下拉框即可。

---

## 2. 第一页接入多视图生图 / 修图 API

- **用户痛点**：目前第 1 页 `1. 参考图审校` 仅支持查看、打标、水平镜像与本地上传，尚未打通直连生图。
- **规划设计**：
  - 在 `server/providers/tripo_v3.py` 扩展 Tripo v3 生图接口封装：
    - `POST /v3/generation/text-to-image`（文生原画）
    - `POST /v3/generation/image-to-image`（参考图拆头/拆无头 T-Pose 体/单视图返修）
    - `POST /v3/generation/image-to-multiview` & `edit-multiview`（单图一键生成四视图 / 四视图联合修正）
  - 在第 1 页 `1. 参考图审校` 新增 **「生图与修图 API」** 面板：可选生图通道（Tripo v3 / 预留 Gemini 等图片通道），支持选定参考槽位、输入提示词与模型版本（`banana_pro` / `seedream_v5` 等），沿用 `confirmed=false` Dry-Run 预览与 `project.jobs` 账本，确认生成后自动轮询下载到对应槽位并刷新 9 宫格。

---

## 3. Tripo 网页端（国内站 / 国际站）4 选 1 高性价比工作流

- **调研结论**：Tripo 官方 v3 HTTP API（`POST /v3/generation/multiview-to-model`）每次任务返回 **1 个** 3D 模型结果，可通过调整 `model_seed` / `texture_seed` 多次提交生成不同变体；而 Tripo 网页端（国内站 / 国际站 Studio UI）单次多视图生成会同时返回 **4 个候选草模** 且仅按 1 次基础积分计费，性价比更高。
- **规划设计**：
  - 在第 2 页 `2. 选模与 API` 中将 **「Tripo 网页端（4 选 1 省积分模式）」** 作为一等公民模式支持：
    - **一键打包参考图**：提供快捷按钮将待上传的 `head_{front,left,back,right}` / `body_{front,left,back,right}`（已校验并去除损坏边）直接按顺序打开或导出到便捷目录，减少手动找图。
    - **4 候选批量拖入库**：支持一次拖拽 / 选择最多 4 个 `.fbx` / `.glb` / 预览图批量导入 `candidates/`，自动按 `candidate_{head,body}_{01..04}` 编号并同时渲染到横向对比胶片条与 3D 视口里。
    - **Agent 协同通道**：在配套 Skill 中保留与 Tripo Studio Web 联动的浏览器自动化提示，兼顾人工拖放与 Agent 半自动跑法。

---

## 4. 分部位材质风格定制（卡通 MToon × PBR 亮光混搭）

- **用户痛点**：目前装配统一把全部材质转换为 MToon，对皮肤很合适，但金属配饰、漆皮鞋靴、宝石或紧身衣物使用高光/PBR 材质时视觉表现往往更出彩。
- **技术可行性**：VRM 1.0 基于 glTF 2.0，规范原生支持在同一个 `.vrm` 文件内为不同网格/材质分别指定 `VRMC_materials_mtoon` 或标准 glTF PBR（`metallicFactor` / `roughnessFactor` + 清漆/高光响应）。
- **规划设计**：
  - 基于第 3 步已经划分好的纹理组（`hair`、`head`、`upper_body`、`lower_body`、`accessories` 等），新增每组材质预设（`work/material_styles.json`）：
    - `皮肤 / 卡通柔光 (MToon)`（默认，适合脸部、皮肤与软萌布料）
    - `微高光服饰 (MToon + Rim / 半光)`
    - `金属 / 漆皮高光 (glTF PBR 亮光)`（保留细腻反光与粗糙度/金属度控制）
    - 全局一键预设：**「全员卡通 MToon」** / **「脸与皮肤 MToon + 衣物饰品 PBR」** / **「全员 PBR 写实」**。
  - 联动 `blender/assemble.py` 与 `blender/export_release.py`（在导出前保留指定材质组的 PBR 节点而不强制转 MToon），并在 Web Studio 第 4/5 页实时预览。

---

## 5. 自定义动作库与扩展表情导入（VRMA / Mixamo FBX）

- **用户痛点**：目前第 5 页仅有 6 套内置程序化动作与 13 组基础表情，希望能够导入第三方动画（例如 Mixamo 下载的 `.fbx` 舞蹈/战斗动作，或 `.vrma` 动作文件）以及更多自定义表情。
- **规划设计**：
  - **动作扩展**：
    - 支持全局共享动作库目录 `assets/motions/` 与项目级 `projects/<id>/motions/`（Web UI 支持直接上传预览，不绑定进最终导出包体积）。
    - 支持 **`.vrma`**（原生 VRM 1.0 动画格式）与 **Mixamo `.fbx` / `.glb`** 骨骼重定向播放（通过 Three.js `FBXLoader` 解析骨架轨道并映射到当前模型的 VRM Humanoid 骨骼节点）。
    - 在第 5 页增加「导入动作 / 动作库列表 + 进度条拖拽播放 + 循环/定格」控件。
  - **表情扩展**：
    - 支持用户在 Web UI 保存「组合表情预设」（把多组已绑定的 Shape Key / VRM 表情按权重混成新表情）并导出，或在 Blender 阶段导入/新增自定义 `Shape Key` 后绑定为 VRM 1.0 Custom Expression。

---

## 6. 阶段 6 待复核的工程问题

以下两项来自旧角色复盘。等新角色进入阶段 6 后，在独立副本核对同一脚本的选区和实际模型，再决定是否改动实现。

| 检查点 | 已观察到的风险 | 下次复核 |
| --- | --- | --- |
| [面部网格识别](../blender/expressions_vrm.py#L83-L98) | 旧备份含已有表情，按非头盖网格顶点数排序选中了眼线（4,261 个顶点），实际脸部只有 2,461 个顶点。 | 在首次制作输入上记录自动选择的网格并隔离查看，确认覆盖鼻、颊和唇。若出现误选，再评估 Agent 显式标注。 |
| [嘴部拉伸检查](../blender/expressions_vrm.py#L1091-L1105) | 旧成品的 `aa` 有明显形变，但固定世界坐标范围命中 0 个面。脚本只打印拉伸计数，超限仍会继续导出。 | 对照实际唇缘记录命中面数与拉伸面数，区分未覆盖和确实无拉伸，再评估选区定位、报告和拦截条件。 |
