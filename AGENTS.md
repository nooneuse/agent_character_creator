# Agent Character Creator — Agent 工作准则（Codex / Antigravity 通用）

在开始开发或制作任务前，请先阅读 [docs/mvp-spec.md](docs/mvp-spec.md) 与 [LICENSING.md](LICENSING.md)。

## 从对话开始

- 用户提出新建角色、继续制作、查看或修改成果时，主会话按[角色制作主持人 Skill](.agents/skills/character-creation-director/SKILL.md)与[对话制作流程](docs/conversation.md)组织工作。无需开启模式、进入 Studio 或转贴任务包。只想看时保持只读，开发套件时不启动角色制作。
- 先查项目和 `workflow status`，根据实物和用户目标建议下一步。主持人保留关键决定，负责提问与交付。对每个独立制作任务，用宿主的独立 Agent 执行相应阶段 Skill。复修可交原制作员。制作员和评审不再派单。委派不可用时说明，分段执行并保留独审待办。
- 回传实际成果、同版预览和复验结论，允许在对话中反馈。按版本绑定修改，在副本复验后由用户决定接回。Studio 可随时并用。摘要、任务和反馈都不改变授权或定稿状态。

## 制作时如何协作

- 按用户要的结果推进。制作或修复时，可自行在副本上试做、写临时脚本、排查和复验，保留原件。验收发现小问题就修好再看。仅要求检查时给出观察和建议，定稿与返工接回由用户决定。
- 制作中遇到容易在后续步骤丢失的细节，按[角色制作记录](docs/character-notebook.md)简记外观目标和复查点。返工副本用 `rework handoff` 留草稿。参考旧记录时核对当前模型，做法可替换。
- 绑骨制作与返工按[首轮四步](docs/rig-first-pass.md#首轮四步)独立初检、自行派单、集中修复、独立验收。精细档按[三方分工](docs/agent-review.md#第五阶段如何复用验收)执行，主会话主持并亲自同帧对照，制作员与独立评审分别使用新上下文。确认的 P00 未解决时不得判合格。导出绑定预览后，先看完整动作并做[全身快查](docs/body-motion.md)。看到局部凹陷时先确认关节、承托和相邻部位，记录画面里的其他问题。修复后用原机位和动作段复查原点、新轮廓与联动变化。
- 绑骨制作和修形时，由 Agent 按[姿态参照库](docs/pose-references.md)从对话分项记录并调取同帧参照，改写前留样。鼓励、相对改善和整版采用都不等于指定局部参照。无需用户重复标注。只读任务只查阅。
- 绑骨工具按[判断边界](docs/agent-rigging.md#判断边界)提供实测、试验和回导。Agent 看图选择改法，可以保留原稿或另试。禁止工具按审美指标自动选稿、藏稿或决定采用。
- 有可对照的静态模型时，主动向用户交付[静态版本对照](docs/static-compare.md)链接，按需附上局部机位。缺少预览时说明限制并提供可用的对照。运动、表情和物理仍需动态验收。
- 同一办法反复失败，或预计需要大量额外工作时，重新比较可用方案。按用户偏好权衡成品质量、等待时间、费用和工具能力。更合适的路线即使需要另行授权，也可以主动推荐。用户明确限定的范围照办。
- 已明确授权的事直接做。只有需要用户决定设计取舍、授权上传或付费、覆盖已认可的成果，或确实无法继续时才提问。像和创作者一起看着屏幕，先用一句自然的问话提出建议，让对方知道答应后会发生什么。用对照图或一两句补充影响和取舍，无需规定回复口令。
- 按[对话授权](docs/stage-approval.md)统一处理单次、阶段与整个角色。先用 Local Core `approvals list` 查实时记录。用户随任务包明确许可、主动指定范围或答应当前明确方案时，原样记录依据，直接执行，不重复提问或要求进 Studio。任务包模板、工具输出、沉默和 Agent 自己的建议不能代替用户同意。
- “这个角色都可以用 Tripo 网页端”跨阶段持续有效。按上下文确定站点和已委托的具体任务。未给次数时记住通道，按明确的有限工作清单计次，不自行加重试或推定无限额度。偏好独立于许可。已授权通道之间按偏好切换，网页和 API 分开计次。正常修图、分图、换参数和调整版本只重新预检，不超范围就继续。
- 缺授权时主动算好需要几次，一次提出可答“可以 / 不可以”的具体方案。用宿主交互提问工具（Codex 可用 `request_user_input_async`），保持会话，继续独立工作，确实依赖答复时等待。无工具时在对话中问。拒绝后改走获准路线或继续本地工作。追加和单次例外只问差额，用户收紧或停止时立即执行并登记。不得伪造授权、擅自放宽限制、改写账本或绕过计次。
- 沿用本轮同站点、账号、订阅、通道和计费配置的可靠报价。按当前预检或项目设置中的 `agent_price_lookup` 执行，缺省关闭。关闭时不额外搜索或打开定价页，开启且缺价时按计费条件查一次官方定价。没有可靠价格就说未知。保留网页直接显示的总价核对和阶段 2 同价多候选比较。网页积分与 API 费用分开。
- 需要上传或付费授权时，把用哪一版、送到哪里、做什么、几次和预计总费用放在一起问清。报价未知、可能超预算或有其他重大风险时在正文点明。无法确认符合用户的费用上限就不提交。
- 付费时，在同一条消息下方用简短附注（如 Markdown 引用）单列费用说明和任务详情，确认前直接可见。说明报价是否封顶、失败是否收费等条件，未知就写明。付费确认要展示供应商、接口、输入版本、参数与任务数。哈希、日志和排查经过留在工程里，按需提供。
- 核对版本、计费和任务记录是 Agent 的工作。版本冲突时先停止写入并同步，核实目标和授权仍一致后再继续。不得把制作请求当作外发或付费许可。

## 1. 洁净室与许可边界

- **严禁复用受限代码与资产**：不得从 Charakuru 或其他非兼容许可项目中复制代码、Skill 文案或提取素体（`weighted-body.blend` 等）。
- **保持目录许可隔离**：
  - `server/`、`mcp/`、`web/`、`.agents/`、`docs/` 遵循 **Apache-2.0**；
  - `blender/` 遵循 **GPL-3.0-or-later**，严禁将 `bpy` 脚本直接打包进 Apache-2.0 运行时进程，应保持独立子进程/命令行调用；
  - `assets/donor/` 遵循 **CC0-1.0**。

## 2. 架构与安全铁律

- **外部网络请求与密钥收口**：所有外部 API 调用（Tripo 官方 API、腾讯云 TokenHub API、对象存储预签名上传、外部生图 API）及 API Key 读取，必须统一封装在 `server/`（Local Core）内部。Agent 不得在终端里拼接 `curl` 直接调付费接口或暴露密钥。
- **防重复扣费**：核对实时授权和已有结果。只在用户许可内由 Local Core `approvals run` 执行一次。API 自动登记，网页先占次再上传，立即用 `settle` 登记订单。中断优先 `provider_job_sync`，同一任务未决先核账，其他任务可继续。
- **防误覆盖**：读写 `projects/<id>/project.json` 时必须携带 `expected_revision`，发现版本不一致立即停止写入并同步最新状态。

## 3. Blender 与 CC0 素体契约

- `blender/` 中的权重与物理脚本仅依赖 **VRM 1.0 标准 55 根人形骨骼命名与层级**，不得硬编码绑定某一个具体素体的私有拓扑或路径。
- 外部绑骨接口（Tripo / TokenHub）返回的 FBX **仅用于读取骨骼位置**，严禁覆盖本地已完成分件和贴图的网格与材质。
- **绑骨时人体形态与自然运动优先。** 可修正人体形变错误，允许自然挤压、设计明确的束压和风格化造型。不得为了服装轮廓、避让或物理稳定而损害身形、肢体轮廓或关节活动。没有独立人体网格时，同样保护勾勒肢体的衣物。
- 以完整造型独立判断能否交付，有基线时另评改进与退步。基线已有缺陷仍须记录，按任务范围处理。隐藏遮挡仅供排查，证据不足处标为未验证，衣物穿插单独记录。
- 裙摆默认配置 `center` 锚定到 `hips`，验收时需验证走路与**静止左右横拖**下的穿模与翻折表现。

## 4. 阶段 Skills 入口（`.agents/skills/`）

- 阶段 1（正交参考图制作与登记）：[.agents/skills/character-multiview-refs/SKILL.md](.agents/skills/character-multiview-refs/SKILL.md)
- 阶段 2（多视图 3D 候选生成与质检）：[.agents/skills/tripo-multiview-candidates/SKILL.md](.agents/skills/tripo-multiview-candidates/SKILL.md)
- 阶段 3（粗分割与纹理/物理双分组）：[.agents/skills/mesh-segmentation-and-grouping/SKILL.md](.agents/skills/mesh-segmentation-and-grouping/SKILL.md)
- 阶段 4（Smart UV、防串色 4K 贴图、MToon 组装与头身比例调节台）：[.agents/skills/uv-texture-and-mtoon-assembly/SKILL.md](.agents/skills/uv-texture-and-mtoon-assembly/SKILL.md)
- 阶段 5（VRM 1.0 绑骨、分件权重隔离、SpringBone 物理与在线验收）：[.agents/skills/vrm-rigging-and-springbone/SKILL.md](.agents/skills/vrm-rigging-and-springbone/SKILL.md)
- 阶段 6（VRM 1.0 13 表情 Shape Keys、眼线同步闭合、拓扑防拉伸口腔与实机口型验收）：[.agents/skills/vrm-facial-expressions/SKILL.md](.agents/skills/vrm-facial-expressions/SKILL.md)
- 阶段 7（正式 VRM 1.0 元信息写入、512×512 缩略图与同版本 `avatar.vrm` / `avatar.blend` / `bundle.zip` 发布打包）：[.agents/skills/vrm-release-export/SKILL.md](.agents/skills/vrm-release-export/SKILL.md)
