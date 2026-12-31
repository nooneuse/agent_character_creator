# Agent Character Creator

独立、开源、跨 Agent（兼容 Codex 与 Antigravity）的 3D 角色制作套件，覆盖从原画到可编辑 `.blend` 与可用 **VRM 1.0** 的完整流程。

详细设计见：[精简 MVP 规格书](docs/mvp-spec.md) · 演进路线见：[Roadmap](docs/roadmap.md) · 许可边界见：[LICENSING.md](LICENSING.md) · 作品展廊见：[Gallery](gallery/README.md)（[GPT 酱 · 打歌服](gallery/gpt-chan-idol/README.md)）

## 核心特性

- **七标签页 Web Studio 工作流**：浏览器内贯通 `1. 参考图`、`2. 选模与API`、`3. 分件分组`、`4. 贴图与比例`、`5. 绑骨物理`、`6. 表情制作`、`7. 验收发布`，支持直接新建项目、本地资产上传、分步 Agent 一键复制规范与可视化进度追踪。
- **统一设置中心与多通道生图 / 建模 API**：顶部右上角「设置」弹窗管理 `OpenAI GPT Image` 与 `Gemini`（生图/修图）、`Tripo 国内站` / `Tripo 国际站`（生图与 3D 多视图建模）与 `TokenHub` 密钥文件路径或环境变量（持久化至已忽略的 `local/config.json`，后端不回传明文密钥）；各阶段支持在官方 API、网页端多候选模式与本地手动上传间自由混搭，默认沿用 `confirmed=false` Dry-Run 预检与 `revision` 乐观锁。
- **[对话授权](docs/stage-approval.md)** 可以说“这个角色都可以用 Tripo 网页端”，也可以说“这阶段 API 最多 12 次”。支持单次、阶段、跨阶段、追加和停止。只对缺口提问。需要查看用量时打开「制作状态 → 授权与用量」。
- **允许 Agent 主动查价** 在设置中心默认关闭。Agent 沿用本轮计费条件相同的可靠报价，保留网页积分核对与同价多候选比较。开启后，缺少报价时才查阅官方定价。保存后请重新生成任务包，上传和付费仍需授权。
- **[贴图参考图检查台](docs/texture-check.md)** 支持在贴图前对照正背面、定位漏画和越界、按可见零件放大复核并导出对照图。
- **三维度解耦分组、材质混搭与无损热更新**：第 3 页支持 **5 纹理组 × 9 材质组 × 5 物理组** 解耦划分（不增加 Smart UV / 4K 重贴图积分，上下半身分别细分为 `衣着` / `饰品` / `皮肤`）；第 4 页支持 `MToon × glTF PBR` 分组混搭与 12 轴头身比例微调；第 4/7 页支持 **`blender/reapply_materials.py` 一键无损材质热更新**，改材质混搭后直接写回已绑骨/已做表情的 VRM 并自动恢复原版 4K PBR 贴图，**免重做第 5~6 步**。
- **[全身动作快查](docs/body-motion.md)**。第 4 页看静态全身。第 5 页在单稿或同帧对照中定位关节收窄、躯干折回、跨件裂口等疑点，点选可见表面回到原动作。Agent 可以在独立副本试调肘部与胸前权重并回导复测。
- **VRM 1.0 绑骨物理、VRMA 动作与表情精修**：第 5~6 页支持独立触发绑骨权重与 SpringBone 配置、上传 `.vrma` 外部动作文件、开启透视级 **「显示物理骨架与碰撞体」** 叠加层、多角度面部特写镜头（`head` / `head_up` / `head_left` / `head_right`）以及 `blender/fix_eye_sclera.py` + `blender/fix_eyelid_curtain.py`（3/4 凹陷眼白平滑、`28×16` 不透明眼皮帘、`28×4` 随动双眼皮褶皱与 `happy` 内眼角收口精修）；第 7 页支持完整 VRM 1.0 Meta 授权（含 `otherLicenseUrl` 与 `thirdPartyLicenses`）正式导出与自检。
- **[部件导出与导入](docs/parts.md)** 在第 7 页把翅膀、尾巴等独立附件保存为部件包，连同蒙皮和物理链在另一个 VRM 上试装。只生成预览副本。
- **[部件组装 · 可选](docs/parts.md#部件组装)** 在第 6 和第 7 页之间打开试装台，微调附件，检查动作和物理。可以只存草稿，或验收后将可编辑场景和预览一起接回。
- **七阶段模块化 Agent Skills**：`.agents/skills/` 完整沉淀正交参考图、多视角 3D 候选、分件双分组、Smart UV + 4K MToon×PBR 贴图组装、VRM 1.0 绑骨与 SpringBone、13 表情 Shape Keys + 眼睑精修以及正式打包发布全流程。
- **洁净室单仓多许可**：主套件采用 `Apache-2.0`，独立 Blender 子进程脚本采用 `GPL-3.0-or-later`，内置标准 VRM 1.0 权重素体采用 `CC0-1.0`，展廊示范角色遵守各自 VRM Meta 授权。

## 目录结构

```text
agent_character_creator/
├── server/          # 本地核心服务：项目状态、设置中心、Gemini/Tripo/TokenHub 适配与 Web API (Apache-2.0)
├── web/             # 7 标签页本地 Web Studio 前端：参考图/选模/分件/贴图比例/绑骨物理/表情/验收发布 (Apache-2.0)
├── .agents/skills/  # Codex 与 Antigravity 共享 7 阶段工作流技能 (Apache-2.0)
├── blender/         # 独立 Blender Python 子进程处理脚本，含眼白/眼皮帘精修、无损材质热更新与 VRM 导出 (GPL-3.0-or-later)
├── assets/donor/    # 基于 MPFB2/MakeHuman 独立制作的 CC0 权重素体 (CC0-1.0)
├── gallery/         # 示范角色作品展廊（GPT 酱 · 打歌服，遵循角色的 VRM Meta 许可）
├── mcp/             # stdio MCP 接入说明与配置约定 (Apache-2.0)
└── docs/            # 规格书、Roadmap 与工程文档 (Apache-2.0)
```

## 快速启动

1. **启动 Web Studio（需本地安装 Blender 4.x/5.x；可通过界面右上角「设置」或环境变量配置密钥）**

```bash
export GEMINI_API_KEY="your_gemini_key"       # 可选：Gemini 生图/修图 API Key
export OPENAI_API_KEY="your_openai_key"       # 可选：GPT Image 生图/修图 API Key
export TOKENHUB_API_KEY="your_tokenhub_key"   # 可选：腾讯云 TokenHub API Key
export TRIPO_API_KEY="your_tripo_key"         # 可选：Tripo v3 API Key（或使用 *_KEY_FILE 指定路径）

python3 -m server.web_server --host 127.0.0.1 --port 8788
```

> 也可以不设环境变量，启动后在页面右上角点击 **「设置」** 填写本地密钥文件路径与 Blender 路径（自动保存至 Git 已忽略的 `local/config.json`）。

2. 打开 `http://127.0.0.1:8788/?tab=refs` 即可新建角色或加载本地 `projects/<id>/` 项目。

3. **运行[能力基线](docs/capability-baseline.md)**

```bash
python3 -m server.baseline
```

需要 Python 3.9+ 和 Node.js 24。自动运行 Python 和 Node 测试，可加 `--blender <可执行文件路径>` 测试建模工具。

## 创作者偏好

第 6 页 Agent 表情任务默认带入[清浅表情](preferences/expressions/style.md)，包括闭眼落点、眼线、唇弧和情绪强度。可以请 Agent [换一套文字和参照图](preferences/README.md)，对本机各角色生效。具体角色的明确要求和已认可设计优先。

## 局部返工、制作状态与历史

打开[局部返工](docs/rework.md)，圈定允许编辑的文件、创建独立副本并复制 Agent 任务包。先验收，再接受、继续修改或放弃。

打开[制作状态](docs/stage-impact.md)查看变化文件、待复核的下游和重建影响。高风险本地操作执行前会确认并保护现有成果。

在 Studio 顶部打开「定稿与历史」，保存已落盘的阶段成果，比较或恢复历史版本。恢复前自动保存当前范围。详见[操作说明与 Agent 入口](docs/stage-history.md)。
