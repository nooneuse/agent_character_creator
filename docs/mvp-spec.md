# Agent Character Creator — 精简 MVP 规格书（Codex + Antigravity 双适配）

- 仓库：`https://github.com/nooneuse/agent_character_creator`
- 目标：打造一个独立、开源、跨 Agent 的 3D 角色制作套件，覆盖从原画到可编辑 `.blend` 与可用 **VRM 1.0** 的完整流程。每一步均可按预算、账号权益和画面要求自由混搭外部 API、网页工具、Agent 内置能力或本地 Blender 处理，并支持随时在不同聊天窗口或不同 Agent 之间无缝接力。

[对话制作](conversation.md)与 Studio 共用一个项目。宿主主持对话并委派，Local Core 汇总进度、生成内部说明、按版本记录成果和反馈。无需选择模式。Studio 仍可独立使用。

> **核心原则**：能用文件夹解决的不用数据库；能用一层 `stdio` MCP 通吃的绝不维护四套协议；先跑通「混合 API + CC0 素体权重/物理 + 静止横拖验收」的真实闭环，再按需扩展高级能力。

---

## 1. MVP 范围：做什么 & 明确不做什么

### 1.1 MVP 必须做到

1. **按步骤自由混搭执行**
   - 原画与参考图、头身候选、修模、分件、UV/贴图、绑骨各阶段均支持按需切换路线（如：Agent 生图 → TokenHub / Tripo 官方 API 出候选 → Studio 网页局部修模并导回 FBX → 贴图 → TokenHub 绑骨 → 本地 Blender 传权重/物理/导出）。
   - 候选数量可调。API 默认先生成 1–2 个试水。Tripo 网页端按当前订阅和页面总积分，优先推荐与单个候选同价的最大批次，生成前复核报价。
2. **告别复制粘贴提示词**
   - Web UI、Codex、Antigravity 共用同一个本地核心服务与项目状态，不再靠在网页复制大段提示词给 Agent 当传话筒。
3. **防重复扣费 & 防误覆盖**
   - 设置中心的「允许 Agent 主动查价」默认关闭，保存在 `defaults.agent_price_lookup`。新生成的任务包与本地预检传达偏好。开启后 Agent 在缺少可靠报价时查一次官方定价。Studio 不主动发起询价请求。已有报价复用、网页提交前核价、授权和预算限制保持生效。
   - 第 1 至 5 阶段按[对话授权](stage-approval.md)使用单次、阶段或角色额度。角色许可跨阶段保留，按通道共享任务次数，未给次数只执行已明确的有限任务。Local Core 负责核对与计次，网页先占次后登记。
   - 外部付费任务在提交后立即将 `provider_task_id` 与输入版本持久化到任务账本；服务重启或网络中断后优先通过 `provider_job_sync` 查回结果，不重复发起扣费。
   - 项目状态采用递增整数 `revision` 做轻量乐观锁，防止旧聊天窗口或过时上下文覆盖最新人工确认结果。
4. **支持中途局部修补与后期物理返工**
   - 支持在任意阶段导入人工或网页局部修复后的 FBX（如修复分叉尾巴、清除杂发后以修订版重新参与对比或分件）。
   - 支持导出后从当前 `work/character.blend` 直接微调裙摆/头发物理并重新导出，**完整保留已有 Shape Keys / 表情、材质与 UV**。
5. **覆盖真实穿模问题的验收与同版本导出**
   - 预览界面提供：**默认行走、自定义 VRMA 动作、静止左右横拖（用于复现裙摆惯性与翻折问题）、物理开关、物理重置**。
   - 导出界面支持一键下载来自同一确认版本的 `avatar.vrm`、可编辑 `avatar.blend` 以及打包 `bundle.zip`。

### 1.2 MVP 明确不做（延后至 Phase 2）

