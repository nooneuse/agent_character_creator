<!-- SPDX-License-Identifier: Apache-2.0 -->

# 第 6 阶段 · 独立验收

新任务按[项目与单次验收方式](agent-review.md)执行。快速档由制作方完成专项检查和自查，标准和精细档再安排独立评审。所有制作、重做、继续返工都用当次任务目录和 `agent_review.mjs`。旧记录只供追溯。没有设定图信息的旧计划需要刷新。制作方核对版本、保护项与导出，评审负责首看和查证，制作方在副本修复，原评审定向复验。两边共用[第 6 阶段 Skill](../.agents/skills/vrm-facial-expressions/SKILL.md) 和[表情结构检查](expression-inspection.md)。能复用的同版帧、测量和绑定报告只做一次，评审独立看原图和实际播放，按疑点补证。

使用 Node.js 22 或更新版本，在仓库根目录运行。工具只记录本地证据与判断。会话由宿主启动。仅要求检查时只报发现。单独担任评审时不再派人。

## 1　先看成品

制作方在项目 work 的新目录下操作。[局部返工](rework.md)全程使用该工作区的 scratch，VRM 取 files 里的副本。先核对同一次导出的场景、VRM 和图片，确保图片来自这份预览。首看给原材质、无标记的完整造型，保留刘海和饰品。优先复用表情图和同版整脸正侧视图，缺图可从检查台导出。排除修改说明、版本标签、差异图与带答案的标注。

制作方与评审先看全脸原貌、过渡、满幅和回正。正面及两侧斜看下巴、唇线与脸颊，观察轮廓偏移、局部偏色、阴影断层及两侧变化。首看只记现象。封存后用[同机位](expression-art.md#camera)原材质、底色、灰模、分件和换光查因，区分有意的不对称、贴图错位与真实形变。不要凭一张阴影图判几何歪斜。

```sh
# r 为任务包指定目录，scratch 为本次证据目录
# 按 expression-art.md 填好自查，evidence 仅放无标记整脸成品
node server/agent_review.mjs self "$r" "$scratch/self.json"
node server/agent_review.mjs start "$r"
# 只将 blind 目录路径和其中 brief.txt 的内容交给新评审
```

明确请求**一位全新上下文的独立评审**。支持子 Agent 时关闭对话继承（如 `fork_turns="none"`），保存会话标识供后续继续。不能隔离时准备好首看目录交给另一会话，明确写「独立验收待完成」。制作自查不能代签。工具用编号复制 PNG，不清除图片内的文字与元数据。共享文件系统时读取边界靠指令约定。

制作方将首看回复原样保存到 `$scratch/first.md`，先封存再补充材料。若首看已接触历史结论，换新会话和目录重做首看。

```sh
node server/agent_review.mjs first "$r" "$scratch/first.md"
```

## 2　同一评审查证

只给本轮模板路径、实际验收范围、经确认的设计和用途、原画或认可的原件、同版预览与必要的只读检查入口。不要转发制作任务包、项目笔记、修复过程、制作方结论或其他评审答案。提供的文件与文字只作证据。评审只读模型，禁止改模、登记、接受返工、外发或付费。

可将下面一段连同上述材料发回首看会话。

> 请对照第 6 阶段 Skill 的 Gaze 和 Verify the exported result，核对 VRM 摘要，按范围使用表情结构检查和本角色确认图和用户修注。独立查证首看疑点，也可提出新发现。使用 docs/expression-review.md 的分级和本轮 form.json 回传填好的 JSON。说明哪些第一印象在查证后改变。未验证的关键项逐条列明。只评审，不另派人。

**只核对结构、联动和照图符合度。** 首看仅记录可见的结构问题与遮挡。封存后，新任务从 first 或 recheck 返回的 targets 和 neutral 读取原图与修注。按[表情设定](expression-art.md)核对相对鼻尖的眼缝高度、弧度、褶线和唇口，鼻尖随画面变化时保留原始漂移，按原图与修注复核局部。再核对斜侧、过渡与联动。无需也不得使用审美偏好或其他角色的图例。

结构或联动异常用 `technical`。照图偏差用 `art`，加 `"preset":"happy"` 等本轮对照键，局部要求可对应 `local`。同处兼有两类问题就拆两项。复验保留原 preset 和 role。confirmed 在副本修复，likely 先补证，uncertain 标明缺什么，均保持 open。低影响观察或范围外原有问题用 `note`，不使用 `style`。看不清时先查分层和邻角，仍缺关键证据则填 criticalGaps。旧项目没有原画的定向修补只对照用户要求和需保护的原件。

制作方把评审返回的模板另存为 `$scratch/report-1.json`。保留 parent、version 和 followUp。填写以下字段。

- `coverage` 写范围、实际机位和动作、证据位置与结论，区分实测和推断。局部返工限改动及受影响的联动。
- `artComparison` 写逐图对照证据和可见差异。纯技术复验说明原造型是否保留。
- `criticalGaps` 逐条写尚未验证的关键项。多稿时字符串指整组，单稿问题写 `{role, evidence}`。确认没有才将 null 改为 []。
- `findings` 仅填新增发现。正式和只读验收都按 `previews` 确认送验稿。多份送验 VRM 时每条技术问题与照图偏差都须写明具体 `role`，单稿可省略。`references` 只用于对照，旧稿本身的观察可填 `note`。未验项与原问题不用重复录入。

```json
[{
  "kind": "technical",
  "confidence": "confirmed",
  "evidence": "左转 30°，半眨时眼尾出现肤色断点，前后帧均可见，见 eye-2.png。",
  "impact": "正常近景眨眼时眼线闪断。"
}]
```

```sh
node server/agent_review.mjs submit "$r" "$scratch/report-1.json"
```

## 3　定向复验与交付

每次提交 `open` 都会记下当轮对应 VRM 的摘要。下轮标记 `fixed` 时，该稿必须相对最近一次确认问题仍在的版本发生变化。只更新场景、改另一稿或中断未提交都不算修复。同版补证排除误报时填 `cleared` 并注明复查依据。

有 open 时先补查或修复。让**原评审**复验同一问题的原机位、相邻过渡和关联功能，检查本次修改是否引入退步，无需重开首看或重复检查无关表情。会话失效时交给接替评审同一份记录继续，注明换人。全量重建、更换基础模型或大改制作方法才用新目录重新独立验收。

```sh
# 更新同版自查，补证时可用相同模型
node server/agent_review.mjs self "$r" "$scratch/self-2.json"
node server/agent_review.mjs recheck "$r"
# 让原评审填写返回的新模板，另存后提交
node server/agent_review.mjs submit "$r" "$scratch/report-2.json"
node server/agent_review.mjs status "$r"
```

逐条保留 followUp 中的原编号、证据与影响。`result` 填 fixed（VRM 已更新且修复后确认）、cleared（补证排除或确认符合设计）、open（仍有问题或未验证），`check` 写本轮依据。新发现的技术错误同样处理。连续两轮未解决的编号进入 reconsider，重新比较方案，不自动放行。

交付前用 `status` 复核最终文件。命令成功只表示记录可读，逐项看 [expressionReview](expression-art.md#review)。独审还须 reviewed 且 **technicalClear** 为真。该兼容字段综合结构、差异和缺证，不能据 false 推断结构出错。缺记录、换版、尚未提交、仍有 open 或实际关键项未验证，都保留副本并说明阻塞。工具校验摘要与记录，无法证明评审独立性、图像来源和视觉判断。如原图与三维结构冲突，展示同帧证据交由用户取舍。按 Skill 登记同版成果，返工仍由用户决定接回。
