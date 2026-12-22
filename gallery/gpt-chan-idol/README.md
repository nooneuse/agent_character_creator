# GPT 酱 · 打歌服

**rorospica**　·　参考 zipzippipe　·　v1.0.0

![打歌服成品的正面、侧面与背面](showcase.png)

正面可以看清星形胸饰、金边裙摆和双马尾。转到侧后方，能看到装配在背部的龙翼和从蝴蝶结下方伸出的龙尾。两翼各用一条物理链，尾巴由四段关节带动。

[查看角色授权](#角色授权) · [VRM 1.0 模型](avatar.vrm) · [内嵌头像](thumbnail.png) · [校验结果](release_check.json) · [文件摘要](release_manifest.json)

## 表情与视线

![展廊 VRM 实机渲染的原貌、五种情绪、三种眨眼、五个元音和四向视线](expressions.png)

从左到右，第一行对比原貌和五种情绪。第二行展示双眼眨眼、左右单眼眨眼和前三个元音。第三行展示另两个元音与四向视线。左右均以角色自身为准。

## 设计参考

![制作时使用的角色三视图](concept_three_view.png)

## 模型信息

| 项目 | 展廊版 |
| --- | --- |
| 人形骨骼 | 52 根 |
| 表情绑定 | 13 组基础表情，另有 4 组视线 |
| SpringBone | 15 条物理链，9 个碰撞体 |
| 材质 | 20 个，其中 16 个使用 MToon |
| 文件 | 91,250,388 字节，约 87.0 MiB |

展廊副本将四份重复的贴图数据改为共享存储，保留正式版的图像原始字节、几何、绑定、物理和授权信息。校验清单中的 `artifacts` 对应展廊文件，`source_vrm` 记录原始导出文件的大小和 SHA-256。展廊不包含 Blender 工程和完整发布包。

## 角色授权

角色模型、贴图与预览图遵循模型中嵌入的 VRM Meta 条款。请在使用前核对[完整元数据](release_check.json)。

| 字段 | 模型内设定 |
| --- | --- |
| 名称与版本 | GPT酱（打歌服） · 1.0.0 |
| 作者与参考 | rorospica · zipzippipe |
| 化身使用范围 | `onlySeparatelyLicensedPerson`，仅限获单独授权者 |
| 商业使用 | `personalNonProfit`，仅限个人非营利用途 |
| 署名 | `required`，必须署名 |
| 原模型再分发 | `allowRedistribution = false` |
| 修改 | `allowModificationRedistribution` |
| 许可链接 | [VRM 1.0](https://vrm.dev/licenses/1.0/) · [补充许可 CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |

[返回作品展廊](../README.md)
