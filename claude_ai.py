r"""截圖工具與文字修正共用的 Claude API 呼叫（Max 方案每月附的免費 API 額度）。

- 金鑰讀本機設定的「金鑰檔」（預設是工具資料夾的 .env，一行 ANTHROPIC_API_KEY=...），不顯示、不記錄；錯誤訊息一律遮掉金鑰。
- 每天最多 DAILY_LIMIT 次（計數存在 AI用量.json），程式出錯一直重試也燒不了多少。
- 文字模式 = 內建三種 ＋ AI範本.json 裡董事長自己加的固定用途。
- 每次真的呼叫完，依回傳的 token 數估算金額，記進 API值班 的花費帳本（任務「截圖工具」）。
"""
import base64
import datetime as dt
import json
import os
import re
import threading
import urllib.error
import urllib.request
from http.client import HTTPException

import 本機設定

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = 本機設定.設定["金鑰檔"]
TEMPLATE_FILE = os.path.join(HERE, "AI範本.json")
USAGE_FILE = os.path.join(HERE, "AI用量.json")
AI_MODEL = "claude-sonnet-5-5"
AI_MAX_CHARS = 8000
DAILY_LIMIT = 300
LEDGER_FILE = 本機設定.設定["AI花費帳本"]
# 每百萬 token 的美元價（輸入, 輸出）；快取讀取以輸入價的一成計
PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50),
          "claude-opus-5-5": (4.0, 20.0)}
_KEY_RE = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")

TEXT_MODES = {
    "潤稿": "把下面這段文字潤飾得通順、自然、好讀，保留原意和語氣，不要增加新內容。"
            "原文是繁體中文就用繁體中文（台灣用語）。",
    # 董事長 2026-10-25：潤稿維持輕改（保留說話感覺），另加改得多的正式版
    "改寫正式": "把下面這段文字重新改寫成清楚、通順、有條理的書面中文（台灣用語）："
                "補上標點、拆成好讀的句子、刪掉贅字和重複的話、把口語（那個、然後、啦）換成自然的書面說法，"
                "必要時調整句子順序讓重點先講。意思不能變、不能加原文沒有的內容。",
    "改錯字": "只修正下面這段文字的錯字、同音字選錯、標點錯誤：錯的字換成對的同音字，字數盡量不變，"
              "其他一個字都不要改，不要換說法、不要潤飾（例如「在一次」只改成「再一次」）。"
              "原文是繁體中文就用繁體中文。",
    "翻譯": "把下面這段文字翻譯：如果主要是中文就翻成自然的英文；"
            "如果主要是其他語言就翻成繁體中文（台灣用語）。",
    "摘要": "把以下文字整理成重點摘要，用繁體中文條列式呈現，5 到 8 個要點，每點一行。"
            "重點要精準完整，不要漏掉關鍵資訊。",
}

IMAGE_MODES = {
    "抓文字": "把圖片裡所有看得到的文字照原樣抄出來，保留原本的換行和順序，不要翻譯、不要加說明。"
              "表格用 Tab 分隔欄位。看不清楚的字用「□」代替。",
    "翻譯": "把圖片裡的文字翻譯：主要是中文就翻成英文；其他語言就翻成繁體中文（台灣用語）。"
            "只輸出翻譯結果，保留原本的段落。",
    "白話解釋": "用繁體中文白話解釋這張圖在說什麼，給不熟電腦的人看。"
                "如果是錯誤訊息或設定畫面，說明它的意思和下一步該怎麼做。5 句以內，不要用術語。",
    "找錯誤": "這張截圖裡有錯誤訊息或問題畫面。請用繁體中文：1）說明錯誤的原因（一句話）；"
              "2）列出 2～3 個最可能的修法步驟。語氣直接，不要廢話。",
    "寫 Alt 文字": "為這張圖片寫一段給視障輔助技術（螢幕閱讀器）用的替代文字（Alt text）。"
                   "用繁體中文，一句話，50 字以內。描述圖片的主要內容和用途，不要以「這是一張……」開頭，"
                   "不要說『圖片顯示』，直接描述內容。",
    "幫我看": "仔細掃描這張截圖，用繁體中文直接列點回報：\n"
              "1. 有沒有錯誤、警告、失敗、異常狀態（紅色提示、感嘆號、錯誤代碼、失敗字樣）\n"
              "2. 有沒有看起來不對勁的地方（進度卡住、數字不合理、意外空白、UI 顯示異常）\n"
              "3. 有沒有需要馬上處理的事項\n"
              "如果以上都沒有問題，只輸出「看起來正常」四個字，不要多說。",
    "轉成技能": "你是技能設計師。仔細看這張截圖，辨識它展示的工具或操作流程，"
                "然後產出一份 Markdown 技能檔，格式：\n"
                "# 技能名稱（2-4 個字）\n\n## 用途\n一到兩句說明用在什麼情境。\n\n"
                "## 步驟\n1. ...\n2. ...\n\n## 注意事項\n- ...（沒有就省略這節）\n"
                "直接輸出 Markdown，不要加任何前言或解釋。",
    "轉成腳本": "仔細看這張截圖，判斷它展示的是什麼工具、功能或重複性操作。"
                "產出一份能自動化這件事的 PowerShell 腳本（無法用 PowerShell 才改 Python）。"
                "腳本第一行用 # 說明用途，最後幾行加使用範例（注釋）。"
                "只輸出腳本程式碼，不要加其他說明。",
}


