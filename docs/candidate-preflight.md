<!-- SPDX-License-Identifier: Apache-2.0 -->

# 候选模型深度检查与拆件输入预检

阶段 2 回答「哪里值得多看一眼」，阶段 3 回答「这次实际送去拆件的是哪一版」。检查、创建副本和预检都在本地完成，不改定稿、不增加项目版本、不发付费请求。

## 选模时按需检查

在 Studio 第 2 页选中一个候选后运行深度检查，或用 CLI。下例中的项目、版本和槽位均为示例，运行前替换成项目的当前值。

```sh
python3 -m server.cli inspect-candidate --id demo --expected-revision 5 --slot candidate_body_04
```

返回的 `directory` 相对于项目目录。每次运行独立保存到 `work/candidate_checks/<编号>/`，可在报告里核对槽位、项目版本和源文件 SHA-256。

| 文件 | 看什么 |
| --- | --- |
| `culling.png` | 同机位比较上排双面和下排背面剔除，留意消失的翼膜、衣摆或发片。 |
| `oblique.png` | 从四个斜上方角度观察遮挡、接缝、背饰和腰部。 |
| `components.png` | 按共边连通片着色。红圈最多标十处只共享一个顶点的连通片对，优先展示两侧面数都较多的连接。 |
| `normals.png` | 按面角法线与多边形法线的夹角着色。红色反向，橙色近切向，紫色未测。结合[同帧诊断](assembly-inspection.md#表面法线与异常着色)核对黑边。 |
| `report.json` | 每个对象的面类型、连通片范围、接触顶点、边界边数、超过两面共用的边及含零面积三角形的面。 |

在 Blender 导入后的静态几何上检查。单点连接按同一网格内的顶点索引判断，空间重合的独立对象不会算作相连。颜色可能重复，定位以报告为准。薄片、开口和接触可能是设计需要。工具不判优、不改法线，也不检测所有几何相交。修订后可登记为新候选，按同一视角复查并由用户决定是否采用。

报告中的 `normals` 汇总 Blender 导入后的面角总数、反向、近切向、未测数量。`objects[].normals` 另列各类标记的多边形序号（从 0 起）和是否有自定义法线。每个面按最明显的标记归类，数量按角分别统计。缺失的源法线可能由导入器生成。浏览器单件预览使用三角面，四边面拆成两个三角面后数量和朝向都可能变化，跨工具请比位置与实际外观。拆件上传副本不跑这项检查。

## 拆件前核对版本

第 3 页先选头部或身体，再核对当前定稿、来源任务、实际输入和指纹。网页任务包会写明上传路径，原任务号只供追溯。API 默认仅在同一通道有原任务号且下载、登记、当前主文件三份 SHA-256 一致时复用任务。旧记录缺下载指纹、文件改动、跨通道或选择了副本时，自动模式改用本地文件，强制指定 `task_id` 会拒绝不匹配的输入。缺本地文件时先恢复再核对。指纹只覆盖主文件，带外部依赖的模型应另核对依赖或使用自包含文件。

仅在目标渠道有要求时制作**纯几何** FBX。原件保留，副本不带 UV、材质、骨架或动画。

| `--copy` | 操作 |
| --- | --- |
| `triangulated` | 仅三角化，保留对象划分 |
| `joined` | 仅合为一个对象，保留多边面，不焊接顶点 |
| `single` | 三角化并合为一个对象 |

三角化会跳过零面积和同一对象内索引相同、绕序相同的重复三角形，逐项记录在 `copy.excluded`。确认这些变化可接受后再使用。工具重新导入 `upload.fbx`，对照转换后的预期几何核实对象数、顶点数、面数、顶点位置及重数、面覆盖和绕序。位置容差取包围盒最长边的百万分之一与 1e-8 个场景单位中的较大值。失败时不发布副本。

```sh
python3 -m server.cli inspect-candidate --id demo --expected-revision 5 --slot candidate_body_04 --copy single
# 如需使用上述副本，在以下预检与确认命令中都加上 --copy-id <返回的 copy_id>
python3 -m server.cli segment-candidate --id demo --expected-revision 5 --role body --provider tripo_cn > preview.json
```

阅读 `preview.json`。按[对话授权](stage-approval.md)查实时范围。已有额度时用 `approvals run`，指定 `stage=groups`、`operation=segment`、目标部位及 `options.expected_input`，使用副本时带 `options.copy_id`。只在缺少许可时向用户展示供应商、接口、参数、输入版本和任务数。**明确获准后**也可直接给相同预检命令加上 `--preflight preview.json --confirmed`，去掉输出重定向。每次提交一个角色部位，记录返回的任务号，下一次使用最新项目版本重新预检。中断时先同步已有任务。

HTTP 客户端使用 `POST /api/projects/<id>/candidates/inspect`，传入 `expected_revision`、`slot` 及可选的 `copy`。对 `POST /api/projects/<id>/parts/segment` 先传 `expected_revision`、`role`、`provider` 及可选的 `copy_id`、`input_mode`。确认付费时保持参数一致，附上 `confirmed: true` 和 `expected_input`（完整的预检响应字段 `input_check`）。项目版本、输入或副本变化时，重新预检，仅超出范围才追加确认。
