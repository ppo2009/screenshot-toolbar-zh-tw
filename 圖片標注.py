"""截圖編輯畫面的畫圖（從 截圖.pyw 拆出來，2026-11-14）：畫筆、方框、箭頭、文字、馬賽克、修圖，
以及 AI 回的編輯動作怎麼套到圖上。只處理圖片，不碰畫面。"""
import math
import os
import re

import claude_ai
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps


FONT_FILE = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "msjh.ttc")  # 微軟正黑體


def load_font(size):
    try:
        return ImageFont.truetype(FONT_FILE, size)
    except OSError:
        return ImageFont.load_default(size)


MIN_OP_SIZE = 4  # 編輯視窗拉方框、馬賽克的最小寬高（圖像像素）


def text_op_bbox(op):
    """文字標注實際畫出來的範圍（跟 render_ops 同字型、同描邊）。
    以前固定當成「字級 × 12」寬，短字旁邊一大片空白都算點到文字，旁邊的方框點不到（踩坑 35）"""
    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    l, t, r, b = measure.textbbox(op["pos"], op["text"] or " ", font=load_font(op["size"]), stroke_width=2)
    return (l, t, r, b)


def arrow_head(x0, y0, x1, y1, width):
    """箭頭尖端的三角形三個頂點"""
    length = max(16, width * 4)
    ang = math.atan2(y1 - y0, x1 - x0)
    left = (x1 - length * math.cos(ang - 0.45), y1 - length * math.sin(ang - 0.45))
    right = (x1 - length * math.cos(ang + 0.45), y1 - length * math.sin(ang + 0.45))
    return [(x1, y1), left, right]


def _dist_to_segment(px, py, ax, ay, bx, by):
    """點到線段的最短距離"""
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


STEP_RADIUS = {3: 16, 6: 24, 12: 36}  # 編號圓圈半徑（圖像像素），跟著細、中、粗
MIN_STEP_RADIUS = 8


def step_op_bbox(op):
    """編號圓圈的範圍（pos 是圓心）"""
    x, y = op["pos"]
    r = op["r"]
    return (x - r, y - r, x + r, y + r)


def next_step_number(ops):
    """下一個編號：接著現有最大的往下編，刪掉中間的也不會撞號"""
    return max((op["n"] for op in ops if op["kind"] == "step"), default=0) + 1


def _draw_step(d, op):
    """實心圓圈＋置中數字；深色圓配白字、淺色圓配黑字，外圈用反差色描邊，放在什麼底色上都看得清楚"""
    c, r = op["color"], op["r"]
    dark = sum(int(c[i:i + 2], 16) for i in (1, 3, 5)) < 384
    ink = "#FFFFFF" if dark else "#000000"
    d.ellipse(step_op_bbox(op), fill=c, outline=ink, width=max(2, round(r / 10)))
    d.text(op["pos"], str(op["n"]), fill=ink, font=load_font(step_font_size(op)), anchor="mm")


def step_font_size(op):
    """一位數字大一點；兩位數起照位數縮小，總寬跟兩位數差不多，三位數也不會壓到外圈（審查 2026-11-24）"""
    digits = len(str(op["n"]))
    return round(op["r"] * (1.2 if digits == 1 else 1.9 / digits))


MOSAIC_BLOCK = 12
MOSAIC_BRUSH = 6  # 馬賽克筆的粗細＝線寬 × 這個倍數（細 18、中 36、粗 72 像素），才蓋得住一行字


def stroke_width(op):
    """筆畫實際畫出來多粗；選取、外框都要用這個算，不是用原本的線寬"""
    return op["width"] * {"marker": 3, "mosaic_pen": MOSAIC_BRUSH}.get(op["kind"], 1)


def move_corner(line, dx, dy, west, north):
    """拉箭頭外框的一個角：移動靠近那一角的端點，最多拉到對面旁邊，不會翻過去。
    水平或垂直的線，兩端在那個方向一樣，就跟著另一個方向決定是哪一端"""
    x0, y0, x1, y1 = line
    first_x = None if x0 == x1 else (x0 < x1) == west
    first_y = None if y0 == y1 else (y0 < y1) == north
    if first_x is None:
        first_x = first_y
    if first_y is None:
        first_y = first_x

    def move(a, b, delta, low, first):
        gap = 1 if a != b else 0
        end, other = (a, b) if first else (b, a)
        end = min(end + delta, other - gap) if low else max(end + delta, other + gap)
        return (end, other) if first else (other, end)
    x0, x1 = move(x0, x1, dx, west, first_x)
    y0, y1 = move(y0, y1, dy, north, first_y)
    return x0, y0, x1, y1


