# 素材来源与协议

| 素材 | 来源 | 协议 | 用途 |
|---|---|---|---|
| `icons/*.png` | Microsoft Fluent Emoji（3D 风格）https://github.com/microsoft/fluentui-emoji | MIT | 按钮、步骤、状态、导航小图标，任务图标 |
| `fonts/SmileySans-Oblique.ttf` | 得意黑 Smiley Sans https://github.com/atelier-anchor/smiley-sans | SIL Open Font License 1.1 | 标题等展示字体 |
| `art/characters/codel.png` | “Codel Visual Novel Sprite”，作者 **LisadiKaprio**，https://opengameart.org/content/codel-visual-novel-sprite | **[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)** | 主窗口侧栏立绘、悬浮窗头像 |
| `art/characters/kuudere.png` | “Kuudere Visual novel Sprite”，作者 **LisadiKaprio**，https://opengameart.org/content/kuudere-visual-novel-sprite | **[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)** | 主窗口侧栏立绘、悬浮窗头像 |
| `art/characters/hachi.png` | “Anime Girl：Hachi”，作者 **HachiStudio**，https://opengameart.org/content/anime-girl%EF%BC%9Ahachi | **[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)**（作品页同时标注 CC0 / CC-BY 3.0，这里按 CC BY 4.0 署名） | 主窗口侧栏立绘、悬浮窗头像 |
| `art/characters/monstergirl.png` | “Monster Girl”，作者 **HachiStudio**，https://opengameart.org/content/monster-girl | **[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)** | 主窗口侧栏立绘、悬浮窗头像 |

立绘的修改：从 OpenGameArt 下载原作者公开的 PNG，裁剪透明边、统一缩放到 1000px 高，程序里再按 `characters.json` 中的人工校对 `face` 区域裁出圆形头像。CC BY 4.0 的素材保留作者、标题、来源链接和协议链接；本文件与 `assets/art/characters/characters.json` 中的 `credits` 即署名信息。

界面装饰（切角面板、斜纹警示条、点阵网格、进度条、渐变条等）全部由代码绘制，不依赖外部图片素材；视觉风格为原创的米白 / 黑炭 / 亮黄科幻工业风 UI。

想换立绘：设置 → 立绘 → 「自定义图片…」选一张透明背景的 PNG，立即生效，不用重新打包。自定义图片的版权由使用者自行确认。