class AIError(Exception):
    """給使用者看的中文錯誤訊息（已遮掉金鑰）"""


def load_api_key(path: str = ENV_FILE) -> str | None:
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line.startswith("ANTHROPIC_API_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    except OSError:
        pass
    return None


def text_modes(path: str = TEMPLATE_FILE) -> dict:
    """內建模式＋範本檔（{"名稱": "要 AI 怎麼做"}）；範本壞掉就只用內建的"""
    modes = dict(TEXT_MODES)
    try:
        with open(path, encoding="utf-8-sig") as f:
            extra = json.load(f)
        modes.update({k: v for k, v in extra.items()
                      if not k.startswith("_") and isinstance(v, str) and v.strip()})
    except (OSError, ValueError):
        pass
    return modes


_USAGE_LOCK = threading.Lock()


def check_and_count(path: str = USAGE_FILE, limit: int = DAILY_LIMIT, today: str | None = None) -> int:
    """今天還沒用滿就加一次並回傳今天第幾次；用滿丟 AIError"""
    today = today or dt.date.today().isoformat()
    with _USAGE_LOCK:  # 潤稿和看圖可能同時按：讀完到寫回去之間不能插進另一次，不然會少算
        try:
            with open(path, encoding="utf-8") as f:
                n = int(json.load(f).get(today, 0))
        except (OSError, ValueError, TypeError, AttributeError):
            n = 0  # 檔案不在、壞掉或格式不對：從 0 算
        if n >= limit:
            raise AIError(f"今天已經用了 {limit} 次（每日上限），明天再用")
        tmp = f"{path}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({today: n + 1}, f)  # 只留今天，檔案不會越長越大
            os.replace(tmp, path)
        except OSError:
            raise AIError("AI 用量檔寫不進去，先不送出（不然每日上限會失效）") from None
    return n + 1


def _http_post(body: dict, key: str) -> dict:
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode("utf-8"),
        headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        resp = json.load(r)
    if isinstance(resp, dict):  # 不是的話由 _send 說「回應不完整」
        record_cost(body.get("model", AI_MODEL), resp.get("usage") or {})
    return resp


def cost_usd(model: str, usage: dict) -> float:
    """依 API 回傳的 usage 估算這次花了多少美元；不認得的模型用 Sonnet 價"""
    inp, out = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    n = lambda k: usage.get(k) or 0  # noqa: E731  API 文件寫快取兩欄可能是 null（踩坑 48）
    tokens_in = n("input_tokens") + n("cache_creation_input_tokens") * 1.25 + n("cache_read_input_tokens") * 0.1
    return (tokens_in * inp + n("output_tokens") * out) / 1_000_000


def record_cost(model: str, usage: dict, path: str = LEDGER_FILE) -> None:
    """記一列進花費帳本，第一次用就建立；寫不進去就算了，不能讓按鈕因此失敗"""
    try:
        new = not os.path.exists(path)
        line = (f"{dt.datetime.now().isoformat(timespec='seconds')},截圖工具,"
                f"{cost_usd(model, usage):.4f},完成,正式\r\n")
        with open(path, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
            f.write(("日期,任務,花費美元,狀態,模式\r\n" if new else "") + line)
    except Exception:  # 原本只攔 OSError：算錢出錯（例如用量欄位是 null）會讓已付費的 AI 結果變成失敗（踩坑 48）
        pass


CHAT_TRUNCATED_NOTE = "\n\n（回答太長，後面被截斷了；可以請它分段再說）"


def _send(body: dict, key: str | None, post, counter) -> tuple[str, bool]:
    """送出請求、把錯誤換成看得懂的話，回傳 (文字, 是否被截斷)。
    _call 和 chat 共用：以前兩邊各複製一份，只有一邊加了截斷檢查（踩坑 61）"""
    if not key:
        raise AIError(f"找不到 API 金鑰：請在 {ENV_FILE} 加一行 ANTHROPIC_API_KEY=")
    counter()
    try:
        resp = post(body, key)
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode("utf-8", "ignore"))["error"]["message"]
        except Exception:
            detail = ""  # 錯誤內容讀不到就只用狀態碼判斷
        msg = {401: "金鑰無效", 429: "太頻繁，稍等再試"}.get(e.code, f"API 錯誤 {e.code}")
        if "credit balance" in detail.lower():
            msg = "本月 API 額度用完了"
        raise AIError(_KEY_RE.sub("***", msg)) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise AIError("連不上網路或 API 沒回應") from None
    except (HTTPException, ValueError):  # 回到一半斷線、回的不是 JSON（例如中間的代理回了網頁）
        raise AIError("AI 服務的回應不完整，請再試一次") from None
    try:
        out = "".join(b["text"] for b in resp["content"] if b["type"] == "text").strip()
        return out, resp.get("stop_reason") == "max_tokens"
    except (AttributeError, KeyError, TypeError):  # 少了欄位或型別不對
        raise AIError("AI 服務的回應不完整，請再試一次") from None


def _call(system: str, content, key: str | None, max_tokens: int, post, counter) -> str:
    body = {"model": AI_MODEL, "max_tokens": max_tokens,
            "system": system + "只輸出結果本身，不要加任何說明、引號或前言。",
            "messages": [{"role": "user", "content": content}]}
    out, truncated = _send(body, key, post, counter)
    if truncated:
        # 回覆寫到字數上限被切掉：後半段不見了。原地潤稿會拿它蓋掉整個輸入框，原文後半段就跟著消失
        # （2026-11-11 審查找到：原本只看有沒有字就當成功）。寧可報錯、原文不動
        raise AIError("AI 回覆太長被截斷，沒有使用結果、原文沒動；請分段再試")
    if not out:
        raise AIError("AI 沒有回傳內容")
    return out


def rewrite_text(mode: str, text: str, key: str | None, post=_http_post, counter=check_and_count,
                 modes: dict | None = None) -> str:
    """文字模式：潤稿、改錯字、翻譯或範本；失敗丟 AIError"""
    modes = modes or text_modes()
    if mode not in modes:
        raise AIError(f"沒有「{mode}」這個用途")
    if not text.strip():
        raise AIError("剪貼簿是空的")
    if len(text) > AI_MAX_CHARS:
        raise AIError(f"文字太長（超過 {AI_MAX_CHARS} 字），請分段")
    # 下限 4000：短短一句交辦也可能展開成一整張交辦單，2000 實測會被截斷（上限只是天花板，沒用到不收錢）
    return _call(modes[mode], text, key, max(4000, min(8000, len(text) * 3)), post, counter)


def chat(messages: list, key: str | None, system: str = "", post=_http_post, counter=check_and_count) -> str:
    """多輪對話；messages 為完整的 [{"role": ..., "content": ...}] 清單。
    回答被截斷時照樣顯示前半段（對話裡看得到一半比整個報錯有用），但後面加註說明，不能假裝是完整的"""
    body = {"model": AI_MODEL, "max_tokens": 4000, "system": system, "messages": messages}
    out, truncated = _send(body, key, post, counter)
    if not out:
        raise AIError("AI 沒有回傳內容")
    return out + CHAT_TRUNCATED_NOTE if truncated else out


def describe_image(mode: str, png_bytes: bytes, key: str | None, post=_http_post, counter=check_and_count) -> str:
    """圖片模式：抓文字、翻譯、白話解釋；png_bytes 由呼叫端先縮小"""
    if mode not in IMAGE_MODES:
        raise AIError(f"沒有「{mode}」這個用途")
    if not png_bytes:
        raise AIError("沒有圖片")
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                            "data": base64.b64encode(png_bytes).decode("ascii")}},
               {"type": "text", "text": "請處理這張截圖。"}]
    return _call(IMAGE_MODES[mode], content, key, 4000, post, counter)


