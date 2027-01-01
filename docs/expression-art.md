<!-- SPDX-License-Identifier: Apache-2.0 -->

# 第 1 阶段选表情，第 6 阶段按图还原

第一阶段在 Studio「参考图 → 表情设定图」复制任务包，在对话里看原图、改图和选图。**由创作者判断原画结构。** Agent 展示所有候选，包括有重复线条的图。不得自行筛掉、修正或重画，不能替创作者判断哪条线要保留。第六阶段照确认图制作，按图查差异，独立复核模型的结构与运动。用户仍在 Studio 试演和决定接回。

## 先做六格

以用户确认的正面头图为共同来源，逐次附同一中性图。保持正视、五官比例、头部姿态、发型、妆容与取景。只用用户提供的图片或宿主内置生图。不可用时说清缺项。不要外发、切付费通道或向 3D 任务追加图片。仅要求建模四视图时不追加表情。

| 次序 | 图与建议提示 | 用于 |
| --- | --- | --- |
| 1 | 只改为自然闭眼，双眼完全合拢，嘴和眉保持平静 | blink，按角色自身左右派生 blinkLeft、blinkRight |
| 2 | 双眼笑弯并完全闭合，张口大笑，画清口腔、唇线和脸颊 | happy |
| 3 | 无文字、无边框、等分四格，每格完整同画幅。从左上按行依次为生气、难过、惊讶、放松 | angry、sad、surprised、relaxed |

可以分开生成或导入单图。用户只要求替换某一格时，其余保持原样。五元音 aa、ih、ou、ee、oh 沿用中性唇缝与发音检查。四向视线按原貌制作，在 13 个预设之外。

## 在本地保存用户选择

在仓库根目录用 Python 3.9+。图片命令需要 Pillow（建议在本地虚拟环境中安装 `Pillow>=10`），其余服务不依赖它。所有命令都要传当前项目版本，示例中的变量和坐标按项目替换。先查 status，读取 head_front、现有 confirmed、drafts、missing、stale。在用户仍未确认正面头图时先展示该图。

```sh
id=demo
rev=12
python3 -m server.cli expression-art status --id "$id" --expected-revision "$rev"

# 示例四格图为 2048×2048，crop 顺序为左、上、右、下，右下不包含
python3 -m server.cli expression-art draft --id "$id" --expected-revision "$rev" --items '{
  "blink":{"file":"closed.png"},
  "happy":{"file":"laugh.png"},
  "angry":{"file":"four.png","crop":[0,0,1024,1024]},
  "sad":{"file":"four.png","crop":[1024,0,2048,1024]},
  "surprised":{"file":"four.png","crop":[0,1024,1024,2048]},
  "relaxed":{"file":"four.png","crop":[1024,1024,2048,2048]}
}'
rev=13  # 使用上条命令实际返回的 revision
python3 -m server.cli expression-art sheet --id "$id" --expected-revision "$rev" --out sheet-01
```

把 sheet.png 和未标记的高清图都给用户。sheet 优先展示草稿，标题在图外，文件裁切与状态检查不判断画得对不对。允许整组确认或部分确认。只按用户实际选择填 items 和 decision。如下示例中用户只采用两张，并明确说明如何解释重复线。

```sh
pick='{"blink":{"structure":"眼窝线只取下方一条"},"happy":{}}'
words='闭眼、开心采用，眼窝线只取下面一条'
python3 -m server.cli expression-art preview --id "$id" --expected-revision "$rev" --items "$pick" --decision "$words"
# 核对 previous、proposed、recheck，使用上一步返回的原值
python3 -m server.cli expression-art confirm --id "$id" --expected-revision "$rev" --items "$pick" --decision "$words" --impact-token "$token"
```

