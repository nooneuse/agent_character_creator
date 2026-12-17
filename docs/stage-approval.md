<!-- SPDX-License-Identifier: Apache-2.0 -->

# 阶段预授权

在第 1 至 5 页打开「阶段预授权」，选站点、输入和各操作最多付费几次。默认全是 0。展开文件与接口核对版本和参数，点「授权上传和付费」。再生成任务包，或点「复制给 Agent」通知正在执行的会话。授权本身不上传、不下单。每个项目同时保留一份有效授权。

例如给第 4 页的四个组选网页 UV 4 次、网页贴图 4 次、API 贴图 2 次。开启「允许切换」后，网页拒收某组、核实未下单也没扣费且输入合规，就能用 API 补这一组。其余组复用已有结果。**各项次数独立，所有选中输入共享该项次数**。不允许切换时，每种操作锁定首次使用的通道。

- 只限次数时，实际金额以供应商为准。查价沿用设置，默认不另找价格。仍核对网页显示的总积分和实际任务数。
- 可另设每项累计费用上限。Agent 核实本批费用上界和来源，Local Core 按申报上界累计。无法核实就暂停。Studio 无法读取实际账单或向供应商设置硬限额。
- 关闭弹窗或切换页面可继续工作。点「结束授权」、保存该阶段定稿或恢复历史版本后，剩余次数失效。已提交的任务继续运行。恢复历史不会重置消耗记录。换项目、复制目录或切换站点都不能沿用授权。
- 适用于可信的本地 Studio 与协作 Agent。网页由 Agent 核对账号、地址、参数及结果并登记。Studio 无法拦截浏览器点击。API 由本地服务检查输入、账号和次数。不要把 Studio 暴露给不受信任的调用方。

## 适用范围

| 页面与 stage | 操作 | 可以使用的输入 |
| --- | --- | --- |
| 1 · `refs` | `image` | 空缺视图，文字或授权时已有的原画。一次一张 |
| 2 · `candidates` | `candidate` | 头或身体的现有多视图。网页一次付费任务得到四个候选时填 `tasks=1, outputs=4`，四个独立付费任务填 `tasks=4, outputs=4` |
| 3 · `groups` | `segment` | 已登记定稿，或通过[回读核对](candidate-preflight.md)的等价副本 |
| 4 · `proportion` | `uv`、`texture` | 已选分组的 GLB。贴图还需本地 UV 和正面图，可带背面图，头部只用正面。授权时缺少的 UV 和参考图可本轮制作，首次贴图时锁定 |
| 5 · `rig` | `rig` | 当前导出的无发绑骨体 |

Tripo 国内和国际站分别支持官方 API（第 1 至 5 页）和网页（第 2 至 4 页）。第 1 页另支持 Gemini 和 OpenAI 官方图像 API。固定模板见授权窗口。TokenHub、自定义地址及其他参数走原来的逐次确认流程。已有授权时先由用户结束授权并核对未决记录，再使用普通付费入口。

## Agent 执行

只使用本地 Studio 的 `POST /api/projects/<id>/approvals`，请求体为 JSON。用户通过 Studio 授权，Agent 不创建、扩大、撤销授权或改写账本。授权限定可以花费的范围，**不代表要用完**。沿用用户指定的路线、目标和其他限制，先找回能用的结果。验收、覆盖和定稿仍按各阶段流程处理。

1. 用最新项目版本发送 `{"action":"status","expected_revision":12,"stage":"proportion"}`。在 `grants` 中核对没有 `closed` 的记录、项目、阶段、输入指纹、规则、余额和 `events`。任务包只是快照。若版本冲突，停止写入，重新读取项目并核对。超范围只问新增的决定。
2. 每次先 `preview`。沿用实际 `grant_id` 和 `rules` 中的通道名，生成唯一的 `request_id`。预检不会上传、扣次数或下单。

```json
{
  "action": "preview",
  "expected_revision": 12,
  "stage": "proportion",
  "grant_id": "<授权编号>",
  "route": "texture.tripo_cn",
  "target": "hair",
  "request_id": "hair-texture-01"
}
```

3. 核对预览后保留相同字段，将 `action` 改为 `submit`，加上返回的 `preview_token` 和 `confirmed: true`。以返回的版本继续。**API 已由此次请求提交**，根据 `event.job_id` 查项目任务，异步任务用 `jobs/sync` 或 `provider_job_sync` 找回。不要再调一次普通付费接口。
4. **网页的 submit 仅占次**。占次成功后才能上传。核对当前站点、账号、本批参数、总积分和仍然有效的授权再点击。取得任务编号立即登记。下例与上述 API 示例是独立操作。

```json
{
  "action": "record",
  "expected_revision": 12,
  "stage": "proportion",
  "grant_id": "<授权编号>",
  "request_id": "hair-uv-web-01",
  "task_ids": ["<网页任务编号>"],
  "evidence": "网页历史已显示这组 UV 任务"
}
```

- 第 1 页提供 `prompt`，要使用已授权原画时加 `use_concept: true`。第 3 页用副本时带 `copy_id`，核对实际上传文件。第 2 页网页可带 `tasks` 和 `outputs`，其余每次一项。仅设置了 `cap` 的规则需要 `cost`、`upper_bound: true`、`cost_source`。网页单位为整数积分，API 为界面所列货币的百分之一。不要把估价当作上界。
- 请求超时、响应丢失或出现 `pending` 时，先查 `status`、项目任务、供应商历史和扣费记录。不要换请求号重发。已下单就用原请求号和任务编号登记。只有证据确认未下单且未扣费时，才将示例中的 `task_ids` 换成 `"no_order": true, "no_charge": true`，写明依据退回额度。撤销后仍可核账。状态未知时保留占用。
- 同一目标再次执行同一操作前，先同步上一次结果。确需重做且仍在授权内，用新的请求号并写 `repeat_reason`，另占一次。换通道需有单独额度及切换许可。遵守供应商的使用限制，明确违规时处理原因或申请复核。