- 不做复杂的产物级 DAG 依赖图与自动级联回滚引擎（MVP 采用轻量人工确认 + `revision` 校验与提示）。
- 不做 WebMCP，不做带复杂鉴权的远程 Streamable HTTP MCP。
- 不做各平台动态积分/实时价格计算引擎（提交外部任务前仅展示服务名、关键参数、任务数并请求确认，实际扣费由供应商账单与 `task_id` 账本记录）。
- 不做自动化 26 表情拟合实验室（MVP 阶段优先确保从现有带表情 `.blend` 做局部物理修改时不丢失已有表情；独立表情制作管线放 Phase 2）。

---

## 2. 单仓多许可分层（Monorepo License Boundaries）

本项目采用**单仓多许可（Monorepo）**结构，不拆分多个代码仓库，通过目录边界与独立许可文件明确区分各部分协议，且**严格遵循 Clean-Room（洁净室）原则**：**零复用、零抄袭、零派生自 Charakuru 的代码、Skill 文案或内置素体资产**。

| 目录 / 模块 | 适用协议 | 许可文件 | 边界说明 |
| --- | --- | --- | --- |
| 本地核心服务、Web UI、CLI、`stdio` MCP、`AGENTS.md`、`skills/` 等主套件 | **Apache-2.0** | 根目录 `LICENSE` | 宽松商用、允许集成与二次开发、附带明确专利授权。 |
| `blender/`（依赖 `bpy` 的独立 Blender 脚本与扩展） | **GPL-3.0-or-later** | `blender/LICENSE-GPL-3.0.txt` | 与 Blender `bpy` GPL 生态兼容；通过独立子进程或独立命令行调用，与 Apache-2.0 主服务物理隔离。 |
| `assets/donor/`（基于 MPFB2 / MakeHuman CC0 资产独立制作的开源权重素体） | **CC0-1.0** | `assets/donor/LICENSE-CC0.txt` | 公有领域无版权负担；用户产出的角色模型、贴图、`.blend` 与 `.vrm` 归用户完全所有（外部素材与第三方服务条款另依其自身约定）。 |

> 建议在仓库根目录补充一份 `LICENSING.md`（或 `NOTICE`），用表格说明上述三层目录与协议边界，方便贡献者与使用者一目了然。

---

## 3. 极简系统架构

```text
┌────────────────────┐   ┌─────────────────────┐   ┌──────────────────────┐
│  本地 Web UI       │   │  Codex / 终端 Agent │   │  Antigravity         │
│  看图/选候选/调比例  │   │  (stdio MCP / CLI)  │   │  (stdio MCP + 内置生图│
│  横拖验收/一键导出   │   │                     │   │   + 浏览器子代理)     │
└─────────┬──────────┘   └──────────┬──────────┘   └──────────┬───────────┘
          │ HTTP (127.0.0.1)        │ 调用本地 Core            │ 调用本地 Core
          └─────────────────────────┼─────────────────────────┘
                                    ▼
                 ┌─────────────────────────────────────┐
                 │        本地核心服务 (Local Core)      │
                 │  • 管理 projects/<id>/project.json   │
                 │  • 统一发起外部 API (Tripo 官方 /    │
                 │    TokenHub / COS / 生图 API)        │
                 │  • 维护 provider_task_id 任务账本    │
                 │  • 调度独立 Blender Worker 子进程    │
                 └──────────────────┬──────────────────┘
                                    ▼
                 ┌─────────────────────────────────────┐
                 │     Blender Worker (Headless / MCP) │
                 │  • 组装 & MToon   • CC0 素体拟合传权重│
                 │  • SpringBone     • VRM 1.0 导出检验 │
                 └─────────────────────────────────────┘
```

### 关键架构决策（保障双平台顺滑与安全）

- **外网调用与密钥收口**：所有外部 HTTP 请求（Tripo 官方 API、腾讯云 TokenHub API、对象存储预签名上传、生图 API）以及 API Key 读取，**全部收口在 Local Core 内部执行**，禁止让 Agent 在终端裸跑 `curl`。
  - 对 **Antigravity**：直接避开终端沙盒无外网导致的频繁权限拦截，调用 MCP 工具即可完成外部请求；
  - 对 **Codex & Antigravity 双方**：密钥不会暴露在对话历史、终端日志或命令审批记录中。