- 修注可含 structure（用户指出的结构取舍）、direction（形状或动作要求）、profile（侧面目标与证据位置）。例如 `{"happy":{"amend":true,"profile":"满笑侧影按已采用图 work/lip/right.png，保留正面开口"}}` 仅补充已确认目标，待选草稿不变。相对调整要保存结果和机位，避免反复减半。新图有旧修注时先对照旧目标，请用户解决冲突。替换目标只带本次明确保留的修注。
- 图片在 `work/expression_art/`，正式和草稿清单分别是 `work/expression_art.json`、`work/expression_drafts.json`。清单记录来源摘要、裁切、单图与中性图摘要。每次写入前自动保护 refs，冲突停止。普通参考图返工不单独接回设定图或清单。换图用 draft、preview 和 confirm，补修注用 amend。可用[阶段历史](stage-history.md)先比较再恢复，注意整个 refs 的变更范围。不会重做候选、UV 或 VRM。
- 正面内容变化时旧图保留，标为 stale。重新展示，确认仍可用时重新 draft 旧图并按用户选择确认。只换一格时重看对应形变与联动，blink 同时查左右单眨。独审记录绑定同一组目标与同一版成品，复用未变部分前核对摘要。换目标后刷新任务包，返工使用「继续返工」。不要从过时记录宣布通过。

## 导出后核对

首次或全量重做必须有六张已确认图。按[第六阶段 Skill](../.agents/skills/vrm-facial-expressions/SKILL.md)先核实表情前场景。以当前用户明确要求及本角色设定为准，旧成品仅保护未改部分。旧角色播放、发布或指定局部修复不需要补全六格。开始局部精修和接回前都核验工作预览中已有的有效表情。零权重、场景外节点和无位移的形态键不能单独证明已有表情。材质或纹理绑定仍可使用。需要重新设计时仅补相关图。检查中性眼白、眉毛、妆容和唇缝，再依次做眨眼、开心、其他情绪、口型和视线。

用 Node.js 22+ 和 Playwright Chromium 从同版 VRM 取景，或使用[Studio 检查](expression-inspection.md)导出同机位原材质图片。所有输出指定**新目录**。返工时从 files 读取 VRM，所有输出写在 scratch。

```sh
node server/expression_frames.mjs projects/demo/exports/avatar_preview.vrm projects/demo/work/shots
# 可在目录后只列个别预设，例如 blink happy
```

命令采用 Studio 的正交面部取景。可用 ACC_CHROME 指定浏览器。默认只在读入模型前加载 Studio 的 Three.js 与 VRM 脚本。完全离线时用 ACC_EXPRESSION_MODULES 指向可信的同版本模块平铺目录。传入 VRM 前断网，仅接受内嵌资源。包含中性、每格 25/50/75/100%、±45°、±80° 和回正，frames.json 保存机位、权重与摘要。检查实际取景。仍需在 Studio 验证斜仰、连续运动、单眼、极限视线和说话。

<a id="camera"></a>
### 两版复用机位

```sh
node server/expression_frames.mjs before.vrm shots-before neutral
node server/expression_frames.mjs after.vrm shots-after blink happy --camera-from shots-before/frames.json
```

`neutral` 只拍原貌，适用于尚未制作表情的基准，包括省略 expressions 的 VRM。若指定了缺失的表情，命令会在写图前提示缺少哪一项。要对照两版动作，两次都列相同的预设。中性和满幅都有正面、左右 45° 和 80°。按 key、yaw、weight 配对，核对 VRM 和 PNG 摘要。每次使用新目录。

自动取景受形变影响，两版各自拍正面可能画幅不同。复用模式锁定世界坐标中的中心、正交跨度、缩放、画布、方向约定和灯光，记录来源 VRM 摘要与当前骨架。旧清单缺少机位信息或灯光不兼容时重拍基准。头骨、髋骨位置或轴向缩放变化时，命令和清单会列出 `cameraWarnings`，仍保留原机位画面。先看两版五官、耳根、轮廓和构图。有错位就另行核对，勿从错位推断改坏了脸。相机一致也不能证明脸型、姿态或视线一致。

### 标定和采样

先查看中性和目标原图。以各自中性鼻尖为原点，画面从左到右两瞳中心为一个单位。鼻尖和瞳孔输入原始像素，坐标向右、向下为正。不要用下巴、眼缝、眉毛或嘴角对齐。下例只是格式示例，请实测填写。

