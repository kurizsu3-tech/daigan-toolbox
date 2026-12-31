# 素材来源与说明

| 素材 | 来源 | 说明 / 协议 | 用途 |
|---|---|---|---|
| `art/characters/qingzhi.png`（青栀） | 本机 ComfyUI 本地生成（`waiIllustriousSDXL_v170.safetensors`，896×1152，seed=88420，28 步，CFG 5.5，`euler_ancestral` / `normal`） | 本机模型生成素材，仅供本项目内使用；提示词参考《明日方舟：终末地》的现代制服与半厚涂插画风格，鼠尾草绿/白配色女仆半身像，双手背在身后不露手 | 唯一内置默认立绘与悬浮窗默认头像 |
| `art/backgrounds/meadow.jpg`（晨光绿意背景） | 为本项目 AI 生成（Pollinations 图像接口 https://pollinations.ai/ ），后做画幅裁切、亮度与柔化处理 | 随项目免费使用 | 默认主窗口可替换背景预设 |
| `icons/*.png` | Microsoft Fluent Emoji（3D 风格）https://github.com/microsoft/fluentui-emoji | MIT（`icons/ui/` 下白色按钮图标为代码绘制） | 按钮、步骤、状态小图标，任务图标 |
| `fonts/SmileySans-Oblique.ttf` | 得意黑 Smiley Sans https://github.com/atelier-anchor/smiley-sans | SIL Open Font License 1.1 | 展示字体 |

立绘处理：生成原图（保留在 `_raw_art/qingzhi_ai_raw.png`）经白底边界泛洪抠图、边缘平滑与底部渐隐，裁剪透明边后缩放到 1000px 高，写入 `assets/art/characters/qingzhi.png`。`characters.json` 中的 `face` 区域用于裁出悬浮窗圆形头像。项目只内置这一个角色；可通过 `python scripts/make_characters.py` 从 `_raw_art/qingzhi_cutout.png` 重新生成。

界面装饰（圆角卡片、胶囊导航、光晕、进度条、立绘微粒动效等）全部由代码实时绘制；整体为清新绿色日系风格。

自定义立绘：「设置 → 外观 → 角色立绘 → 自定义图片…」选透明底 PNG / WebP，立绘与悬浮窗头像会同步使用。自定义背景：同一页「背景 → 选择图片…」，图片会复制到 `%APPDATA%\代肝工具箱\backgrounds\`，可实时预览遮罩和模糊效果，重启后保留。自定义素材的版权由使用者自行确认。