---

## 4. 目录结构与防冲突状态（文件夹即项目）

每个角色拥有完全自包含的独立目录，所有中间资产均使用通用标准文件格式（PNG / GLB / FBX / JSON / BLEND / VRM），可随时用 Blender 直接打开手修：

```text
projects/
  <character-id>/
    project.json        # 唯一状态索引：当前阶段、各槽位选用文件、revision、外部任务账本
    images/             # 原画、头部四视图（含头发）、T-pose 身体四视图、全身比例三视图
    candidates/         # 头/身候选模型，以及局部修复后导入的修订版（如 body-4-fixed.fbx）
    parts/              # 粗分割网格与分组定义（groups.json：纹理分组 + 物理分组）
    textures/           # 部位参考图、UV 模型、4K 贴图
    work/               # 组装后可编辑工作副本（character.blend）、摆动配置（springs.json）
    work/rig_diagnostics.json  # 传权重前的骨架检查，附全身四视图和双手正侧视图
    work/rig_corrections.json  # 可选的局部骨架校正，绑定原始 FBX 和本地几何
    exports/            # 同版本交付物：avatar.vrm、avatar.blend、bundle.zip
    .history/           # 阶段定稿与恢复前自动保存，按内容去重
    .workflow/          # 主持摘要、委托、交付与反馈，独立序号
    .rework/            # 局部返工任务清单、可编辑副本及临时资料
```

### 极简防冲突机制

- `project.json` 顶部维护递增整数 `revision`（例如 `12`）。
- 任何写操作（网页选定候选、比例确认、Agent 登记资产或更新分组）均必须携带调用前读取到的 `expected_revision`。
- 若 `expected_revision !== current_revision`，Local Core 直接拒绝写入并返回最新状态摘要，提示刷新后再继续，彻底避免多窗口/跨聊天覆盖。

---

## 5. 六步核心制作流程 & 双 API 供应商适配

### 5.1 六步核心制作流程

| 阶段 | 执行内容与支持路线 | 人工确认点 |
| --- | --- | --- |
| **1. 参考图** | 登记原画；通过 Agent 内置生图、生图 API 或手动导入，生成含头发无颈头部 4 视图、T-pose 带颈身体 4 视图、全身比例 3 视图（左右以角色自身为准）。任意单图支持独立重做或替换。 | 核对发型、轮廓、服装、配饰在各视角中的一致性。 |
| **2. 头身候选** | 头部与身体各自基于确认后的 4 视图生成；支持 **Tripo 官方 API / TokenHub API / Studio 网页 / 手动导入 FBX**。保留 P2、四边面、25,000 面预设，候选数量可调；支持导入局部修复版作为候选修订版参与对比。 | 在 Web UI 3D 视图中分别确认头部与身体最终候选。 |
| **3. 分件与双分组** | 对采用网格做粗分割（Agent 本地、网页、API 或导入）；分别记录两套独立分组：① **纹理分组**（`hair` / `head` / `upper_body` / `lower_body` / `accessories`，缺省可跳过；裙摆与腿鞋共用 `lower_body`）；② **物理摆动分组**（裙摆、头发、尾巴、大蝴蝶结等独立可动网格，或显式标记固定）。 | 仅当网格边界或部件归属有歧义时，由人查看标注后确认拆分方案。 |
| **4. 贴图、组装与比例** | 按纹理分组执行 UV 展开（Tripo / Blender）与 4K 贴图生成（API / 导入）；将贴图与 UV 恢复回原分件网格，在 Blender 中组装并统一应用 **MToon** 材质，保留透明通道与原有材质结构。 | 对照比例三视图在 Web UI 中调整头身比例、头颈接缝与目标总高度。 |
| **5. 绑骨、权重与物理** | 通过 Tripo 官方 API、TokenHub（`spec: vrm`）或手动导入获取 **VRM 1.0 标准 55 根骨骼的位置**（**仅取骨架位置，不覆盖本地已分件和贴图的网格**）。Blender 拟合 CC0 素体传递躯干与四肢权重，手指走局部自动权重并平滑过渡手腕；按物理分组配置 SpringBone 骨链与碰撞体（裙摆骨链默认将 `center` 锚定到 `hips`，防止急转整片翻折到髋后）。 | 仅在出现异常穿模或蒙皮拉扯时由人介入或局部修模。 |
| **6. 验收与导出** | 从当前 `work/character.blend` 导出预览 VRM；Web UI 验收页提供 **默认走路、自定义 VRMA、静止左右横拖、物理开关、物理重置**。若后期只调整裙摆物理或刘海网格，可直接基于当前 `character.blend` 修改后重新导出，**完整保留已有 Shape Keys / 表情**。 | 验证动作与裙摆惯性后，填写作者、模型名与使用许可，一键下载同版本 `avatar.vrm`、`avatar.blend` 与 `bundle.zip`。 |

