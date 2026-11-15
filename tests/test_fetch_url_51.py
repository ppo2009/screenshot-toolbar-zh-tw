"""踩坑 51：讀網頁摘要
1. 網頁只在 <meta> 寫 Big5（標頭沒寫）時當成 UTF-8 解，中文變亂碼，AI 拿亂碼去摘要
2. HTML 實體（&amp; &nbsp; &#20013;）沒轉回字
3. 網頁抓不到任何字時，錯誤訊息寫「剪貼簿是空的」
"""
import importlib.util
import io
import os
import sys
from email.message import Message
from unittest.mock import Mock

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, '..', 'lib'))
spec = importlib.util.spec_from_file_location("截圖_fetch_51", os.path.join(HERE, '..', '工具列.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class _Resp(io.BytesIO):
    def __init__(self, body, content_type="text/html"):
        super().__init__(body)
        self.headers = Message()
        self.headers["Content-Type"] = content_type

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _fetch(monkeypatch, body, content_type="text/html"):
    monkeypatch.setattr(mod.AI對話.urllib.request, "urlopen", lambda req, timeout=15: _Resp(body, content_type))
    return mod.fetch_url_text("https://example.test/")


def test_big5_declared_only_in_meta(monkeypatch):
    body = '<html><head><meta charset="big5"></head><body>台灣老網站的公告</body></html>'.encode("big5")
    assert "台灣老網站的公告" in _fetch(monkeypatch, body)   # 修前：亂碼


def test_big5_in_http_equiv_meta(monkeypatch):
    body = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=big5"></head>'
            '<body>政府公告</body></html>').encode("big5")
    assert "政府公告" in _fetch(monkeypatch, body)


def test_header_charset_still_wins(monkeypatch):
    """自我檢查：標頭有寫就照標頭（UTF-8 網頁照常）"""
    body = '<html><body>一般網頁</body></html>'.encode("utf-8")
    assert "一般網頁" in _fetch(monkeypatch, body, "text/html; charset=utf-8")


def test_unknown_charset_falls_back_to_utf8(monkeypatch):
    body = '<html><body>中文</body></html>'.encode("utf-8")
    assert "中文" in _fetch(monkeypatch, body, "text/html; charset=x-not-a-real-charset")


def test_entities_are_unescaped(monkeypatch):
    body = "<p>A&amp;B&nbsp;&#20013;&#25991;</p>".encode("utf-8")
    assert _fetch(monkeypatch, body, "text/html; charset=utf-8").replace("\xa0", " ") == "A&B 中文"


def test_page_with_no_text_says_so(monkeypatch):
    monkeypatch.setattr(mod, "fetch_url_text", lambda url: "")
    monkeypatch.setattr(mod.claude_ai, "load_api_key", lambda: "k")
    monkeypatch.setattr(mod.simpledialog, "askstring", lambda *a, **k: "example.test")
    shown = []
    monkeypatch.setattr(mod, "TextWindow", lambda master, text, **k: shown.append(text))
    later = []
    tb = Mock()
    tb.after = lambda ms, fn: later.append(fn)
    mod.Toolbar.read_webpage(tb)
    import time
    for _ in range(100):
        if later:
            later.pop(0)()
        if shown:
            break
        time.sleep(0.02)
    assert shown and "剪貼簿" not in shown[0] and "抓不到文字" in shown[0]