def paint_mosaic(img, points, width):
    """馬賽克筆：像畫筆一樣塗過哪裡，哪裡就變馬賽克（董事長 2026-11-04）"""
    brush = width * MOSAIC_BRUSH
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    left, top = max(0, int(min(xs)) - brush), max(0, int(min(ys)) - brush)
    right, bottom = min(img.width, int(max(xs)) + brush + 1), min(img.height, int(max(ys)) + brush + 1)
    if right - left < 2 or bottom - top < 2:
        return
    region = img.crop((left, top, right, bottom))
    small = region.resize((max(1, region.width // MOSAIC_BLOCK), max(1, region.height // MOSAIC_BLOCK)), Image.BILINEAR)
    blurred = small.resize(region.size, Image.NEAREST)
    mask = Image.new("L", region.size, 0)
    draw = ImageDraw.Draw(mask)
    local = [(x - left, y - top) for x, y in points]
    if len(local) > 1:
        draw.line(local, fill=255, width=brush, joint="curve")
    r = brush / 2
    for x, y in (local[0], local[-1]):  # 頭尾畫圓，點一下也有效果
        draw.ellipse((x - r, y - r, x + r, y + r), fill=255)
    img.paste(blurred, (left, top), mask)


def render_ops(base, ops):
    """把所有編輯動作依序畫到原圖的複本上（座標都是原圖像素）"""
    img = base.copy()
    for op in ops:
        kind = op["kind"]
        if kind == "mosaic_pen":
            paint_mosaic(img, op["points"], op.get("width", 6))
        elif kind == "mosaic":  # AI 遮敏感資訊用的方塊馬賽克
            x0, y0, x1, y1 = (round(value) for value in op["box"])
            x0, y0 = max(0, x0), max(0, y0)
            x1, y1 = min(img.width, x1), min(img.height, y1)
            if x1 - x0 < 2 or y1 - y0 < 2:
                continue
            region = img.crop((x0, y0, x1, y1))
            block = 12
            small = region.resize((max(1, (x1 - x0) // block), max(1, (y1 - y0) // block)), Image.BILINEAR)
            img.paste(small.resize(region.size, Image.NEAREST), (x0, y0))
        elif kind == "marker":  # 螢光筆：半透明的粗線
            layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
            rgb = tuple(int(op["color"][i:i + 2], 16) for i in (1, 3, 5))
            d, pts = ImageDraw.Draw(layer), op["points"]
            if len(set(pts)) == 1:  # 只點一下：畫線畫不出東西，改畫一個圓點
                (x, y), r = pts[0], stroke_width(op) / 2
                d.ellipse((x - r, y - r, x + r, y + r), fill=rgb + (110,))
            else:
                d.line(pts, fill=rgb + (110,), width=stroke_width(op), joint="curve")
            img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
        elif kind == "step":
            _draw_step(ImageDraw.Draw(img), op)
        else:
            d = ImageDraw.Draw(img)
            c, w = op["color"], op.get("width", 1)  # 文字沒有線寬
            if kind == "pen":
                pts = op["points"]
                if len(pts) == 1:
                    pts = pts * 2
                d.line(pts, fill=c, width=w, joint="curve")
                r = w / 2  # 線頭補圓點，筆畫才不會有缺角
                for x, y in (pts[0], pts[-1]):
                    d.ellipse((x - r, y - r, x + r, y + r), fill=c)
            elif kind == "rect":
                x0, y0, x1, y1 = op["box"]
                d.rectangle((x0, y0, x1, y1), outline=c, width=w)
            elif kind == "arrow":
                x0, y0, x1, y1 = op["line"]
                d.line((x0, y0, x1, y1), fill=c, width=w)
                d.polygon(arrow_head(x0, y0, x1, y1, w), fill=c)
            elif kind == "text":
                dark = sum(int(c[i:i + 2], 16) for i in (1, 3, 5)) < 384
                d.text(op["pos"], op["text"], fill=c, font=load_font(op["size"]),
                       stroke_width=2, stroke_fill="#FFFFFF" if dark else "#000000")
    return img


def scale_ai_ops(ops, k):
    """AI 看的是縮小圖，把它回的座標、線寬、字級放大 k 倍換回原圖尺寸"""
    out = []
    for op in ops:
        op = dict(op)
        for key in ("pos", "box", "line"):
            if op.get(key) is not None:
                op[key] = tuple(v * k for v in op[key])
        if op["kind"] in ("rect", "arrow", "mosaic"):
            op["width"] = max(1, round(op["width"] * k))
        if op["kind"] == "text":
            op["size"] = max(10, round(op["size"] * k))
        if op["kind"] == "blur":
            op["radius"] = op["radius"] * k
        out.append(op)
    return out


def apply_adjust(base, ops, adj):
    """修圖動作，回傳 (新底圖, 新標注)；裁切／旋轉／翻轉會改變座標，先把標注燒進底圖"""
    kind = adj["kind"]
    if kind in ("crop", "rotate", "flip"):
        img = render_ops(base, ops)
        if kind == "crop":
            x0, y0, x1, y1 = (round(v) for v in adj["box"])
            img = img.crop((max(0, x0), max(0, y0), min(img.width, x1), min(img.height, y1)))
        elif kind == "rotate":
            img = img.rotate(-adj["angle"], expand=True)
        else:
            img = ImageOps.mirror(img) if adj["dir"] == "h" else ImageOps.flip(img)
        return img, []
    if kind == "blur":
        img = base.copy()
        b = adj.get("box")
        if b:
            x0, y0, x1, y1 = (round(v) for v in b)
            x0, y0, x1, y1 = max(0, x0), max(0, y0), min(img.width, x1), min(img.height, y1)
            if x1 - x0 >= 2 and y1 - y0 >= 2:
                region = img.crop((x0, y0, x1, y1)).filter(ImageFilter.GaussianBlur(adj["radius"]))
                img.paste(region, (x0, y0))
        else:
            img = img.filter(ImageFilter.GaussianBlur(adj["radius"]))
        return img, list(ops)
    enhancer = {"brightness": ImageEnhance.Brightness, "contrast": ImageEnhance.Contrast,
                "saturation": ImageEnhance.Color, "sharpen": ImageEnhance.Sharpness}[kind]
    return enhancer(base).enhance(adj["factor"]), list(ops)


# 常用修圖指令本機直接處理；順序有意義：先比對較長、較特定的說法
# 「好亮／很暗／超亮」是在描述狀態（嫌太亮或太暗），方向不明，不比對、留給 AI 判斷
_QUICK_RULES = [
    (r"(逆時針|順時針|向左|向右|往左|往右|左|右)?旋?轉180度?|倒過來|顛倒", {"kind": "rotate", "angle": 180}),
    (r"暗很多|暗一大截|大幅(調|變)?暗", {"kind": "brightness", "factor": 0.55}),
    (r"亮很多|亮一大截|大幅(調|變)?亮", {"kind": "brightness", "factor": 1.6}),
    (r"太暗", {"kind": "brightness", "factor": 1.3}),
    (r"太亮", {"kind": "brightness", "factor": 0.75}),
    (r"(調|變|弄|加|提)?亮", {"kind": "brightness", "factor": 1.3}),
    (r"(調|變|弄|降)?暗", {"kind": "brightness", "factor": 0.75}),
    (r"(轉成|變成|改成|轉|變|改)?(黑白|灰階|去色)", {"kind": "saturation", "factor": 0.0}),
    (r"(逆時針|向左|往左|左)旋?轉(90度?)?", {"kind": "rotate", "angle": 270}),
    (r"(順時針|向右|往右|右)旋?轉(90度?)?", {"kind": "rotate", "angle": 90}),
    (r"旋轉(90度?)?", {"kind": "rotate", "angle": 90}),
]
_QUICK_FILLER = re.compile(r"幫我|請|麻煩|把|將|給我|這張|整張|圖片|照片|畫面|圖|一點|一些|一下|點|些|再|然後|"
                           r"並且|並|和|跟|還有|也|要|了|啦|吧|喔|[，,、。.！!～~\s]")


def quick_edit_actions(instruction):
    """整句只有調亮／調暗／黑白／旋轉時回傳動作清單；有任何其他內容就回傳 None，交給 AI"""
    rest, actions = instruction, []
    for pattern, action in _QUICK_RULES:
        rest, n = re.subn(pattern, " ", rest)
        if n and action not in actions:  # 「太亮了，暗一點」是同一件事，只調一次
            actions.append(dict(action))
    if not actions or _QUICK_FILLER.sub("", rest):
        return None
    return actions


def apply_ai_actions(base, ops, actions):
    """套用 AI 回的動作，回傳 (新底圖, 新標注)。座標都以原圖為準，所以先做不動座標的，再裁切，最後旋轉翻轉"""
    ops = list(ops) + [a for a in actions if a["kind"] in claude_ai.ANNOTATE_KINDS]
    order = {"crop": 1, "rotate": 2, "flip": 2}
    adjusts = sorted((a for a in actions if a["kind"] in claude_ai.ADJUST_KINDS),
                     key=lambda a: order.get(a["kind"], 0))
    for a in adjusts:
        base, ops = apply_adjust(base, ops, a)
    return base, ops