### 5.2 Provider Adapter 策略（Tripo 官方 API + 腾讯云 TokenHub 双支持）

Local Core 为「生成、重拓扑/UV、分件、贴图、绑骨」定义统一的 Provider Adapter 接口，**同时支持 Tripo 官方 API（中国/国际）与腾讯云 TokenHub API**（参考文档：`https://cloud.tencent.com/document/product/1823/137074`），允许在项目默认配置或单次任务中按步骤覆盖切换：

- **TokenHub 初期主链路覆盖**：
  - 模型生成：`tripo-3d` / `tripo-3d-p2`（支持文生、图生、多视图，支持面数与四边面配置）；
  - 重拓扑与智能 UV：`tripo-3d-retopology`；
  - 格式转换与贴图烘焙：`tripo-3d-format`；
  - 绑骨前检测与自动绑骨：`tripo-3d-rigging-check`、`tripo-3d-rigging`（`rig_type: "biped"`, `spec: "vrm"`, `out_format: "fbx"`），配合短期对象存储（如 COS）预签名链接传入输入模型。
- **缺口自动兜底（里程碑 1 实测确认）**：
  - 里程碑 1 需重点核对 TokenHub 当前是否开放「粗分割（Segmentation）」与「按参考图重贴 4K 纹理」接口；若某一能力在 TokenHub 暂未开放，同一任务通过统一 Adapter 无缝切换到 **Tripo 官方 API** 或 **Studio 网页手动导入**完成，项目状态格式保持完全一致。

### 5.3 传权重前的骨架检查

第 5 页按「准备骨架 → 检查关节 → 动作验收」引导。已有预览时优先验收动作。只试做时可在「制作方式」勾选生成候选，更新进度后打开只读验收，确认采用才替换当前绑定。第 6 页按「制作表情 → 试演检查 → 局部精修」引导，已有表情先看实际效果。绑定数量仅表示进度。第 6 页的 Agent 制作和表情返工共用[项目验收规则](agent-review.md)，标准和精细档安排独立验收，在交付候选前查证技术问题、复验并集中提出造型建议。两个阶段都可从验收进入对应的返工副本，对照满意后再接回。

拿到 FBX 和比例元数据后，可在「检查关节」点击「生成骨架对照图」或「准备关节校正任务包」。CLI 使用 `python3 -m server.cli inspect-rig --id <id> --expected-revision <revision>`，对应 `POST /api/projects/<id>/rig/inspect`。仅检查时更新诊断文件，保持项目版本和预览不变。需要本机 Blender Workbench 渲染支持。

- 从原始骨架和本地分件生成全身四视图、双手正侧视图和 JSON。按角色高度估算关节间隙和指尖聚集程度，比较相邻骨长与左右骨长。有手部标注时，额外测量腕骨及指尖骨起点到同侧手部最近顶点的距离。标记用于引导目视复核，仍需独立验收权重与动作。
- Agent 结合参考图和本地网格测量确认错位的关节。将完整的局部修改写到独立文件，追加 `--corrections <file>` 校验并保存，或用 `--disable` / `--enable` 切换。HTTP 分别传入 `corrections` 对象或 `enabled` 布尔值。这些写入均推进版本。具体格式见 [阶段 5 技能](../.agents/skills/vrm-rigging-and-springbone/SKILL.md)。
- 已启用的校正在下次本地装配时生效。更换 FBX、几何或归一化包围盒后，旧校正会阻止重绑，仍可查看原始骨架。停用或根据新输入重新测量后再装配。阶段 3 标注的远处碎片在检查时列入报告，在传权重时仍会被拦截。

