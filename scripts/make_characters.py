"""从 _raw_art/qingzhi_cutout.png 生成唯一的内置立绘 assets/art/characters/qingzhi.png 和 characters.json。
原图由本机 ComfyUI（waiIllustriousSDXL_v170.safetensors）文生图生成，经白底抠图与底部渐隐处理。
用法：python scripts/make_characters.py
"""
import json
import os

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "_raw_art", "qingzhi_cutout.png")
OUT_DIR = os.path.join(ROOT, "assets", "art", "characters")
OUT_H = 1000
FACE_OVERRIDE = (10.74, 0.6, 68.68)      # x / W、y / H、正方形边长 / W（百分比）


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    im = Image.open(SRC).convert("RGBA")
    im = im.crop(im.split()[3].getbbox())
    im = im.resize((round(im.width * OUT_H / im.height), OUT_H), Image.Resampling.LANCZOS)
    out_file = "qingzhi.png"
    im.save(os.path.join(OUT_DIR, out_file), "PNG", optimize=True)

    fx, fy, fw = FACE_OVERRIDE
    side = round(im.width * fw / 100)
    x = max(0, min(round(im.width * fx / 100), im.width - side))
    y = max(0, min(round(im.height * fy / 100), im.height - side))
    face = [x, y, side, side]
    manifest = {"key": "qingzhi", "name": "青栀", "file": out_file, "face": face}
    credit = {
        "key": "qingzhi",
        "title": "青栀（终末地画风参考 · 绿色女仆半身像）",
        "author": "本机 ComfyUI 本地 AI 生成（waiIllustriousSDXL_v170.safetensors）",
        "license": "本地模型生成素材（随项目内使用）",
        "license_url": "",
        "source_url": "local:ComfyUI",
        "modifications": "896x1152 生成（seed=88420，28 步，CFG 5.5，euler_ancestral / normal），白底抠图、边缘平滑与底部渐隐，统一缩放至 1000px 高。",
    }
    with open(os.path.join(OUT_DIR, "characters.json"), "w", encoding="utf-8") as f:
        json.dump({"characters": [manifest], "credits": [credit]}, f, ensure_ascii=False, indent=1)
    print("built", out_file, im.size, "face", face)


if __name__ == "__main__":
    main()
