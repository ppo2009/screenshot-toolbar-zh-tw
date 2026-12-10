"""框選範圍的計算（從 截圖.pyw 拆出來，2026-11-14）：點到框的哪裡、拖控制點改大小、框內拖出紅框、工具排位置。
只算座標，不碰畫面，方便測試。"""


HANDLE_HIT = 14   # 離控制點多近算點到
MIN_BOX = 16      # 調整時最小的範圍


def hit_test(box, x, y, reach=HANDLE_HIT):
    """滑鼠點到框的哪裡：八個控制點（nw、n…）、框內（move），或框外（None）"""
    x0, y0, x1, y1 = box
    # 往框內的感應最多到三分之一：框高或寬不到 30 時，兩邊的感應會蓋滿框內，畫不了紅框、
    # 雙擊不能完成，點一下手抖就把框縮小（踩坑 36）。往框外照舊是 reach
    in_x, in_y = min(reach, (x1 - x0) / 3), min(reach, (y1 - y0) / 3)
    near_w, near_e = x0 - reach <= x <= x0 + in_x, x1 - in_x <= x <= x1 + reach
    near_n, near_s = y0 - reach <= y <= y0 + in_y, y1 - in_y <= y <= y1 + reach
    within_x, within_y = x0 - reach <= x <= x1 + reach, y0 - reach <= y <= y1 + reach
    if not (within_x and within_y):
        return None
    side = ("n" if near_n else "s" if near_s else "") + ("w" if near_w else "e" if near_e else "")
    if side:
        return side
    return "move" if x0 < x < x1 and y0 < y < y1 else None


def resize_box(box, kind, x, y, width, height, minimum=MIN_BOX):
    """拖控制點改大小：不超出畫面，也不會翻過對邊"""
    x0, y0, x1, y1 = box
    if "w" in kind:
        x0 = max(0, min(x, x1 - minimum))
    if "e" in kind:
        x1 = min(width, max(x, x0 + minimum))
    if "n" in kind:
        y0 = max(0, min(y, y1 - minimum))
    if "s" in kind:
        y1 = min(height, max(y, y0 + minimum))
    return x0, y0, x1, y1


def mark_box(box, start, end):
    """框內拖出來的紅框：夾在大範圍裡，往哪個方向拖都一樣"""
    x0, y0, x1, y1 = box
    ax, bx = sorted((max(x0, min(start[0], x1)), max(x0, min(end[0], x1))))
    ay, by = sorted((max(y0, min(start[1], y1)), max(y0, min(end[1], y1))))
    return ax, ay, bx, by


def bar_position(box, bar_w, bar_h, bounds, gap=8):
    """工具排放框的下方；放不下就放框內下緣；不超出框所在的螢幕"""
    left, top, right, bottom = bounds
    x = max(left, min(box[0], right - bar_w))
    y = box[3] + gap
    if y + bar_h > bottom:
        # 框的下緣比這個螢幕還低（跨兩個高度不同的螢幕框選）時，框內下緣也在螢幕外，整排看不到（踩坑 36）
        y = min(box[3], bottom) - bar_h - gap
    return x, max(top, y)