### 5.4 Studio 的阶段指引

每页顶部按工程进度推荐下一步。可点击步骤回看已有成果或切换制作方式。切换步骤本身不会提交付费任务、接回试装或发布文件。

- 参考图按「制作视图 → 逐张审图 → 准备建模」组织。可按当前筛选一键通过并保存待审图，跳过缺图、需修图和仍有未解决瑕疵的图片。保留备注和已有标记。手头已有模型时，可直接去候选页导入。
- 候选按「获取候选 → 对照定稿 → 准备拆件」组织。头部和身体分别记录进度，优先查看已有且尚未定稿的候选。
  - 「交给 Agent」可选 Tripo 国内或国际网页、对应的官方 API 或腾讯云 TokenHub。生成任务包只整理当前部位、版本和参数。网页沿用同价多候选规则，API 每次生成一个候选。执行时检查角色与阶段许可，授权内调整参数只重新预检。
  - 「Studio 直接生成」只列出 API。先预检，核对后单独确认付费。切换部位或配置需重新预检。Tripo 官方 API 读取本地参考图，TokenHub 需要对应的公开或预签名图片链接。交给 Agent 时在执行阶段核对链接，任务包不包含这些链接。
  - 两种方式共用独立的本地导入区。「设为项目默认」保存当前角色的生成方式和通道。旧项目沿用原来的网页或 API 方式，旧的手动网页通道归入 Tripo 国内站。