```json
{
  "preset":"blink",
  "frames":"projects/demo/work/shots/frames.json",
  "art":{"pupils":[[430,380],[590,380]],"nose":[510,446],"pose_nose":[510,447]},
  "model":{"pupils":[[380,470],[640,470]],"nose":[510,560],"pose_nose":[510,560]},
  "alignment_checked":true,
  "bands":{
    "right_liner":{"box":[-0.78,-0.50,-0.24,-0.08],"threshold":140,"columns":16,"skip":[0]},
    "left_liner":{"box":[0.24,-0.50,0.78,-0.08],"threshold":140},
    "lip":{"box":[-0.15,0.08,0.15,0.48],"threshold":50,"red":true}
  }
}
```

```sh
python3 -m server.cli expression-art compare --id "$id" --expected-revision "$rev" --spec blink.json --out projects/demo/work/compare-blink
```

- 如果四格改变了画幅，在 art 中加 `"anchors":[[x1,y1],[x2,y2]],"pose_anchors":[[u1,v1],[u2,v2]]`。选中性图和单格中相同的两处固定标志，如耳尖。仅做整体平移、旋转和等比缩放。不要用运动部位硬凑。定位不稳时把 alignment_checked 设为 false。鼻尖漂移超过中性瞳距的 3.5% 时暂停数值比较，核对标定。先排除机位、画幅和标注误差。原画可能随表情改变鼻尖高光或其他参照点。此时保留漂移与未测列，遵循本轮要求，照确认图和修注逐处看原帧。避免为对齐数值平移整脸或改画。看不清的关键项仍记未验证。
- 手工取景可把 frames 字段换成 vrm、sha256、camera、frame 和 neutral_frame，分别为模型路径、VRM 摘要、机位说明、表情与中性截帧路径。手工路径只能验证文件，须自行确认帧来源与权重。
- box 以中性瞳距为单位，左、上、右、下，Y 向下。每个区域按列测量，阈值为 255 减灰度，red 模式为红色减绿蓝平均。按实际对比度设置。眼窝线与眼线可分框。skip 是从 0 开始的遮挡列。默认单笔检测，多笔、截断或未命中标为未验证。仅测整个口腔外界时可设 outline 为 true，取上下最外缘，需复核是否混入牙齿或阴影。
- pair.png 为未标记并排图，overlay.png 为采样叠图。art.png、model.png 分显两侧采样。measurements.json 按列记录上下界、中心高度和投影厚度。高度以鼻尖为零向上为正，差值为模型减原图。逐眼看内外角、弧顶与收尾。眼线采样主要用于清晰闭眼。睁眼时虹膜、阴影、眼窝线和下睫毛可能混进同一列，直接看原图、斜侧与分层。有效列数只表示可读范围，不据此判断画错或反复调阈值。检查眉、眼窝线深浅、眼白、上唇走势、牙舌及脸颊。不能只看中点或均值。
- 对照差异要修后重拍。正面图没有提供深度，另看下唇侧影、眼球遮挡和嘴角接缝。明确冲突才附证据请用户取舍。

<a id="review"></a>
## 同版验收

用[验收记录](agent-review.md)的 self，正常交付使用 work 相对路径，返工用 scratch 相对路径。首看 evidence 只放无标记成品。自查另填以下字段。全量时六格各一项，局部与只读只列受影响项。旧项目明确的局部修补可用 local，附同版对照 PNG 和要求依据，无需 measurements。

```json
{
  "artComparison":{
    "blink":{
      "result":"match",
      "check":"两侧眼缝与鼻尖间距、眼尾和褶线已核对，另见侧面图。",
      "path":"compare-blink/pair.png",
      "measurements":"compare-blink/measurements.json",
      "manual":"第 0 列被发丝挡住，已另用分层图检查该侧。"
    }
  }
}
```

首次制作和全量重做缺图时第六页只提供补图任务，不生成正式验收计划。旧角色走同一入口。继续旧返工后使用新任务编号验收。

正式制作和表情返工的 `files` 必须包含 `exports/avatar_preview.vrm`，每项测量都要来自这份预览。即使另列旧稿，也不能用旧稿的测量代替。只读验收同时列出多份 VRM 时，每项 `artComparison` 需填 `role`，值与 `files` 中对应稿件的 `role` 一致。要对不同稿件的同一表情分别出结论，请分组验收。

