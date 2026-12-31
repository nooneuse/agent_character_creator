# 和 Agent 一起做角色

在项目目录打开支持工具的 Agent，直接说“按这张图做一个能跑跳的角色，先看看头部”。主持人先看进度，推荐下一步，负责把素材和要求交给制作员。你可以随时在 Studio 选候选、调比例、看动作，也可以只看对话里的图。无需打开开关或复制任务包。

例如主持人可以这样交付一轮修改。

> 我把帽檐收窄了一点，侧面现在能看见眉尾了。正面轮廓保持原样。低头时还没查过遮挡，我建议先看一遍低头动作再定稿。

回答“保留这版，再把左边拉长一点”时，主持人先核对是哪个版本，必要时只问画面左侧还是角色左侧。在副本上继续，保留原件。只有你明确决定采用后才接回。对话和 Studio 共用已保存的项目、候选、成果、返工和授权。当前镜头、暂停帧、鼠标指向和未保存滑杆仍只在浏览器里。

## 主持人的操作

从仓库根目录运行。先读 `AGENTS.md` 和[主持人 Skill](../.agents/skills/character-creation-director/SKILL.md)。宿主负责启动制作员、派独审和异步提问。Local Core 整理进度、生成内部说明、记录交接，不会自行启动另一个 Agent。只读查看时只查状态和已有成果。用户给了旧任务包也可以接着用，先核对实际项目。

```sh
python3 -m server.cli project-list
# 只有明确要新建时才执行
python3 -m server.cli project-create --id iris --name 鸢尾
python3 -m server.cli workflow status --id iris --expected-revision 1
python3 -m server.cli workflow remember --id iris --expected-revision 1 \
  --data '{"sequence":0,"goal":"跑跳用 VRM","preferences":"帽子保留大轮廓","decisions":"用紫色","pending":""}'
python3 -m server.cli workflow prepare --id iris --expected-revision 1 \
  --data '{"sequence":1,"operation":"refs","goal":"先做一张全身设计稿","options":{"target_slot":"concept_three_view"}}'
```

- `status` 返回角色、项目版本、摘要、分阶段文件证据、候选和当前选择、上游变化、未决任务与授权用量、验收偏好、返工副本、进行中的委托、待处理反馈、最近交付和建议。证据只表示文件情况，不能证明美术质量或已经验收。缺少上游的老工程优先核对可用成品。结合[制作状态](stage-impact.md)、`project-get` 和当前请求判断。遇到未决订单先按[对话授权](stage-approval.md)核账。`workflow` 不授权、不下单、不接回、不发布。
- 每次调用都用实际 `expected_revision`。写主持记录还要用上次返回的 `sequence`。示例数字只在没有其他写入时成立。冲突后重读，确认目标、实际文件和授权仍匹配。主持记录保存在项目的 `.workflow/journal.json`，只通过服务写入，独立于项目版本和历史恢复。只放必要摘要，避免密钥、临时链接或整段对话。`remember` 按字段更新，空串清除。重要外观目标和复查点另写[制作记录](character-notebook.md)。
- `prepare` 保存一份委托。只需准备时就停在这里。`prepared` 尚未派工，`assigned` 才有登记的制作员。没有交付时 latest 为空。开始制作时把返回的 `agent_instruction`、相关 `memory`、`feedback`、输入文件与保护要求交给独立制作员。制作员只执行委托。每个项目同一时间只登记一份制作工作，独立读图可并行。已有委托用 `resume`，传 `task` 也可回看历史交付。恢复拿到原始说明，若有变化先核实，不要直接重放。若 relocated 为真，说明含旧目录，需要在新目录重新准备。确认旧制作员停写才能 `cancel` 并重新派单。取消仅结束记录，需带 `task` 和 `reason`，不会停掉进程、撤单或删除结果。

### 选择内部说明