- 拆件按「获取分件 → 检查分组 → 保存导出」组织。可导入已有分件。修改分组后重新导出，再去贴图与组装。
  - 「交给 Agent」可选本地自行拆件、Tripo 网页或官方 API。对话中由主持人直接生成说明，也可手动复制。本地方式核对当前定稿和文件指纹，在副本上拆分，回读 GLB 并登记，不上传或扣费。
  - 「Studio 直接拆件」只列 Tripo 国内和国际站 API。先预检，再单独确认付费。切换方式、部位和通道后重新核对输入。
  - 拆头后、UV 前可选[Agent 面部重拓扑与表情布线](rework.md#agent-面部重拓扑与表情布线)。在静态副本上调整脸壳、眼周和唇口，采用后复核分组，第六阶段核对交接并复验动态表情。
  - 头部分件就绪后可选[Agent 重建头发](rework.md#agent-重建头发)。可按拆件、独立看图或分区混合在副本上重建整发或局部，经多角度自检和对照后可仅留存候选。采用后复核变化件并重新导出分组。
  - 保存分组后可按纹理组[智能减面](rework.md#智能减面)，按多角度观察或基础预算试减，支持锁定件、重点件和测线开口复查。仅采用后更新分件。
- 试装是可选步骤。按「添加部件 → 调整位置 → 验收接回」检查动作，修改方案后需重新生成验收副本。没有附件可直接进入发布页。
- 发布按「检查预览 → 署名与许可 → 下载成品」组织。可对高清预览[分部位试压贴图](release-textures.md)，对照满意后再导出，高清贴图随可编辑工程保留。导出记录与当前预览可能不同，修改模型或许可后要重新导出。

### 5.5 外观和预览背景

顶栏的「主题」可选自动、浅色或深色。自动模式跟随浏览器报告的偏好，两种偏好都未检测到时使用深色。部分浏览器会把未指定报告为浅色。若与宿主应用外观不一致，可手动选择。偏好保存在当前浏览器，同源的 Studio 页面同步切换，不写入角色工程。

主视窗可在「打光」里把预览背景设为随主题、浅灰、中灰或深灰。试装和静态对照页有各自的背景选择。切换界面主题不改变角色光照、材质或检查图背景。要改检查图背景，请在检查窗口内调节。静态对照选择「随主题」时，保存的 PNG 统一使用浅灰背景。手选颜色时按选定的背景出图。

---

## 6. Local Core 工具

[approvals](stage-approval.md) 在 CLI、MCP 与 HTTP 共享授权记录和执行路径。普通阶段提交接口自动核对对话额度，通用接口不可绕过计次。

以下列出核心制作操作。

1. `project_list` / `project_get(id)`  
   列出所有角色项目，或读取指定角色的完整 `project.json`（含当前阶段、各槽位选用文件、`revision` 与进行中任务）。
2. `asset_register(id, slot, file_path, source_meta, expected_revision)`  
   登记任意产物（原画、某视角参考图、候选模型、Studio 手修 FBX、贴图、手动编辑后的 `.blend`）。
3. `provider_job_submit(id, stage, provider, params, confirmed)`  
   提交外部付费任务。`confirmed=false` 时仅校验参数并返回预览摘要（供应商、接口、输入版本、任务数）；`confirmed=true` 时才真正发请求，并立刻将 `provider_task_id` 写入账本。
4. `provider_job_sync(id, job_id)`  
   查询外部任务最新状态，完成后自动下载结果并落盘登记。服务重启或超时恢复时优先调用此接口，避免重复下单。
5. `groups_set(id, texture_groups, physics_groups, expected_revision, material_groups?, rig_groups?)`
   保存纹理、物理和材质分组。Agent 可为部分零件指定绑骨用途，例如 `"rig_groups": {"left_hand": {"parts": ["body__palm"]}}`。左右以角色自身为准，每个零件至多一个用途，`left_hand`、`right_hand`、`left_sleeve`、`right_sleeve`、`torso` 仅适用于 `upper_body`。`waist_chain` 适用于 `upper_body` 和 `lower_body` 中的固定腰饰，全部顶点随 `hips` 刚性运动。随裙摆摆动的饰件使用 `swing_skirt`。省略 `rig_groups` 时保留当前纹理组仍支持的标注，改为摆动件或翅膀挂点会移除该件的旧腰饰标注。显式提交冲突标注会报错。传入对象时整体替换，`{}` 清空。此标注不增加纹理组或外部任务。
6. `blender_assemble(id)`  
   调用 Blender Worker 组装分件网格、恢复 UV、应用 MToon 材质并保存 `work/character.blend`。
7. `blender_rig_and_weight(id, skeleton_fbx, donor_blend?)`  
   从绑定返回值中仅读取骨架位置，拟合默认 CC0 素体（或用户指定的自定义 `donor_blend`）并传递身体权重，执行手指局部自动权重与静止姿势规整。
8. `blender_springs_and_vrm(id, springs_config)`  
   在当前 `work/character.blend` 上配置 SpringBone 骨链（含 `center` 锚定）与碰撞体，保留既有材质与 Shape Keys/表情，并生成可预览 VRM。
9. `export_release(id, vrm_meta)`  
   写入作者、模型名与使用许可信息，导出严格同版本的 `exports/avatar.vrm`、`exports/avatar.blend` 与 `exports/bundle.zip`。

---

## 7. Codex + Antigravity 双平台适配规范

| 适配维度 | 统一实现方式 |
| --- | --- |
| **规则与技能复用** | 仓库根目录提供唯一一份 `AGENTS.md`，各阶段流程指引放入 `.agents/skills/<stage>/SKILL.md`（Codex 与 Antigravity 均原生识别，一次编写两边共用）。 |
| **MCP 接入方式** | 仅维护一个极薄的 `stdio` MCP 入口（例如 `node bin/mcp.mjs`），在 Codex 与 Antigravity（`~/.gemini/config/mcp_config.json` 或独立 Plugin）中用同一配置启动，内部通过 HTTP 与本地 Core 通信。 |
| **内置生图适配** | 在 `AGENTS.md` 中约定：若当前宿主具备内置生图能力（如 Codex 图像工具或 Antigravity `image-generator`），生成落盘后直接调用 `asset_register`；若无内置生图或用户指定外部服务，则走 `provider_job_submit` 调用生图 API。 |
| **网页预览与浏览器兜底** | MVP 阶段 Web UI 统一运行于 `http://127.0.0.1:<port>`，兼容 Codex 桌面内置浏览器、系统浏览器及 Antigravity `browser` 子代理。 |
| **Phase 2 扩展预留** | 待核心链路稳定后，可将同一套前端打包为单文件 HTML，在 Antigravity 中作为 **MCP App（`aux_pane`）** 直接嵌进右侧边栏，点击界面确认即可向对话回传上下文，无需改动后端与核心 MCP 接口。 |

---

## 8. CC0 素体契约与开发里程碑

### 8.1 CC0 权重素体标准契约

- **来源与制作**：基于 **MPFB2 / MakeHuman** 导出的 CC0 基础人体网格与骨架独立制作，不接触、不提取任何受限制第三方套件自带素体。
- **骨架契约**：严格采用 **VRM 1.0 标准 55 根人形骨骼命名与父子层级**（包含 `hips`、`spine`、`chest`、`upperChest`、`neck`、`head`、左右肩臂手及 30 根手指骨、左右腿脚）。
- **权重职责**：素体仅提供高质量、对称、平滑过渡的**躯干、肩膀、颈部、骨盆及四肢权重**；30 根手指骨由 `blender_rig_and_weight` 针对实际角色手型执行局部自动权重并与手腕平滑混合；裙摆、头发与飘带先分离后交由 SpringBone 处理。
- **可替换性**：Blender 权重脚本只依赖标准 VRM 1.0 骨名，用户可通过 `donor_blend` 配置替换为 Q 版、写实或不同体型比例的本地素体，无需修改脚本逻辑。

### 8.2 推荐开发顺序（先啃核心底座，再补壳子）

1. **里程碑 1：底座验证（最优先）**
   - 用 MPFB2 制作并验收首版 CC0 权重素体（`assets/donor/donor-vrm.blend`），用极限测试姿势验证肩、腋、胯变形；
   - 开发并跑通 Blender 核心脚本（`assemble`、`rig_and_weight`、`springs_and_vrm`、`export_release`）；
   - 实测 TokenHub（生成 / 重拓扑 UV / 绑骨）与 Tripo 官方 API（核对粗分割与 4K 重贴图补齐路线）。
2. **里程碑 2：Local Core + `stdio` MCP + CLI**
   - 实现 `project.json`、`revision` 乐观锁、`provider_task_id` 账本与临时对象存储上传逻辑；
   - 实现 9 个 MCP/CLI 原子工具与共享 `AGENTS.md`，在 Codex 与 Antigravity 上各跑通一次跨 Agent 接力。
3. **里程碑 3：极简 Web UI 与验收交付**
   - 实现 5 个核心页面：参考图对比、3D 候选对比、头身比例与三视图叠加调整、**行走 + 静止横拖 + 物理开关**预览、同版本 `VRM + Blend + ZIP` 导出。

### 8.3 MVP 验收标准（3 条全部通过即完成）

1. **混合路线与防重扣费闭环**：用测试角色跑通「Agent 生图 → API 出候选 → 导入手修 FBX → 贴图 → TokenHub 绑骨 → 本地 CC0 素体传权重与物理 → 导出」，途中人工杀掉 Local Core 并重启，已提交外部任务能通过 `provider_job_sync` 正常找回结果，不重复计费。
2. **跨 Agent 接力与多角色隔离**：在 Codex 完成阶段 1–3，切换至 Antigravity 读取同一项目继续完成阶段 4–6；同时并行操作第 2 个角色，确认目录、状态 `revision` 与导出物互不干扰。
3. **局部返工与物理验收**：基于一个已有表情（Shape Keys）的全身 `.blend`，只调整裙摆碰撞体并将裙摆骨链 `center` 锚定至 `hips`，在预览页通过**静止左右横拖与物理开关**验证不再整片翻至髋后；重新导出的 `avatar.vrm` 与 `avatar.blend` 保持同版本且原有表情完好保留。