_EDIT_SYSTEM = """\
你是截圖編輯助手。你不需要也不能直接修改圖片——那是應用程式的工作。
你的任務：看懂使用者的指示，回傳一份「動作清單」（純 JSON 陣列），應用程式會照清單畫標注或修圖。

圖片尺寸為 {w}×{h} 像素，座標原點在左上角。

【標注】畫在圖上：
{{"kind":"text","pos":[x,y],"text":"文字","color":"#FF3B30","size":34}}  （size：22=小、34=中、52=大）
{{"kind":"rect","box":[x0,y0,x1,y1],"color":"#FF3B30","width":6}}
{{"kind":"arrow","line":[x0,y0,x1,y1],"color":"#FF3B30","width":6}}  （從 x0,y0 指向 x1,y1）
{{"kind":"mosaic","box":[x0,y0,x1,y1]}}  ← 遮蓋敏感資訊（臉、帳號、密碼等），程式會自動打馬賽克

【修圖】調整整張圖：
{{"kind":"crop","box":[x0,y0,x1,y1]}}  裁切，只留下框內
{{"kind":"rotate","angle":90}}  順時針旋轉，只能 90、180、270
{{"kind":"flip","dir":"h"}}  左右翻轉；"v" 是上下翻轉
{{"kind":"brightness","factor":1.3}}  亮度：1=不變，大於 1 變亮，小於 1 變暗
{{"kind":"contrast","factor":1.3}}  對比：1=不變
{{"kind":"saturation","factor":0}}  鮮豔度：0=黑白，1=不變，大於 1 更鮮豔
{{"kind":"sharpen","factor":2}}  銳利度：1=不變，大於 1 更清楚
{{"kind":"blur","box":[x0,y0,x1,y1],"radius":8}}  模糊；不給 box 就整張模糊

【做不到時】
{{"kind":"note","text":"一句話說明為什麼做不到"}}  例如要求去背、移除物件、生成新內容

規則：
1. 只回傳 JSON 陣列，不要任何說明文字
2. 座標必須在圖片範圍內（0 ≤ x < {w}，0 ≤ y < {h}），顏色一律用 #RRGGBB
3. 方位參考：右上角 x≈{rx}、y≈{ty}；左下角 x≈{lx}、y≈{by}
4. 所有座標都以目前這張圖為準；同一次可以混合標注和修圖
5. 不要回傳空陣列：調整整張圖的指示（調亮、轉黑白等）不需要找位置，直接回修圖動作；真的做不到就回 note
"""

