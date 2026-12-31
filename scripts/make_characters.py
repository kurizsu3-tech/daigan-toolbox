"""把 _raw_art/ 里的免费立绘原图处理成程序用的素材：
  assets/art/characters/<key>.png   统一缩到 1000px 高
  assets/art/characters/characters.json   key / 名字 / 文件 / 人脸区域（头像用）/ 出处与协议

现在的 4 个角色全部来自 OpenGameArt，协议是 CC0 或 CC-BY 4.0（见 CREDITS）：
  codel       Codel Visual Novel Sprite        LisadiKaprio   CC-BY 4.0
  kuudere     Kuudere Visual novel Sprite      LisadiKaprio   CC-BY 4.0
  hachi       Anime Girl：Hachi                HachiStudio    CC-BY 4.0
  monstergirl Monster Girl                     HachiStudio    CC0 1.0

原图下载地址在 CHARACTERS 的 source_url 里，放到 _raw_art/ 后用下面的命令重新生成：
    python scripts/make_characters.py
人脸区域优先用手工校对过的 FACE_OVERRIDE（原图裁切后宽高的百分比）。
"""
import json
import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "_raw_art")
OUT = os.path.join(ROOT, "assets", "art", "characters")
OUT_H = 1000

CHARACTERS = [
    {
        "key": "codel", "name": "Codel", "file": "codel.png", "source": "codel.png",
        "title": "Codel Visual Novel Sprite", "author": "LisadiKaprio",
        "license": "CC BY 4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "source_url": "https://opengameart.org/content/codel-visual-novel-sprite",
    },
    {
        "key": "kuudere", "name": "Kuudere", "file": "kuudere.png", "source": "kuudere.png",
        "title": "Kuudere Visual novel Sprite", "author": "LisadiKaprio",
        "license": "CC BY 4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "source_url": "https://opengameart.org/content/kuudere-visual-novel-sprite",
    },
    {
        "key": "hachi", "name": "Hachi", "file": "hachi.png", "source": "hachi.png",
        "title": "Anime Girl：Hachi", "author": "HachiStudio",
        "license": "CC BY 4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "source_url": "https://opengameart.org/content/anime-girl%EF%BC%9Ahachi",
    },
    {
        "key": "monstergirl", "name": "Monster Girl", "file": "monstergirl.png", "source": "monstergirl.png",
        "title": "Monster Girl", "author": "HachiStudio",
        "license": "CC0 1.0", "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "source_url": "https://opengameart.org/content/monster-girl",
    },
]
MODIFICATION = "裁剪透明边、统一缩放至 1000px 高；程序里再按 face 区域裁圆形头像。"
# key -> (x, y, w) 占裁切后图片宽 / 宽 / 宽 的百分比（正方形）
FACE_OVERRIDE = {
    "codel": (27.0, 4.5, 56.0),
    "kuudere": (18.0, 6.5, 66.0),
    "hachi": (36.0, 5.5, 26.0),
    "monstergirl": (5.0, 15.5, 61.0),
}


def is_skin(r, g, b, a):
    if a < 200:
        return False
    return r > 140 and 0.48 < g / max(1, r) < 0.93 and 0.38 < b / max(1, r) < 0.86 and (r - b) > 22


def find_face(im):
    """没有人工校对时：在上半身找肤色最密集的一块，返回人脸方形（im 像素坐标）。"""
    small = im.copy()
    small.thumbnail((420, 420))
    w, h = small.size
    px = small.load()
    mask = [[1 if is_skin(*px[x, y][:4]) else 0 for x in range(w)] for y in range(h)]
    acc = [[0] * (w + 1) for _ in range(h + 1)]
    for y in range(h):
        row, prev = mask[y], acc[y]
        cur = acc[y + 1]
        s = 0
        for x in range(w):
            s += row[x]
            cur[x + 1] = prev[x + 1] + s

    def rect_sum(x0, y0, x1, y1):
        return acc[y1][x1] - acc[y0][x1] - acc[y1][x0] + acc[y0][x0]

    win_w, win_h = max(8, w // 14), max(8, h // 16)
    best, bx, by = -1, w // 2, h // 6
    for y0 in range(0, int(h * 0.6) - win_h, 2):
        for x0 in range(0, w - win_w, 2):
            s = rect_sum(x0, y0, x0 + win_w, y0 + win_h)
            if s > best:
                best, bx, by = s, x0, y0
    side = int(win_w * 2.6)
    cx, cy = bx + win_w // 2, by + win_h // 2 - win_h // 3
    k = im.width / w
    side_full = int(side * k)
    return (int(cx * k) - side_full // 2, int(cy * k) - side_full // 2, side_full, side_full)


def main():
    os.makedirs(OUT, exist_ok=True)
    manifest, credits, tiles = [], [], []
    for meta in CHARACTERS:
        key, name = meta["key"], meta["name"]
        src = os.path.join(RAW, meta["source"])
        if not os.path.exists(src):
            print("missing", src, file=sys.stderr)
            continue
        im = Image.open(src).convert("RGBA")
        bbox = im.split()[3].getbbox()
        im = im.crop(bbox)
        k = OUT_H / im.height
        im = im.resize((round(im.width * k), OUT_H), Image.LANCZOS)
        out = os.path.join(OUT, meta["file"])
        im.save(out, "PNG", optimize=True)
        if key in FACE_OVERRIDE:
            fx, fy, fw = FACE_OVERRIDE[key]
            side = round(im.width * fw / 100)
            face = [round(im.width * fx / 100), round(im.height * fy / 100), side, side]
        else:
            face = list(find_face(im))
            face[2] = face[3] = face[2]
        x, y, s, _ = face
        x, y = max(0, min(x, im.width - s)), max(0, min(y, im.height - s))
        face = [x, y, s, s]
        manifest.append({"key": key, "name": name, "file": meta["file"], "face": face})
        credits.append({k: meta[k] for k in ("key", "title", "author", "license", "license_url", "source_url")}
                       | {"modifications": MODIFICATION})
        tiles.append((name, im.crop((face[0], face[1], face[0] + face[2], face[1] + face[3])).resize((160, 160), Image.LANCZOS),
                      im.crop((0, 0, im.width, int(im.height * 0.5)))))
        print(key, im.size, "face", face, f"{os.path.getsize(out) // 1024} KB")
    with open(os.path.join(OUT, "characters.json"), "w", encoding="utf-8") as f:
        json.dump({"characters": manifest, "credits": credits}, f, ensure_ascii=False, indent=1)
    # 校对图：上半身 + 裁出的脸
    check = os.path.join(ROOT, "preview", "characters_check.jpg")
    os.makedirs(os.path.dirname(check), exist_ok=True)
    col_w = max(t[2].width for t in tiles)
    rows = (len(tiles) + 2) // 3
    sheet = Image.new("RGB", (col_w * 3 + 40, (tiles[0][2].height + 170) * rows + 30), (205, 208, 215))
    d = ImageDraw.Draw(sheet)
    for i, (name, face, upper) in enumerate(tiles):
        x = 10 + (i % 3) * (col_w + 10)
        y = 10 + (i // 3) * (upper.height + 170)
        sheet.paste(upper, (x, y), upper)
        sheet.paste(face, (x + col_w - 170, y + upper.height + 5), face)
        d.text((x + 4, y + upper.height + 8), name, fill=(0, 0, 0))
    sheet.save(check, quality=85)
    print("check sheet:", check)


if __name__ == "__main__":
    main()
