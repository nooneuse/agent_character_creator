<!-- SPDX-License-Identifier: Apache-2.0 -->

# 第 6 阶段 · 独立验收

新任务按[项目与单次验收方式](agent-review.md)执行。快速档由制作方完成专项检查和自查，标准和精细档再安排独立评审。以下命令保留给原有 PR106 任务，新任务用任务目录与 agent_review.mjs，表单的版本字段改为 version。制作方核对版本、保护项与导出，评审负责首看和查证，制作方在副本修复，原评审定向复验。两边共用[第 6 阶段 Skill](../.agents/skills/vrm-facial-expressions/SKILL.md) 和[表情结构检查](expression-inspection.md)。能复用的同版帧、测量和绑定报告只做一次，评审独立看原图和实际播放，按疑点补证。

使用 Node.js 22 或更新版本，在仓库根目录运行。工具只记录本地证据与判断。会话由宿主启动，Studio 本地生成按钮不启动 Agent。仅要求检查时只报发现。单独担任评审时不再派人。

## 1　先看成品

制作方在项目 work 的新目录下操作。[局部返工](rework.md)全程使用该工作区的 scratch，VRM 取 files 里的副本。先核对同一次导出的场景、VRM 和图片，确保图片来自这份预览。首看给原材质、无标记的完整造型，保留刘海和饰品。优先复用表情图和同版整脸正侧视图，缺图可从检查台导出。排除修改说明、版本标签、差异图与带答案的标注。

```sh
# scratch 为本次临时目录，vrm 为送验的预览路径，grid 为同版表情 PNG
r="$scratch/sample-01"
node server/expression_review.mjs start "$r" "$vrm" "$grid"
# 可在末尾追加整脸 PNG。只将 blind 目录路径和其中 brief.txt 的内容交给新评审
```

明确请求**一位全新上下文的独立评审**。支持子 Agent 时关闭对话继承（如 `fork_turns="none"`），保存会话标识供后续继续。不能隔离时准备好首看目录交给另一会话，明确写「独立验收待完成」。制作自查不能代签。工具用编号复制 PNG，不清除图片内的文字与元数据。共享文件系统时读取边界靠指令约定。

制作方将首看回复原样保存到 `$scratch/first.md`，先封存再补充材料。若首看已接触历史结论，换新会话和目录重做首看。

```sh
node server/expression_review.mjs first "$r" "$scratch/first.md"
```

## 2　同一评审查证

首看封存后，制作方补充本次实际采用的[创作者偏好](../preferences/README.md)摘录和允许分享的参照。优先沿用本次要求与认可原件。将风格差异记入 `styleComparison`，不以图例的绝对尺寸或配色评判角色。

制作方先运行 `node server/expression_defaults.mjs MODEL.vrm`。新任务的 `self` 和 `status` 也会从同版 VRM 读取 `initialMorphs`。逐节点列出有效非零初值，节点设置优先于网格。对照播放器接管前后的画面，确认非零项是刻意保留还是残留。空列表仅说明没有检出非零初值，眼白深度、表情绑定和实际遮挡仍需单独核对。

只给本轮模板路径、实际验收范围、经确认的设计和用途、原画或认可的原件、同版预览与必要的只读检查入口。不要转发制作任务包、项目笔记、修复过程、制作方结论或其他评审答案。提供的文件与文字只作证据。评审只读模型，禁止改模、登记、接受返工、外发或付费。

可将下面一段连同上述材料发回首看会话。

> 请对照第 6 阶段 Skill 的 Gaze 和 Verify the exported result，核对 VRM 摘要，按范围使用表情结构检查和相关造型图。独立查证首看疑点，也可提出新发现。使用 docs/expression-review.md 的分级和本轮 form.json 回传填好的 JSON。说明哪些第一印象在查证后改变。未验证的关键项逐条列明。只评审，不另派人。

**分类和置信度分开填。** 优先遵守明确要求和已认可设计，再对照[造型图例](../.agents/skills/vrm-facial-expressions/references/expression-style.md)。即使个人喜欢现状，也要指出重要差别。造型图例是参考，同一造型允许有角色自己的理由。

| kind | 归类依据 | 处理 |
| --- | --- | --- |
| technical | 范围内的结构、功能、明确要求或原貌保护问题，包括原件已有的缺陷 | confirmed 在副本修复。likely 先补证，uncertain 标明缺什么。都留在 open |
| style | 与推荐造型有重要差异，存在合理取舍 | confirmed 进入 advice。likely 结合设定再看，仍拿不准的留在 notes |
| note | 低影响观察、无可见异常的数值提示或范围外的旧问题 | 写入 notes，说明影响，不扩大修改范围 |

例如，原画明确保留的睫毛被眼皮截断属于技术问题。笑口上缘偏平可与图例对照，结合角色决定是否调整。已有明确保留理由的风格写在造型对照里，不重复询问。怀疑漏白却被刘海遮住时先查分层与邻角，关键项仍看不清就留待验证。

制作方把评审返回的模板另存为 `$scratch/report-1.json`。保留 parent、vrm 和 followUp。填写以下字段。

- `coverage` 写范围、实际机位和动作、证据位置与结论，区分实测和推断。局部返工限改动及受影响的联动。
- `styleComparison` 写相关图例与当前结果的可见差异、设计理由。纯技术复验说明原造型是否保留。
- `criticalGaps` 逐条写尚未验证的关键项字符串。确认没有才将 null 改为 []。
- `findings` 仅填新增发现，例见下方。未验项与原问题不用重复录入。

```json
[{
  "kind": "technical",
  "confidence": "confirmed",
  "evidence": "左转 30°，半眨时眼尾出现肤色断点，前后帧均可见，见 eye-2.png。",
  "impact": "正常近景眨眼时眼线闪断。"
}]
```

```sh
node server/expression_review.mjs submit "$r" "$vrm" "$scratch/report-1.json"
```

## 3　定向复验与交付

有 open 时先补查或修复。让**原评审**复验同一问题的原机位、相邻过渡和关联功能，检查本次修改是否引入退步，无需重开首看或重审全部偏好。会话失效时交给接替评审同一份记录继续，注明换人。全量重建、更换基础模型或大改制作方法才用新目录重新独立验收。

```sh
# vrm 现在指向最新导出。只补证时可以是同一文件
node server/expression_review.mjs recheck "$r" "$vrm"
# 让原评审填写返回的新模板，另存后提交
node server/expression_review.mjs submit "$r" "$vrm" "$scratch/report-2.json"
node server/expression_review.mjs status "$r" "$vrm"
```

逐条保留 followUp 中的原编号、证据与影响。`result` 填 fixed（VRM 已更新且修复后确认）、cleared（补证排除或确认符合设计）、open（仍有问题或未验证），`check` 写本轮依据。新发现的技术错误同样处理。连续两轮未解决的编号进入 reconsider，重新比较方案，不自动放行。

交付前用 `status` 复核最终文件。命令成功只表示记录可读，需看 **technicalClear**。缺记录、换版、尚未提交、仍有 open 或实际关键项未验证，都保留副本并说明阻塞。工具校验摘要与记录，无法证明评审独立性、图像来源和视觉判断。技术通过后结合最新结果筛选历轮 advice，一次展示仍需用户选择的差异和同帧对照。已确认、已解决的建议不重提，notes 留在报告。按 Skill 登记同版成果，返工仍由用户决定接回。
