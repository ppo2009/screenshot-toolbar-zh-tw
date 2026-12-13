r"""YouTube 影片重點：複製影片網址 → Gemini API 直接看影片 → 白話整理「講什麼、提到哪些技能工具、適不適合我們」。

為什麼用 Gemini API：2026-10-25 實測用程式抓 YouTube 字幕被 YouTube 擋（HTTP 429），不繞過。
Google 官方文件（ai.google.dev/gemini-api/docs/video-understanding）：可以直接傳 YouTube 網址，
目前免費（預覽）、免費方案每天最多 8 小時影片、只限公開影片。
金鑰：董事長自己在 Google AI Studio 建，放進本機設定的「金鑰檔」（預設是工具資料夾的 .env）一行 GEMINI_API_KEY=...（不要開帳單）。
筆記存本機設定的「YouTube筆記資料夾」（預設是 文件\YouTube筆記），原對話關掉也還在。
"""
import datetime as dt
import json
import os
import re
import urllib.error
import urllib.request
from http.client import HTTPException

import 本機設定

ENV_FILE = 本機設定.設定["金鑰檔"]
NOTE_DIR = 本機設定.設定["YouTube筆記資料夾"]
API = "https://generativelanguage.googleapis.com/v1beta"
_KEY_RE = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")
_YT_RE = re.compile(r"https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?(?:[^\s]*?&)?v=|shorts/|live/)|youtu\.be/)([A-Za-z0-9_\-]{11})")

PROMPT = """你是公司的「學習研究員」。這家公司是一人老闆，用很多 AI 當員工（Claude、Codex、Gemini、本機模型、網頁 AI），
老闆不熟技術、只讀繁體中文白話。請看這部影片，用繁體中文白話寫一份筆記，格式：
## 一句話：這部影片在講什麼
## 重點（3～5 點，每點一句）
## 提到的技能、工具或做法（每項一行：名稱｜做什麼的｜適不適合我們（適合／可能／不適合）＋一句理由｜影片中提到的網址，沒有就寫「影片沒給」）
## 值不值得看完整部（一句話，說給誰看）
規則：不要逐字抄影片內容；沒把握的寫「影片沒講清楚」；整份 30 行內。"""


class YTError(Exception):
    """給使用者看的中文錯誤訊息（已遮掉金鑰）"""


def find_youtube_url(text: str):
    """從剪貼簿文字找第一個 YouTube 網址，回傳（標準網址, 影片代號）或 None"""
    m = _YT_RE.search(text or "")
    if not m:
        return None
    vid = m.group(1)
    return f"https://www.youtube.com/watch?v={vid}", vid


def load_gemini_key(path: str = ENV_FILE):
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line.startswith("GEMINI_API_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    except OSError:
        pass
    return None


def _http(method: str, url: str, key: str, body=None) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8") if body is not None else None,
                                 method=method, headers={"x-goog-api-key": key, "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


NOT_FOR_VIDEO = ("lite", "image", "tts", "audio", "live")  # 名稱有 flash，但不是用來看影片寫筆記的


def pick_model(key: str, http=_http) -> str:
    """挑一個能用的 Flash 模型（快、免費額度多）；正式版優先，再比版本新舊。只有試用版能用時才用試用版"""
    models = http("GET", f"{API}/models?pageSize=200", key).get("models", [])
    flash = [m["name"] for m in models if "generateContent" in m.get("supportedGenerationMethods", [])
             and "flash" in m["name"] and not any(w in m["name"] for w in NOT_FOR_VIDEO)]
    if not flash:
        raise YTError("這把 Google 金鑰找不到可以看影片的模型")
    return max(flash, key=lambda n: (not any(w in n for w in ("preview", "exp")), [int(x) for x in re.findall(r"\d+", n)]))


def _friendly(e: urllib.error.HTTPError) -> str:
    try:
        detail = json.loads(e.read().decode("utf-8", "ignore"))["error"]["message"]
    except Exception:
        detail = ""
    if e.code == 429:
        return "今天的免費額度用完了（每天最多 8 小時影片），明天再試"
    if e.code in (400, 403) and ("API key" in detail or "API_KEY" in detail or e.code == 403):
        return "Google 金鑰無效或沒有開通 Gemini API"
    if "private" in detail.lower() or "not available" in detail.lower():
        return "這部影片不是公開影片，Google 不能看"
    return _KEY_RE.sub("***", f"Google 回傳錯誤 {e.code}")


def digest(url: str, key, http=_http) -> tuple[str, str]:
    """回傳（筆記文字, 用的模型）；失敗丟 YTError"""
    if not key:
        raise YTError(f"還沒有 Google 金鑰：請在 {ENV_FILE} 加一行 GEMINI_API_KEY=")
    try:
        model = pick_model(key, http)
        body = {"contents": [{"parts": [{"file_data": {"file_uri": url}}, {"text": PROMPT}]}]}
        resp = http("POST", f"{API}/{model}:generateContent", key, body)
        first = (resp.get("candidates") or [{}])[0]
        text = "".join(p.get("text", "") for p in (first.get("content") or {}).get("parts") or [] if not p.get("thought")).strip()
        reason = first.get("finishReason") or (resp.get("promptFeedback") or {}).get("blockReason")
    except urllib.error.HTTPError as e:
        # Google 新版金鑰不一定是 AIza 開頭：除了樣式，也直接遮掉這把金鑰本身
        raise YTError(_friendly(e).replace(key, "***")) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise YTError("連不上 Google 或沒有回應") from None
    except (HTTPException, ValueError, AttributeError, KeyError, TypeError):  # 回到一半斷線、不是 JSON、少了欄位或型別不對
        raise YTError("Google 的回應不完整，請再試一次") from None
    if not text:
        raise YTError(f"Google 沒有回傳內容（{reason or '原因不明'}）")
    return text, model.split("/")[-1]


def save_note(url: str, vid: str, text: str, model: str, folder: str = NOTE_DIR) -> str:
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{dt.date.today():%Y%m%d}_{vid}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# YouTube 影片重點\n\n- 網址：{url}\n- 整理時間：{dt.datetime.now():%Y-%m-%d %H:%M}\n"
                f"- 整理模型：{model}（Google Gemini API 免費額度）\n\n{text}\n")
    return path
