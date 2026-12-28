<!-- SPDX-License-Identifier: Apache-2.0 -->

# 发布时优化 VRM 贴图

在第七页选择「署名与许可 → VRM 贴图压缩」。先试压查看大小和局部画质。满意后填写并检查署名、许可，再执行正式导出。试压只需要已有的阶段 5 或 6 预览和本地 Blender。

| 模式 | 默认处理 |
| --- | --- |
| 原始品质 | 保留本次 Blender 导出的 VRM 字节 |
| 无损优化（Studio 推荐） | 合并逐字节相同的图片载荷，尝试重新压缩 PNG 的 IDAT 数据，保持解压后内容不变 |
| 品质优先 | 在无损优化基础上将头发长边限制在 4096，上身、下身和独立饰品限制在 2048。保留头部和未识别部位。不将 PNG 转成 JPEG |
| 轻量优先 | 头发长边上限 2048，上身、下身和独立饰品 1024，尝试 JPEG 90。保留头部和未识别部位 |
| 自定义 | 分别指定头部、头发、上身、下身、独立饰品和其他部位的长边上限及 JPEG 质量 |

## 选择与复核

- 先看上半身，再放大刘海、眼线、衣领纹样和袖口等局部。轻量档近看可能出现边缘变软或色块。可退回品质档，或只提高相关部位的分辨率。画质对照使用静态 glTF 材质，正式版还要在目标 VRM 宿主检查实际着色和动作。
- 按项目材质名前缀识别纹理组。共用贴图或完全相同的图片按各引用中最保守的尺寸与编码要求处理。头发图集内的配饰随头发处理。独立饰品指独立的 accessories 纹理组。
- 仅允许基础色、MToon 阴影色和自发光颜色贴图缩放或转码。透明材质、非 8 位 RGB 的 PNG、含透明信息的 PNG、按名称识别的眼部、法线及其他数据贴图仅参与无损优化。头像保持原始内容。名称无法识别的眼部或与脸部合并的图集请保留整个部位的原图。
- 不放大贴图。原格式下 JPEG 缩小时需要重新编码，质量设为 95。单张变大时沿用较小原图，整个 VRM 无收益时沿用原文件。大小统计指 VRM 文件长度，无法据此推断显存节省。
- 默认读取阶段预览 avatar_preview.vrm 或其登记副本。若已[选择整身候选](avatar-reduction.md#选择本次发布)，试压读取该稿配对的高清 VRM。工作区、来源摘要、高清预览内容和完整压缩参数共同决定 work/texture-preview-*.vrm 的文件名。同一组合再次试压会更新对应缓存，不改工程版本。旧版按档位保存的试压需重新生成。对照链接绑定版本和两份文件的内容摘要。正式导出重新从当前待发布场景生成，包含正式头像和元信息，大小可与试压不同。
- 同版本 avatar.blend 保留内嵌的高清图。只有 avatar.vrm 应用压缩，因此完整 ZIP 的节省比例通常较小。压缩选项和逐图结果记录在 release_check.json 与 release_manifest.json 的 texture_compression 中，正式文件按处理后的内容计算大小和 SHA-256。

## 自动化

CLI 可在原有 export-release 命令上追加 `--texture-compression '{"mode":"quality"}'`。也可直接在 --meta-file 指定的元信息 JSON 或 HTTP 的 export-release 请求顶层添加 texture_compression。单独参数优先。旧调用省略此字段时保留原始品质。字段不进入 VRM 署名或许可。

以下自定义配置保留头部和其余未列部位，头发只限尺寸，上身与下身分别设置质量。

```json
{
  "texture_compression": {
    "mode": "custom",
    "regions": {
      "hair": {"max_size": 2048},
      "upper_body": {"max_size": 2048, "jpeg_quality": 95},
      "lower_body": {"max_size": 1024, "jpeg_quality": 85}
    }
  }
}
```

mode 可用 original、lossless、quality、compact、custom。仅 custom 允许 regions，键为 head、hair、upper_body、lower_body、accessories、other。max_size 允许 0、512、1024、2048、4096，jpeg_quality 允许 0 或 75 到 100 的整数。省略或 0 表示该项沿用原尺寸或格式。

本地试压使用 `POST /api/projects/<id>/release-textures`，传入当前 expected_revision、action 为 preview 和上述 texture_compression（原始品质无需试压）。返回的 static_comparison.url 在当前 Studio 打开。复查时传入当前 expected_revision、action 为 inspect 和相同的 texture_compression。内置档也可只传 profile 模式名。选稿时试压、复查、影响预览的 options 和正式导出都要带相同的 geometry 工作区 ID。参数变化后请重新试压。
