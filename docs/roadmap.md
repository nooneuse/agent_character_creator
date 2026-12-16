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

## 6. 阶段 6 面部与口型检查

[只读检查](../.agents/skills/vrm-facial-expressions/references/expression-generator.md#inspect-a-copy) 可在制作前后使用。

- **面部定位**。根据正面包围盒选取面部，避免高密度眼线干扰。缺少独立虹膜时，在脸部连通片中报告候选位置，保留人工复核。
- **嘴部覆盖**。结合脸部比例与实际 `aa` 纵向位移统计采样面和疑似拉伸面。无样本或最大位移落在区域外时，内置生成器停止写回。仍需对照真实唇缘验收。通用模板的口型生成仍采用固定坐标，暂不自动适配任意脸型。

---

## 7. Astra 制作复盘与改进顺序

详见 [Astra 制作复盘](astra-retrospective.md)，包括阶段 1 至 6 的观察、样本限制和验证方法。各项可独立交付。

1. **P1**　修复 SpringBone 碰撞引用，按生成意图核对导出的 VRM。
2. **P1**　解决分件恢复时的面匹配歧义，报告阶段 3 标注的实际覆盖情况。
3. **P2**　处理第 6 节的面部识别和嘴部采样覆盖问题。
4. **P2**　为选模和拆件提供[几何检查、输入版本核对和上传副本验证](candidate-preflight.md)。
5. **P2**　补充贴图后与比例调整后的[面部、发型和头颈观察视图](assembly-inspection.md)。
6. **P2**　分三次改进阶段 5 的裙摆与附属部件验收。三项均使用已有角色副本复测，按设计判断是否需要修复。
   - **[PR18 · 裙摆权重报告与热力图](skirt-weights.md)**。读取实际导出的 VRM，按分件、区域和骨骼统计蒙皮影响。定位腿骨高权重顶点，隔离查看裙片，导出检查图、报告与 Agent 任务包。用 Astra 历史版本核对后裙跟腿现象，不改默认赋权。
   - **[PR19 · 动态验收与碰撞接触](skirt-dynamics.md)**。在同一初始状态和时间步长下回放行走、收脚、静止左右横拖和急停，保留裙摆默认 `center = hips`。提供物理开关对照、关键帧、裙链检测点与碰撞体叠加及接触记录。结合实际网格复查穿模、翻折与回落。
   - **[PR20 · 关联部件与附着点](attachment-tracking.md)**。由用户或 Agent 指定饰品、参考部件、附着位置及预期关系。对照权重、局部动作与附着点相对位移，区分贴合、独立悬摆和跟腿等设计意图。
7. **P3**　记录阶段定稿、输入依赖和局部修改，支持覆盖前提醒与恢复。
8. **P3**　精简前五阶段的默认 Skill，将角色相关技法整理到按需参考中。

工具稳定后，再用旧角色副本对照新旧结果。先报告差异并展示同机位预览，再决定是否更新每个角色的定稿。