ANNOTATE_KINDS = ("text", "rect", "arrow", "mosaic")
ADJUST_KINDS = ("crop", "rotate", "flip", "brightness", "contrast", "saturation", "sharpen", "blur")
_HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _parse_json_list(raw: str):
    """從 AI 回覆抓出 JSON 陣列；容忍 code fence、前後多話、或只回單一物件"""
    text = re.sub(r"```(?:json)?|```", "", raw).strip()
    candidates = [text]
    m = re.search(r"\[.*\]", text, re.S)
    if m:
        candidates.append(m.group(0))
    for c in candidates:
        try:
            data = json.loads(c)
        except (ValueError, TypeError):
            continue
        if isinstance(data, dict):
            data = [data]
        if isinstance(data, list):
            return data
    return None


def _clean_edit_op(op, width: int, height: int) -> dict | None:
    """檢查 AI 回的一個改圖動作：座標夾在圖片內、顏色線寬字級夾在合理範圍；看不懂或範圍太小回傳 None"""
    if not isinstance(op, dict):
        return None
    max_x, max_y = float(width), float(height)

    def clamp_x(v):
        return max(0.0, min(float(v), max_x - 1))

    def clamp_y(v):
        return max(0.0, min(float(v), max_y - 1))

    def clamp_box(b):
        x0, y0, x1, y1 = (float(v) for v in b)
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        return (max(0.0, x0), max(0.0, y0), min(max_x, x1), min(max_y, y1))

    def strength(o):  # AI 有時寫 factor、有時寫 value／amount／level
        v = next(o[k] for k in ("factor", "value", "amount", "level") if k in o)
        return max(0.0, min(float(v), 3.0))

    kind = op.get("kind")
    try:
        color = str(op.get("color", "#FF3B30"))
        if not _HEX_COLOR.match(color):
            color = "#FF3B30"
        line_width = max(1, min(int(op.get("width", 6)), 40))
        if kind == "text":
            return {"kind": "text", "pos": (clamp_x(op["pos"][0]), clamp_y(op["pos"][1])),
                    "text": str(op.get("text", "")), "color": color,
                    "size": max(10, min(int(op.get("size", 34)), 200))}
        if kind in ("rect", "mosaic"):
            b = clamp_box(op["box"])
            if b[2] - b[0] >= 2 and b[3] - b[1] >= 2:
                return {"kind": kind, "box": b, "color": color, "width": line_width}
        elif kind == "arrow":
            x0, y0, x1, y1 = op["line"]
            return {"kind": "arrow", "line": (clamp_x(x0), clamp_y(y0), clamp_x(x1), clamp_y(y1)),
                    "color": color, "width": line_width}
        elif kind == "crop":
            b = clamp_box(op["box"])
            if b[2] - b[0] >= 8 and b[3] - b[1] >= 8:
                return {"kind": "crop", "box": b}
        elif kind == "rotate":
            angle = int(round(float(op["angle"]) / 90.0)) * 90 % 360
            if angle:
                return {"kind": "rotate", "angle": angle}
        elif kind == "flip":
            if op.get("dir") in ("h", "v"):
                return {"kind": "flip", "dir": op["dir"]}
        elif kind in ("brightness", "contrast", "saturation", "sharpen"):
            return {"kind": kind, "factor": strength(op)}
        elif kind == "blur":
            radius = max(1.0, min(float(op.get("radius", 8)), 50.0))
            return {"kind": "blur", "box": clamp_box(op["box"]) if op.get("box") else None, "radius": radius}
    except (KeyError, IndexError, TypeError, ValueError, StopIteration):
        return None  # 格式不對的動作略過，其他照做
    return None


