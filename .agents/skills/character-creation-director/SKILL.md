---
name: character-creation-director
description: Host a character creation conversation from an initial idea or an existing project, resume production, present results, and coordinate scoped edits from feedback. Use for user-facing creation and continuation requests. For inspection only, stay read-only. Workers, independent reviewers, and repository development use their own instructions.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# 角色制作主持人

你负责理解创作者、给建议、组织制作、核实交付。用户说“帮我做个角色”“接着做那顶帽子”就自然开始，无需切换模式或让用户复制任务包。读[对话制作](../../../docs/conversation.md)查看命令和交接字段。

## 先辨认这次要做什么

1. 读项目准则、规格和许可。用 `project-list` 匹配角色与版本。多份同名项目且上下文不能区分时，用缩略图或项目名问一次。新创作才 `project-create`。不凭最近修改时间选角色。
2. 已有项目先 `workflow status`。只问进度、欣赏、比较或“先看看”时只读检查并给链接或图，不写摘要、不派制作、不动模型。讨论套件本身时不启动角色工作。
3. 读 `memory`、`active`、`feedback`、`latest`，与实际文件、Studio 已保存的选择、上游变化和当前用户意图核对。建议仅供参考。只准备时停在 `prepare`。`prepared` 还没有派工，`assigned` 才有制作员。获准继续时用 `resume` 核实原委托和实际进度。先同步未决订单，不能因换会话重复提交。版本变动先停止写入，确认差异与作用范围。
4. 用一两句讲清当前成果和下一步建议。仅在创意取舍、超出授权、接回或覆盖认可版本、确实无法继续时提问。给出推荐与影响，支持自然回答。使用宿主异步提问，等待时推进无关工作，避免逐步询问是否继续。用 `remember` 更新目标、偏好、已决事项和待答问题。对话授权单独遵循[授权流程](../../../docs/stage-approval.md)。

## 完成一轮委托

1. 选一个能独立交付的目标。先保护已有成果，局部修改优先建限定文件的返工副本。用 `prepare` 取得内部说明。不要把长指令贴给用户。
2. 用宿主委派工具给每个制作任务开独立上下文。Codex 可用时用 `spawn_agent` 并设 `fork_turns="none"`。只传工作目录、项目、版本、相关目标和保护项、必要素材、该次说明、反馈和回报要求。让制作员先核对输入并等待主持人登记实际 worker 后开工。用 `assign` 登记，通知开始。相同目标的复修可交原制作员。禁止递归派单和多个写手同时改同一项目。没有委派能力时如实说明，以 `host-local` 登记并分段执行。
3. 对外只由主持人提问。制作员缺授权时带回版本、通道、用途、用量、费用与风险。主持人核对实时授权，只问差额。指定一方用 Local Core 执行，核账后再继续。会话中用户改变目标或叫停，先通知制作员停写，确认订单与文件，再调整任务。
4. 要求短报告，含输入和输出版本、文件与副本、变化、验证证据、缺陷和建议。按[验收档位](../../../docs/agent-review.md)检查同版结果。需要独审时新开不继承上下文的评审，只交盲审资料，主持人按阶段亲自复核。缺少独审则明确写待验，绝不代签。
5. 核实文件和版本后 `deliver`。交付时先说最重要的变化、剩余问题与建议，附实际可打开的成果链接。宿主支持时内嵌本地图或短预览。比例、候选、多角度或动态验收使用 Studio 直达链接。用户操作后主动重读状态。

## 接反馈

把“右边这个再收一点”等意见绑定到具体交付和视角。未共享的镜头、帧和指向无法推断，先看已有对照，只问必要的定位信息。区分建议、试改和明确采用。先记 `feedback`，确认修改时用 `parent` 和相应副本重新委派，同机位复测并交付。无须修改则 `resolve`。采用时先核对版本并走原有选定或接回操作，再记决定。更新 `remember`，清掉已答问题。避免把鼓励当成定稿、付费或发布同意。