- 独审版本包含各表情对应的稿件。仅补同一稿的说明不会改变版本。更换稿件或增减对照项后，重新运行 `self` 和 `status`。已有独审报告或待提交表单时，用 `recheck` 请原评审复验。核对 `expressionRoles` 中的表情与稿件，旧表单不能继续提交。仅更换对照对象不能把未改动模型的问题填成 `fixed`。
- 正式制作验收同时提交 `work/character_vrm_ready.blend` 和 `exports/avatar_preview.vrm`，替换任一文件都要重新自查。

多稿独审（正式或只读）时在每项 `technical` 或 `art` 发现填对应送验 VRM 的 `role`。只改 Blend、旁稿、说明或对照对象不能标为 `fixed`。每次提交 `open` 时更新下次复验的比对版本。

仅供历史对照的 VRM 可在 `files` 中写成 `{"role":"before","path":"work/before.vrm","referenceOnly":true}`。文件随证据一起核对摘要，不能用它提交测量、登记待修项或替代送验稿。首轮自查后不可互换用途。正式交付预览始终是送验稿。

自查的结构和联动问题写进 `structureIssues` 字符串数组，关键缺证写进 `criticalGaps`。补交时省略 `structureIssues` 会沿用上次的问题。要撤下某项，在新列表保留其余问题，再用 `structureFollowUp` 按原文逐项说明。

```json
{
  "structureIssues": [],
  "structureFollowUp": [
    {"issue":"满幅笑嘴角断层","result":"fixed","check":"新预览正面及两侧 45° 复查，过渡和峰值均连续。"}
  ]
}
```

`fixed` 要求对应的送验 VRM 已变化。补证排除误报填 `cleared` 并写明复核依据。只读多稿还需在每条复核记录中指明 `role`。撤项后已有独审须由原评审 `recheck`。同版复验期间仍显示未解决项，换版后 `previousOpen` 只列上版待复核编号，不直接判定新版仍有这些问题。

每个照图项分别记录判断和证据。

- 若 `aligned=false`，数值比较继续暂停。看清局部后可按上例附 pair 和 measurements，在同一项加 `"frames":["shots/happy.png","shots/neutral.png"]`，按满幅、中性顺序原样保存 compare 读入的两张 PNG。在 `manual` 写定位疑点、用哪些局部交叉核对、看到了什么。每次显式填写 `frames` 都需附上同版 pair 和 measurements。工具在自查和后续验收时核对两张摘要，包括 `different` 和 `unverified`。看图结论不会修改原测量。
- `different` 表示看清了差异，附 PNG 和具体差异。未附图的差异保留并提示补证。`unverified` 表示仍看不清。两者都不能当作吻合。
- `self`、`submit` 和同版 `status` 的 `expressionReview` 分列结构联动（structure）、逐项目标（targets）、独审差异（artIssues）、缺证（gaps）与待审状态（pending）。targets 中 maker 为自查结论，differences 指向独审问题编号，evidence 区分采样加看图、看图复核、证据不足。sampling 保留标定或采样状态。delivery 指示先修复、补证、等待独审、处理差异或核对完成。换版后以 stale 为准，旧记录的未分项缺口须重新自查。

只有实际吻合才填 match。未测列需 manual 说明原图补验依据。仍有偏差或关键项看不清时填 different 或 unverified，加 check 记录证据，保留副本继续复核。证据与目标、导出 VRM 需匹配，变化后重新自查。不要只改 JSON 使之通过。

独立评审首看只核结构。first 封存后再给原图与修注。按[表情独审](expression-review.md)填写文字版 artComparison，核对结构、运动与图上实际差异，不提交风格建议。工具能核文件一致性，不能代替对画面的判断。验收不自动接回。

## 换角色验证

保留首稿、Agent 自行修正、创作者指出的差异与最终稿。另选未参与设计的脸型与妆容，给新会话正常任务包，比较用户重复解释原画的次数、结构错误和返工轮数。工具回归与新角色制作结果分开记录。
