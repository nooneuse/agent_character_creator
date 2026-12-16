<!-- SPDX-License-Identifier: Apache-2.0 -->

# 局部返工工作区

例如，要改善后裙在收脚时的穿模，同时保留表情、发型与上身权重。先保存当前工作，在 Studio 顶部打开「局部返工」。同一个项目可同时保留多个方案，各自有独立目录。只有接受修改会写回原项目。

## 创建和验收

1. 点击「新建返工」，选择阶段、填写修改目标和必须保留的内容。勾选允许修改的**现有文件**。例如第 5 阶段的 `work/character_vrm_ready.blend` 与 `exports/avatar_preview.vrm`，需要更新物理或验收报告时也勾选相应 JSON。
2. 创建副本后复制 Agent 任务包。任务包提供工作目录、原件摘要、目标、保护要求及历次补充。可关闭窗口，之后从「进行中」再次打开。只在当前副本工作，脚本、对照图、额外报告放在同级 `scratch/`。
3. 点击「刷新检查」。核对变化文件、将同步的登记副本和问题提示。包含预览 VRM 时，点击「打开只读验收」。可以在同一机位切换项目原件和返工副本，试播动作、物理、表情与视线，使用裙摆动态验收和饰品跟随。此页使用项目的工作预览，不读取正式发布 VRM。页面固定打开时的两个文件，之后又修改了副本时，请从工作区刷新并重新打开。
4. 选择下一步。
   - **继续修改**。填写下一轮意见并复制更新后的任务包。沿用现有副本，保留目标与保护要求。
   - **接受修改**。确认检查通过后，系统先保存或复用[阶段保护点](stage-history.md)，只接回有内容变化的选定文件，按需同步登记副本和摘要，项目 rev 增加一次。在[制作状态](stage-impact.md)查看受影响的成果。需要撤回时在同阶段的「定稿与历史」中恢复接受前的版本。恢复会覆盖整个阶段范围，请核对差异。
   - **放弃返工**。关闭该工作区，项目文件和修订号不变。已结束的工作区不可再次接受，副本与临时资料仍留在磁盘。

## Agent 入口

Studio、CLI 与 [MCP 工具](../mcp/README.md) `rework` 共用 Local Core。HTTP 使用 `POST /api/projects/<id>/rework`。MCP 额外传入 `id`。每次都要传最新 `expected_revision`，冲突时停止写入并同步。自定义项目根目录时在 CLI 的 `rework` 前加 `--projects-root`。

```sh
python3 -m server.cli rework list --id demo --expected-revision 17 --stage rig
python3 -m server.cli rework create --id demo --expected-revision 17 --stage rig \
  --goal "减轻收脚时后裙穿模" --preserve "保留表情、发型、上身权重" \
  --path work/character_vrm_ready.blend --path exports/avatar_preview.vrm
python3 -m server.cli rework inspect --id demo --expected-revision 17 --workspace '<工作区 ID>'
```

| action | 额外参数 | 结果 |
| --- | --- | --- |
| list | stage | 当前阶段的可选路径和项目中所有返工摘要 |
| create | stage、goal、preserve、paths 数组 | 工作区、任务包、目录和初次检查 |
| inspect | workspace | 变化文件、登记副本、问题、是否可接受和当前 token |
| continue | workspace、token、feedback | 在原任务追加一轮意见，返回新任务包及检查结果 |
| accept | workspace、token | 接受前的保护点、返工摘要与新修订号 |
| discard | workspace、token | 已结束的返工摘要 |

CLI 中 `paths` 对应重复的 `--path`。后续操作使用返回的 `task.workspace`。使用最新检查返回的 `token`，不能复用旧轮次的 token。先向用户展示结果和未验证项，按用户决定接受或放弃。Agent 不应因检查通过而自动接受。

## 文件与隔离边界

- 每个工作区位于 `projects/<id>/.rework/<工作区 ID>/`。其中 `task.json` 记录基线、范围和进度。 `files/` 只复制选定的文件，保持相对路径。 `scratch/` 不参与写回。每份副本独立占用空间，关闭后也会保留，避免误删手工结果。
- 支持第 1 至 6 阶段。一次选择一个阶段，第 5、6 阶段共用场景。项目清单、分组配置 `parts/groups.json`、候选选择、供应商任务、正式发布包及单独的登记镜像不在编辑范围。需要新增文件或发布时使用对应阶段流程。
- 不复制外链资源，也不重定向脚本里的绝对路径。编辑器可直接写入其他目录，请核对 Blender 的外部依赖和导出位置。工作区隔离适用于指定副本和受控写回，不提供操作系统级沙箱。
- 文件范围外的结果、缺失或空文件、链接、场景与预览只改其一、输入或原件漂移会阻止接受。Blender 自动备份和 Finder 的目录元数据会被忽略。仅修订号因无关操作改变时可在刷新项目后重新检查。若原件或受管输入已经改变，请从最新成果创建新工作区，对照旧副本移植需要的修改。
- 通过检查只表示满足文件范围与基本格式要求。系统无法从文件摘要证明同一场景导出、裙摆物理正确或表情完整。请按任务包逐项验收。接受期间请停止其他编辑器写入。若进程被强制中断，请检查原件与保护点再继续。
