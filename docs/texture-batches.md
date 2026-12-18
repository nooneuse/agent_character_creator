# 阶段 4 · 分图、局部精修和跨组校色

先看[同帧诊断](assembly-inspection.md)和[零件 UV](texture-check.md)。正常材质模糊、无光照底色清晰时，先看材质和灯光。底色本身缺细节但像素充足，可以局部修图。目标距离下纹素不足，且装饰是独立零件时，再考虑分图。分图本身不会提高原贴图的分辨率。

## 按零件分图

在「贴图与比例」展开纹理任务，打开「按零件分图」。默认每个原组共用一张。比如选上身，加一张「双翼」，只把左右翼分过去。可用材质、物理标签核对零件。保存前看从头制作时的任务数。原来 1 次 UV、1 次贴图，分两张后各 2 次。实际只需补缺少的任务。保存只在本地导出和回读模型。

- 每个原组独立编辑。整件只能出现一次，每张至少一件。重新分配后保留旧文件。「全部放回整组」并保存即可重新使用原组文件。原来的组装、手调和下游场景不会自动更新。
- Agent 读 Studio 项目响应的 `stage4_textures.groups`。以当前行的 `group` 和 `group_glb.path` 为准。分图行另带 `parent`、`name`、`parts`。按任务编号准备引导和参考图，核对 UV、返回贴图、正背面和遮挡面。头部子任务沿用仅正面输入。不要把保留的旧文件也送去下单。
- 每个子任务单独核对[预授权](stage-approval.md)和余次。原组授权无法直接用于分图。改名和排序保留编号，原组模型内容或成员变化后用新编号。任务 ID 相同也要复核输入、UV 和参考图是否仍匹配。
- 第 3 阶段导出发生变化时，按提示重新分图或恢复整组。组装前[预览影响](stage-impact.md)。无贴图的任务可用灰模占位，检查 `clay_fallback_groups`。分图逐任务[匹配三角面](texture-recovery.md)，若无法唯一恢复则停止组装。核对 `part_recovery`、比例、翼根、材质与绑骨归属。材质热切换沿用原分组样式，按各自贴图任务恢复 PBR 通道。

### 本地接口

`POST /api/projects/<id>/textures/batches` 一次更新一个原组，传当前版本。示例假定该组只有这三件。

```json
{
  "expected_revision": 12,
  "group": "upper_body",
  "batches": [
    {"name":"主体","parts":["body__tripo_part_0"]},
    {"name":"双翼","parts":["body__tripo_part_1","body__tripo_part_3"]}
  ]
}
```

返回更新后的 `revision`、`batches` 和 `stage4_textures`。用 `batches: []` 恢复已分图的原组。模型与方案位于 `textures/batch….glb` 和 `textures/texturePlan.json`，随第 4 阶段定稿保存。请通过接口变更方案。

## 在副本上精修

在「参考图与 UV 清晰度检查」选「贴图后 · 返回文件」，点零件，再选「在副本精修选中件」。确认目标和保护范围后创建[局部返工](rework.md)。默认仅复制这一份贴图 GLB。也可直接为贴图创建阶段 4 返工。

Agent 可在工作区内提取原分辨率底色和独占像素掩码。以下示例从仓库根目录执行，用任务包中的实际工作区、任务编号和件名替换参数。

```sh
workspace=/absolute/path/to/projects/demo/.rework/WORKSPACE_ID
blender -b --factory-startup --python-exit-code 1 --python blender/texture_polish.py -- "$workspace" upper_body body__tripo_part_1
```

在打印的 `scratch/polish-…` 中查看 `original.png`、`mask.png` 和 `report.json`。白色表示该件独占的像素中心。按需精修，将同尺寸、不透明的 RGB PNG 另存为该目录中的 `edited.png`。再次执行相同命令并追加 `--apply "$workspace/scratch/polish-…/edited.png"`。每次合成重新检查工作区、分类场景、三角面和底色，重新计算掩码。再次编辑请重新提取。

只更新副本中独占区域的底色，跳过重叠和留白。用无损 PNG 保存，核对新目录报告里的 `changed`、`outside`、`before_bytes` 和 `after_bytes`。对比解码后的像素，原 JPEG 转 PNG 可能变大。支持无扩展单缓冲区 GLB、单层 0～1 UV、独立共用一张内嵌不透明方形底色（最大 4096）。超出范围时保留原件，用合适的工具在副本处理。像素边界不会阻止过滤或缩小采样引起的串色，近远两种距离都需观察接缝。

提交 `rework inspect` 和修改前后同机位截图给用户。接回贴图只更新源文件。已组装角色先保护手调成果，按范围同步或重新组装，再复查下游版本。

## 两点校色

同帧诊断保留一侧正常材质、一侧无光照底色。开启「两点校色」，依次点脸和颈、手臂和腿或相邻衣片内部。两侧同步标记 A、B，显示屏幕 5 × 5 像素均值和 B − A，导出对照图保留读数。避开轮廓、阴影和反光，多取几处。底色视图也受材质颜色因子影响，不能直接把差值当成贴图修正值。改后复查目标、邻件、非目标区域、正常材质和实际文件体积。
