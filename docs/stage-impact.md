<!-- SPDX-License-Identifier: Apache-2.0 -->

# 制作状态与覆盖保护

在 Studio 顶部点击「制作状态」。左侧查看最近一次本地执行的变化文件和当前阶段依赖，右侧按磁盘现状预览操作。预览不会启动 Blender、保存草稿或调用供应商。真正提交时会使用表单里的本次参数再次计算。

## 如何读结果

例如修改头身比例会重写 `work/character.blend`。无发绑骨体和权重传递都读取它，已生成的角色预览和正式包也需要检查。Studio 保留这些下游文件，允许先比较再决定要不要重做。若通过[定稿与历史](stage-history.md)恢复到有记录的输入与成果组合，按该组合重新判断。

| 状态 | 含义 |
| --- | --- |
| 暂无成果 | 尚无该步骤的成果和既往成果记录 |
| 依赖未知 | 有现存文件，缺少证明来源的执行记录。第一次观察只用于识别后续变化 |
| 输入一致 | 受管文件与本地执行记录相符，仍需目视验收 |
| 待复核 | 观察到输入或成果变化、上游待复核，或存在需单独检查的表情基准 |
| 已复核 | 已确认这一组文件可继续使用。复核不改动模型，也不补造历史生成关系 |

有待复核项时先看最上游，展开「查看文件并复核」。实际检查通过后才能标记。之后程序重新计算其余提示。仅由上游引起的提醒可能消失，直接输入仍有变化的步骤要单独检查。全部成果缺失时请恢复或重做。阶段 5、6 共用场景与预览文件。重绑保留旧表情前备份，重做表情优先读取该备份，使用前请核对它和最新骨架是否相符。

## 哪些操作有保护

| 操作名 | 主要范围 |
| --- | --- |
| `parts/export-groups` | 分件网格、分组配置 → 分类场景、分组 GLB 和登记副本 |
| `assemble` | 分类场景、各组实际选中的贴图模型或回退白模、材质和比例设置 → 组装基准、角色、比例预览 |
| `proportion` | 组装基准及参数 → 当前角色、比例状态与组装参数 |
| `materials/reapply` | 按目标写回角色、基准或 VRM 预览。局部更新后需核对受影响的原有成果 |
| `rig/export-input` | 当前角色 → 无发模型、对齐信息与检查图 |
| `rig/build-vrm` | 当前角色、FBX、对齐信息、校正、分类资料及 CC0 素体 → 权重、物理和预览 |
| `expressions/build` | 表情前备份（首次使用准备好的场景）→ 共用场景、预览与表情检查图 |
| `export-release` | 当前可编辑场景与发布参数 → 发布信息、正式 VRM、Blend、缩略图、检查、清单和 ZIP |

有覆盖风险时，确认前先看「本次读取」「可能覆盖的现有文件」及保留的下游。风险提示给出需要人工核实的内容，无法据此判断某处网格或表情已经丢失。确认后，按 [PR21 的阶段范围](stage-history.md)保存覆盖前版本，已有相同版本时先核验并复用。保护失败停止执行。多阶段操作可能有多个恢复点。若 Blender 中途失败，部分工作文件可能已经改变，请检查并从「定稿与历史」恢复。自动保护不会撤销此前已单独保存的草稿。

## Agent 入口

在制作范围内，Agent 自行核对影响。预览的 `needs_confirmation` 为 `false` 时直接继续。为 `true` 时，对照已有授权核实覆盖范围和下游影响，只把尚未获准的取舍交给用户。参数、版本或文件发生变化后重新预览。只读检查和在返工副本上试修都无需预先保护正式文件。接回返工仍由用户决定。

以下示例假定项目为 demo，当前 rev 为 17。每次调用都使用最新修订号。项目版本冲突时停止写入，重新读取项目再判断。命令同样支持在 `impact` 前指定 `--projects-root`。

```sh
python3 -m server.cli impact status --id demo --expected-revision 17
python3 -m server.cli impact preview --id demo --expected-revision 17 --operation rig/build-vrm
python3 -m server.cli impact preview --id demo --expected-revision 17 --operation materials/reapply --options '{"target":"vrm"}'
python3 -m server.cli impact protect --id demo --expected-revision 17 --stage expressions
python3 -m server.cli impact review --id demo --expected-revision 17 --step preview --token '<当前步骤的 token>'
```

[同名 MCP 工具](../mcp/README.md)接收 `id` 和相同的参数。HTTP 入口为 `POST /api/projects/<id>/impact`。请求包含 `action`、`expected_revision` 和相应参数。

- `status` 返回 `steps`、各步骤当前文件摘要、待复核原因和 `last_build`。最近一次执行是历史事件，恢复后请以当前状态为准。
- `preview` 接收 `operation` 与 `options`。后者为实际请求除 `expected_revision`、`impact_token` 外的全部参数。先核对 `impact.inputs`、`overwrite`、`protect`、`warnings` 和 `downstream`。确认后向原操作路由提交同样参数、修订号和 `impact_token`（取自 `impact.token`）。CLI 的 `export-release` 同样支持 `--impact-token`。缺少必要确认或文件变化时请求会被拒绝，重新预览并核对，勿自动重试。
- `protect` 在**手工修改前**按 `stage` 建立或复用恢复点并记录当前观察结果。跨阶段修改时对涉及的阶段分别调用。外部 Blender 脚本执行后再次查看 `status`。
- `review` 只对当前允许复核的 `step` 生效。使用该步骤的 `token`，文件变化后需重新检查。

## 记录边界

本地记录保存在项目的 `.history/operations/`。使用受管文件 SHA-256、操作参数摘要、修订号与保护点 ID，保留输入和变化文件证据。状态比对忽略材质保存时间、分组成员顺序和分组备注，以及这些配置和发布元信息的 JSON 排版差异。覆盖确认仍核对实际读取文件的原始内容。不会把请求正文写入操作记录。状态查询和复核不增加项目 rev。保护依赖项目锁，外部编辑器不受锁约束，执行期间请勿同时写入。

本功能覆盖上述本地操作。付费任务、上传、独立配置保存、任意脚本和外部编辑器没有自动拦截。它们改变受管文件后可在已有观察记录的项目中检测到。模型内部实际访问了哪些贴图、未打包的外部资源及未记录的早期制作过程无法从文件摘要还原。需要隔离手工修改时使用[局部返工工作区](rework.md)。接受后可在制作状态查看最近接回的文件。网格、权重和表情差异见[模型差异与同帧对照](rework.md#模型差异与同帧对照)。