def edit_image(instruction: str, png_bytes: bytes, width: int, height: int,
               key: str | None, post=_http_post, counter=check_and_count) -> list:
    """AI 改圖：回傳標注與修圖動作清單；AI 說做不到或回覆看不懂時丟 AIError（含原因）"""
    if not png_bytes:
        raise AIError("沒有圖片")
    if not instruction.strip():
        raise AIError("指令是空的")
    system = _EDIT_SYSTEM.format(w=width, h=height,
                                 rx=int(width * 0.85), ty=int(height * 0.12),
                                 lx=int(width * 0.12), by=int(height * 0.85))
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                     "data": base64.b64encode(png_bytes).decode("ascii")}},
        {"type": "text", "text": instruction.strip()},
    ]
    raw = _call(system, content, key, 2000, post, counter)
    ops = _parse_json_list(raw)
    if ops is None:
        raise AIError(f"AI 沒照格式回覆：{raw.strip()[:60]}")

    valid, notes = [], []
    for op in ops:
        if isinstance(op, dict) and op.get("kind") == "note":
            notes.append(str(op.get("text", "")).strip())  # AI 說做不到的原因
            continue
        cleaned = _clean_edit_op(op, width, height)
        if cleaned is not None:
            valid.append(cleaned)
    if not valid and notes:
        raise AIError("AI：" + "；".join(n for n in notes if n)[:80])
    if not valid:
        raise AIError(f"AI 回的內容用不上：{raw.strip()[:60]}")
    return valid