| operation | 来源与 options |
| --- | --- |
| refs | 手动或宿主内置参考图说明。默认全身设定。可给 mode、target_slot、source_slots、prompt。外部路线另走 approvals |
| candidates | 指定 role 和 provider，按候选生成参数可选 model、model_seed、quad、face_limit、texture、pbr |
| segment | 选定模型拆件，指定 role 与 provider，支持 agent_local。可给 input_mode、copy_id、segmentation_granularity、split_by_connectivity |
| groups | 按已有拆件生成分组说明 |
| texture | 按已导出组准备贴图与组装，可给 uv_provider |
| proportion | 从已有比例状态准备调整 |
| rig | 绑骨、权重与物理 |
| expressions | 表情与口型 |
| vrm | 发布准备，署名、许可和发布决定由用户给出 |

可在 `prepare` 顶层传单次 `review_mode`，默认用项目验收设置。返工使用阶段名与已有 `workspace`，沿用副本范围和验收档位，不传 options 或 review_mode。首次只看成品用现有只读流程，需要正式复检时按[独立验收](agent-review.md)组织。精细绑骨的主持人仍需亲自同帧复验。无法委派时在对话中说明，制作登记为 `host-local`，独审待完成。

### 交付与反馈

取得实际制作员标识后登记。示例假设制作员随后按原有登记流程写入了一张图，项目版本从 1 到 2。用实际返回的任务 ID 替换 TASK。

```sh
python3 -m server.cli workflow assign --id iris --expected-revision 1 \
  --data '{"sequence":2,"task":"TASK","worker":"maker-1"}'
python3 -m server.cli workflow deliver --id iris --expected-revision 2 \
  --data '{"sequence":3,"task":"TASK","files":["images/concept_three_view.png"],"changes":"画好紫帽全身稿","checks":"核对正面帽檐","issues":"后侧待查","recommendation":"先看背面"}'
python3 -m server.cli workflow feedback --id iris --expected-revision 2 \
  --data '{"sequence":4,"task":"TASK","comment":"把帽檐收窄一点，帽顶不变"}'
python3 -m server.cli workflow prepare --id iris --expected-revision 2 \
  --data '{"sequence":5,"parent":"TASK","operation":"refs","goal":"试做窄帽檐副本","options":{"source_slots":["concept_three_view"],"target_slot":"concept_variant"}}'
```

1. 制作员回报输入和输出版本、实际文件、变化、证据、问题和建议。主持人核对实际文件、版本与 `review status` 后登记 `deliver`。四项文字必填，明确未验项。交付允许展示草稿，`review_state` 读取验收记录，`new` 表示还未记录自查。交付本身不表示合格。工作区交付可省略 files，由 Core 核对完整变更。
2. `url` 打开当前阶段或对应返工面板。优先附带具体的 `viewer` 和 `comparison`，按[静态对照](static-compare.md)附机位。相对地址拼上实际 Studio 服务地址，默认 `http://127.0.0.1:8788`。主持人先确认同一项目根目录的服务正在运行，必要时按[启动说明](../README.md)启动。普通阶段链接展示当前状态，不能用作永久版本快照。宿主支持时用本地绝对路径展示图片或短视频。旋转模型、选候选、调比例和试动作仍用 Studio。
3. `feedback` 绑定交付任务，重新核对文件摘要。若 `files_current=false`，对照历史与新稿，重新定位后再改。新稿用 `parent` 关联，原任务保留。参考图和候选可另出新稿。修改现有成果先用 [rework](rework.md) 创建限定范围副本，已有副本用 `rework continue` 传递新意见，再以同一 workspace 派工。复验原问题、相邻区域和保护项，交付新链接。若用户只是点评、放弃修改或已在 Studio 采用，用 `resolve` 传 task 和 decision 关闭反馈。实际采用、导出和覆盖另走现有确认流程。
4. 换会话后再取 `status`，用 `active` 和 `latest` 接续。候选已在 Studio 选定就沿用，无须重新询问。收到新的用户决定及时更新摘要。授权始终查实时账本，记录中的建议和用户偏好不能替代同意。

### 其他入口

HTTP 使用 `POST /api/projects/<id>/workflow`，发送 JSON。MCP 调用 `workflow`，额外传 `id`。两者均将 CLI 的 `--data` 字段放到与 action、expected_revision 同一层。例如 `{"id":"iris","action":"status","expected_revision":2}`。CLI 和 MCP 查询项目无需启动 Studio。
