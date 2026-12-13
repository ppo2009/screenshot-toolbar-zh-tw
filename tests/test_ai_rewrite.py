"""
AI 功能測試（claude_ai.py：文字修正的潤稿／改錯字／翻譯／範本，截圖工具的 AI 看圖）
不連網路：用假的 post 函式模擬 Claude API 回應；用暫存檔當用量計數。
"""
import base64
import io
import json
import os
import sys
import importlib.util
import urllib.error

import pytest
from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import claude_ai  # noqa: E402

FAKE_KEY = "sk-ant-test-fake-key-0000"


def _ok(text):
    return lambda body, key: {"content": [{"type": "text", "text": text}]}


@pytest.fixture
def counter(tmp_path):
    """不寫到真正的 AI用量.json"""
    path = str(tmp_path / "用量.json")
    return lambda: claude_ai.check_and_count(path)


def test_builtin_text_modes_exist():
    """工具列選單內建：潤稿（輕改）、改寫正式（改多一點）、改錯字、翻譯、摘要；潤稿和改寫正式相鄰"""
    assert list(claude_ai.TEXT_MODES) == ["潤稿", "改寫正式", "改錯字", "翻譯", "摘要"]
    assert "書面" in claude_ai.TEXT_MODES["改寫正式"] and "保留原意和語氣" in claude_ai.TEXT_MODES["潤稿"]


def test_image_modes_exist():
    assert set(claude_ai.IMAGE_MODES) == {"抓文字", "翻譯", "白話解釋", "找錯誤", "寫 Alt 文字", "幫我看",
                                          "轉成技能", "轉成腳本"}

def test_find_error_mode_prompt_covers_cause_and_fix():
    prompt = claude_ai.IMAGE_MODES["找錯誤"]
    assert "原因" in prompt and "修法" in prompt

def test_alt_text_mode_prompt_mentions_length_and_no_prefix():
    prompt = claude_ai.IMAGE_MODES["寫 Alt 文字"]
    assert "50" in prompt
    assert "不要以" in prompt or "不要說" in prompt

def test_help_me_look_mode_prompt_covers_all_three_checks():
    prompt = claude_ai.IMAGE_MODES["幫我看"]
    assert "錯誤" in prompt
    assert "不對勁" in prompt
    assert "看起來正常" in prompt

def test_help_me_look_returns_normal_when_ok(counter):
    def post(body, key):
        assert "幫我看" in body["system"] or "不對勁" in body["system"]
        return {"content": [{"type": "text", "text": "看起來正常"}]}

    out = claude_ai.describe_image("幫我看", b"\x89PNG\r\nfake", FAKE_KEY, post=post, counter=counter)
    assert out == "看起來正常"

def test_help_me_look_returns_findings_when_issues(counter):
    findings = "1. 右上角顯示紅色感嘆號，磁碟空間不足\n2. 進度條卡在 99% 超過 5 分鐘"

    def post(body, key):
        return {"content": [{"type": "text", "text": findings}]}

    out = claude_ai.describe_image("幫我看", b"\x89PNG\r\nfake", FAKE_KEY, post=post, counter=counter)
    assert "磁碟空間不足" in out
    assert "進度條" in out


def test_load_api_key(tmp_path):
    """從 .env 讀出金鑰，支援引號和 BOM"""
    env = tmp_path / ".env"
    env.write_text('﻿OTHER=1\nANTHROPIC_API_KEY="' + FAKE_KEY + '"\n', encoding="utf-8")
    assert claude_ai.load_api_key(str(env)) == FAKE_KEY


def test_load_api_key_missing(tmp_path):
    """沒有檔案或沒有填值都回傳 None"""
    assert claude_ai.load_api_key(str(tmp_path / "沒有.env")) is None
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=", encoding="utf-8")
    assert claude_ai.load_api_key(str(env)) is None


def test_templates_add_modes_and_skip_bad(tmp_path):
    """範本檔的用途會加進選單；底線開頭、空的略過；範本壞掉只用內建"""
    f = tmp_path / "範本.json"
    f.write_text(json.dumps({"_說明": "x", "寫成訊息": "把重點寫成訊息", "空的": " "}, ensure_ascii=False), encoding="utf-8")
    modes = claude_ai.text_modes(str(f))
    assert "寫成訊息" in modes and "_說明" not in modes and "空的" not in modes and "潤稿" in modes
    f.write_text("{壞掉", encoding="utf-8")
    assert claude_ai.text_modes(str(f)) == claude_ai.TEXT_MODES


def test_project_template_file_is_valid():
    """專案附的 AI範本.json 要能讀，而且至少有「寫成訊息」"""
    assert "寫成訊息" in claude_ai.text_modes()


def test_rewrite_uses_mode_text_and_key(counter):
    """請求帶入模式說明、原文、模型；金鑰只放在請求裡"""
    seen = {}

    def post(body, key):
        seen.update(body=body, key=key)
        return {"content": [{"type": "text", "text": "  我已經到了  "}]}

    assert claude_ai.rewrite_text("改錯字", "我以經到了", FAKE_KEY, post=post, counter=counter) == "我已經到了"
    assert seen["key"] == FAKE_KEY
    assert seen["body"]["model"] == claude_ai.AI_MODEL
    assert "錯字" in seen["body"]["system"]
    assert seen["body"]["messages"][0]["content"] == "我以經到了"


def test_rewrite_with_template(counter):
    modes = dict(claude_ai.TEXT_MODES, 寫成訊息="把重點寫成訊息")
    seen = {}

    def post(body, key):
        seen["system"] = body["system"]
        return {"content": [{"type": "text", "text": "您好，……"}]}

    claude_ai.rewrite_text("寫成訊息", "明天三點開會", FAKE_KEY, post=post, counter=counter, modes=modes)
    assert seen["system"].startswith("把重點寫成訊息")  # 送的是範本內容，不是選單名稱


def test_rewrite_rejects_bad_input(counter):
    with pytest.raises(claude_ai.AIError, match="金鑰"):
        claude_ai.rewrite_text("潤稿", "文字", None, post=_ok("x"), counter=counter)
    with pytest.raises(claude_ai.AIError, match="空"):
        claude_ai.rewrite_text("潤稿", "   ", FAKE_KEY, post=_ok("x"), counter=counter)
    with pytest.raises(claude_ai.AIError, match="太長"):
        claude_ai.rewrite_text("潤稿", "字" * (claude_ai.AI_MAX_CHARS + 1), FAKE_KEY, post=_ok("x"), counter=counter)
    with pytest.raises(claude_ai.AIError, match="沒有"):
        claude_ai.rewrite_text("不存在的用途", "文字", FAKE_KEY, post=_ok("x"), counter=counter)


def _http_error(code, message):
    body = io.BytesIO(('{"error":{"message":"' + message + '"}}').encode())
    return urllib.error.HTTPError("https://api", code, "err", {}, body)


@pytest.mark.parametrize("code,message,expect", [
    (401, "invalid x-api-key " + FAKE_KEY, "金鑰無效"),
    (400, "Your credit balance is too low", "額度用完"),
    (429, "rate limited", "太頻繁"),
])
def test_http_errors_are_chinese_and_hide_key(code, message, expect, counter):
    """API 錯誤轉成中文，而且訊息裡不會出現金鑰"""
    def post(body, key):
        raise _http_error(code, message)

    with pytest.raises(claude_ai.AIError) as info:
        claude_ai.rewrite_text("翻譯", "hello", FAKE_KEY, post=post, counter=counter)
    assert expect in str(info.value)
    assert "sk-ant" not in str(info.value)


def test_network_down_and_empty_reply(counter):
    def down(body, key):
        raise urllib.error.URLError("no network")

    with pytest.raises(claude_ai.AIError, match="網路"):
        claude_ai.rewrite_text("潤稿", "文字", FAKE_KEY, post=down, counter=counter)
    with pytest.raises(claude_ai.AIError, match="沒有回傳"):
        claude_ai.rewrite_text("潤稿", "文字", FAKE_KEY, post=_ok("   "), counter=counter)


def test_daily_limit(tmp_path):
    """每天最多 N 次，用滿就擋；換一天重新計算"""
    path = str(tmp_path / "用量.json")
    assert claude_ai.check_and_count(path, limit=2, today="2026-10-25") == 1
    assert claude_ai.check_and_count(path, limit=2, today="2026-10-25") == 2
    with pytest.raises(claude_ai.AIError, match="上限"):
        claude_ai.check_and_count(path, limit=2, today="2026-10-25")
    assert claude_ai.check_and_count(path, limit=2, today="2026-10-26") == 1


def test_limit_blocks_before_calling_api(tmp_path):
    """用滿時根本不會打 API（不花錢）"""
    path = str(tmp_path / "用量.json")
    claude_ai.check_and_count(path, limit=1)
    called = []

    def post(body, key):
        called.append(1)
        return {"content": [{"type": "text", "text": "x"}]}

    with pytest.raises(claude_ai.AIError):
        claude_ai.rewrite_text("潤稿", "文字", FAKE_KEY, post=post,
                               counter=lambda: claude_ai.check_and_count(path, limit=1))
    assert called == []


def test_describe_image_sends_png(counter):
    """看圖：圖片用 base64 PNG 送出，模式說明在 system"""
    seen = {}

    def post(body, key):
        seen["body"] = body
        return {"content": [{"type": "text", "text": "畫面上寫著：存檔失敗"}]}

    png = b"\x89PNG\r\n\x1a\nfake"
    out = claude_ai.describe_image("白話解釋", png, FAKE_KEY, post=post, counter=counter)
    assert out == "畫面上寫著：存檔失敗"
    block = seen["body"]["messages"][0]["content"][0]
    assert block["type"] == "image" and block["source"]["media_type"] == "image/png"
    assert base64.b64decode(block["source"]["data"]) == png
    assert "白話" in seen["body"]["system"]


def test_describe_image_rejects_bad_input(counter):
    with pytest.raises(claude_ai.AIError, match="沒有圖片"):
        claude_ai.describe_image("抓文字", b"", FAKE_KEY, post=_ok("x"), counter=counter)
    with pytest.raises(claude_ai.AIError, match="沒有"):
        claude_ai.describe_image("不存在", b"x", FAKE_KEY, post=_ok("x"), counter=counter)


def _load_screenshot_module():
    spec = importlib.util.spec_from_file_location("截圖_ai", os.path.join(HERE, "工具列.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_image_to_ai_png_shrinks_big_and_keeps_small():
    """截圖送 AI 前：大圖縮到長邊 1568，小圖不放大，都轉成 PNG"""
    mod = _load_screenshot_module()
    big = Image.new("RGB", (3840, 1080), "white")
    out = Image.open(io.BytesIO(mod.image_to_ai_png(big)))
    assert out.format == "PNG" and max(out.size) == mod.AI對話.AI_IMAGE_MAX_SIDE
    small = Image.new("RGBA", (300, 200), (255, 0, 0, 128))
    out = Image.open(io.BytesIO(mod.image_to_ai_png(small)))
    assert out.size == (300, 200)


def test_text_tool_uses_shared_module():
    """文字修正改用共用模組，不再自己帶一份 Claude 呼叫程式"""
    spec = importlib.util.spec_from_file_location("文字修正_ai", os.path.join(HERE, "文字修正.pyw"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.claude_ai is claude_ai or mod.claude_ai.__file__ == claude_ai.__file__
    assert not hasattr(mod, "ai_rewrite")


# --- 新 IMAGE_MODES 測試 ---

def test_convert_to_skill_mode_prompt_mentions_markdown(counter):
    prompt = claude_ai.IMAGE_MODES["轉成技能"]
    assert "Markdown" in prompt and "步驟" in prompt

def test_convert_to_skill_mode_returns_markdown(counter):
    def post(body, key):
        assert "Markdown" in body["system"] or "技能" in body["system"]
        return {"content": [{"type": "text", "text": "# 批次改名\n\n## 用途\n自動批次改檔名。\n\n## 步驟\n1. 執行腳本"}]}
    out = claude_ai.describe_image("轉成技能", b"\x89PNG\r\nfake", FAKE_KEY, post=post, counter=counter)
    assert "批次改名" in out

def test_convert_to_script_mode_prompt_mentions_powershell(counter):
    prompt = claude_ai.IMAGE_MODES["轉成腳本"]
    assert "PowerShell" in prompt

def test_convert_to_script_mode_returns_script(counter):
    def post(body, key):
        assert "PowerShell" in body["system"]
        return {"content": [{"type": "text", "text": "# 自動截圖\n$path = 'C:\\截圖'\nNew-Item $path -Force"}]}
    out = claude_ai.describe_image("轉成腳本", b"\x89PNG\r\nfake", FAKE_KEY, post=post, counter=counter)
    assert "$path" in out

# --- 摘要 TEXT_MODE 測試 ---

def test_summary_mode_prompt_mentions_points():
    assert "摘要" in claude_ai.TEXT_MODES
    assert "條列" in claude_ai.TEXT_MODES["摘要"] or "要點" in claude_ai.TEXT_MODES["摘要"]

def test_summary_mode_rewrite(counter):
    def post(body, key):
        assert "摘要" in body["system"] or "要點" in body["system"] or "條列" in body["system"]
        return {"content": [{"type": "text", "text": "- 重點 1\n- 重點 2"}]}
    out = claude_ai.rewrite_text("摘要", "這是一篇很長的文章，裡面有很多內容。", FAKE_KEY,
                                 post=post, counter=counter)
    assert "重點" in out

# --- fetch_url_text 測試 ---

def _load_screenshot_mod():
    spec = importlib.util.spec_from_file_location("截圖_fetch", os.path.join(HERE, "工具列.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def test_fetch_url_text_strips_html_tags(monkeypatch):
    smod = _load_screenshot_mod()
    html_bytes = b"<html><head><style>body{margin:0}</style></head><body><h1>Hello</h1><p>World</p></body></html>"

    class FakeResp:
        headers = type("H", (), {"get_content_charset": lambda s: "utf-8"})()
        def read(self, size=-1): return html_bytes[:size] if size >= 0 else html_bytes
        def __enter__(self): return self
        def __exit__(self, *a): pass

    monkeypatch.setattr(smod.AI對話.urllib.request, "urlopen", lambda req, timeout=None: FakeResp())
    result = smod.fetch_url_text("https://example.com")
    assert "Hello" in result and "World" in result
    assert "<html>" not in result
    assert "margin" not in result

# --- chat() 多輪對話測試 ---

def test_chat_sends_full_messages_list(counter):
    seen = {}

    def post(body, key):
        seen["messages"] = body["messages"]
        seen["system"] = body.get("system", "")
        return {"content": [{"type": "text", "text": "後續回答"}]}

    msgs = [
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "你好！"},
        {"role": "user", "content": "再問一個問題"},
    ]
    out = claude_ai.chat(msgs, FAKE_KEY, system="測試系統", post=post, counter=counter)
    assert out == "後續回答"
    assert seen["messages"] == msgs
    assert seen["system"] == "測試系統"

def test_chat_raises_on_no_key(counter):
    with pytest.raises(claude_ai.AIError, match="金鑰"):
        claude_ai.chat([{"role": "user", "content": "x"}], None,
                       post=_ok("x"), counter=counter)

def test_chat_raises_on_empty_reply(counter):
    with pytest.raises(claude_ai.AIError, match="沒有回傳"):
        claude_ai.chat([{"role": "user", "content": "x"}], FAKE_KEY,
                       post=_ok("   "), counter=counter)

def test_chat_hides_key_in_http_error(counter):
    def post(body, key):
        raise _http_error(401, f"invalid x-api-key {FAKE_KEY}")
    with pytest.raises(claude_ai.AIError) as info:
        claude_ai.chat([{"role": "user", "content": "x"}], FAKE_KEY, post=post, counter=counter)
    assert "sk-ant" not in str(info.value)


def test_fetch_url_text_truncates_to_limit(monkeypatch):
    smod = _load_screenshot_mod()
    big = ("A" * 100 + "\n") * 200
    html_bytes = f"<body>{big}</body>".encode()

    class FakeResp:
        headers = type("H", (), {"get_content_charset": lambda s: "utf-8"})()
        def read(self, size=-1): return html_bytes[:size] if size >= 0 else html_bytes
        def __enter__(self): return self
        def __exit__(self, *a): pass

    monkeypatch.setattr(smod.AI對話.urllib.request, "urlopen", lambda req, timeout=None: FakeResp())
    result = smod.fetch_url_text("https://example.com")
    assert len(result) <= smod.claude_ai.AI_MAX_CHARS


# --- 花費記帳（2026-10-27）：截圖工具的 API 花費也記進 API值班 帳本 ---

def test_cost_usd_sonnet():
    usage = {"input_tokens": 1_000_000, "output_tokens": 100_000}
    assert claude_ai.cost_usd("claude-sonnet-5-5", usage) == pytest.approx(3.0)


def test_cost_usd_cache_and_unknown_model():
    usage = {"input_tokens": 0, "cache_read_input_tokens": 1_000_000, "output_tokens": 0}
    assert claude_ai.cost_usd("claude-haiku-5-5", usage) == pytest.approx(0.01)
    assert claude_ai.cost_usd("不認得的模型", {"output_tokens": 1_000_000}) == pytest.approx(10.0)


def test_record_cost_appends_row(tmp_path):
    ledger = tmp_path / "帳本.csv"
    ledger.write_text("﻿日期,任務,花費美元,狀態,模式\r\n", encoding="utf-8")
    claude_ai.record_cost("claude-sonnet-5-5", {"input_tokens": 1000, "output_tokens": 500}, str(ledger))
    import csv
    with open(ledger, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1
    assert rows[0]["任務"] == "截圖工具" and rows[0]["花費美元"] == "0.0070"
    assert rows[0]["模式"] == "正式"


def test_record_cost_creates_ledger_with_header(tmp_path):
    """新電腦還沒有帳本：第一次用就建立（原本不存在就永遠不記，踩坑 92）"""
    import csv
    ledger = tmp_path / "新帳本.csv"
    for _ in range(2):
        claude_ai.record_cost("claude-sonnet-5-5", {"output_tokens": 1000}, str(ledger))
    with open(ledger, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["花費美元"] for r in rows] == ["0.0100", "0.0100"] and rows[0]["日期"]
    claude_ai.record_cost("claude-sonnet-5-5", {"output_tokens": 1}, str(tmp_path / "沒有這個資料夾" / "x.csv"))  # 寫不進去也不能出錯


def test_fake_post_does_not_touch_real_ledger(counter):
    before = os.path.getsize(claude_ai.LEDGER_FILE) if os.path.exists(claude_ai.LEDGER_FILE) else None
    claude_ai.rewrite_text("潤稿", "文字", FAKE_KEY, post=_ok("好"), counter=counter)
    after = os.path.getsize(claude_ai.LEDGER_FILE) if os.path.exists(claude_ai.LEDGER_FILE) else None
    assert before == after


# --- edit_image 測試 ---

def _png_100x80():
    """產生 100×80 的純色 PNG bytes，供 edit_image 測試用"""
    buf = io.BytesIO()
    Image.new("RGB", (100, 80), (200, 200, 200)).save(buf, format="PNG")
    return buf.getvalue()


def test_edit_image_system_prompt_contains_dimensions_and_kinds(counter):
    """_EDIT_SYSTEM 要把圖片寬高、四種 kind 及 mosaic 敏感說明都帶進 system prompt"""
    captured = {}

    def post(body, key):
        captured["system"] = body.get("system", "")
        return {"content": [{"type": "text", "text": '[{"kind":"brightness","factor":1.2}]'}]}

    claude_ai.edit_image("測試", _png_100x80(), 100, 80, FAKE_KEY,
                         post=post, counter=counter)

    sys = captured["system"]
    assert "100" in sys and "80" in sys, "system prompt 應包含圖片寬高"
    for kind in ("text", "rect", "arrow", "mosaic"):
        assert kind in sys, f"system prompt 應包含 kind: {kind}"
    assert "敏感" in sys, "mosaic 說明應包含「敏感」"


def test_edit_image_returns_ops_on_valid_json(counter):
    """Claude 回傳合法 JSON 陣列時，edit_image 應回傳對應的 ops 清單"""
    ops_json = json.dumps([
        {"kind": "rect",  "box": [10, 10, 50, 40], "color": "#FF3B30", "width": 6},
        {"kind": "arrow", "line": [5, 5, 80, 60],  "color": "#FF3B30", "width": 6},
        {"kind": "text",  "pos": [20, 30], "text": "標注", "color": "#FF3B30", "size": 34},
    ])
    result = claude_ai.edit_image(
        "加框和箭頭", _png_100x80(), 100, 80, FAKE_KEY,
        post=_ok(ops_json), counter=counter,
    )
    assert len(result) == 3
    assert result[0]["kind"] == "rect"
    assert result[1]["kind"] == "arrow"
    assert result[2]["kind"] == "text"
    assert result[2]["text"] == "標注"


def test_edit_image_empty_reply_raises_with_ai_text(counter):
    """Claude 回空陣列或動作全被濾掉時要丟 AIError 並帶出原話，不能只顯示「沒找到」"""
    with pytest.raises(claude_ai.AIError) as exc:
        claude_ai.edit_image("指令看不懂", _png_100x80(), 100, 80, FAKE_KEY,
                             post=_ok("[]"), counter=counter)
    assert "[]" in str(exc.value)
    with pytest.raises(claude_ai.AIError) as exc:
        claude_ai.edit_image("調亮", _png_100x80(), 100, 80, FAKE_KEY,
                             post=_ok('[{"kind":"brightness","strength":"high"}]'), counter=counter)
    assert "strength" in str(exc.value)


def test_edit_image_accepts_value_instead_of_factor(counter):
    """AI 有時把 factor 寫成 value，也要接受"""
    result = claude_ai.edit_image("調亮一點", _png_100x80(), 100, 80, FAKE_KEY,
                                  post=_ok('[{"kind":"brightness","value":1.3}]'), counter=counter)
    assert result == [{"kind": "brightness", "factor": 1.3}]


def test_edit_image_prompt_forbids_empty_array(counter):
    """提示要明講整張圖的調整不必找位置、不要回空陣列"""
    captured = {}

    def post(body, key):
        captured["system"] = body["system"]
        return {"content": [{"type": "text", "text": '[{"kind":"brightness","factor":1.2}]'}]}

    claude_ai.edit_image("調亮一點", _png_100x80(), 100, 80, FAKE_KEY, post=post, counter=counter)
    assert "不要回傳空陣列" in captured["system"]


def test_edit_image_raises_with_reply_on_json_parse_failure(counter):
    """Claude 回傳無法解析的字串時，要丟 AIError 並帶出 AI 原話，使用者才知道原因"""
    with pytest.raises(claude_ai.AIError) as exc:
        claude_ai.edit_image("加標注", _png_100x80(), 100, 80, FAKE_KEY,
                             post=_ok("我沒辦法幫你做這件事"), counter=counter)
    assert "我沒辦法幫你做這件事" in str(exc.value)


def test_edit_image_parses_array_surrounded_by_prose(counter):
    """AI 在 JSON 前後多講話時，仍要抓得到陣列"""
    reply = '好的，以下是結果：\n[{"kind":"rect","box":[1,1,20,20]}]\n希望有幫助'
    result = claude_ai.edit_image("加框", _png_100x80(), 100, 80, FAKE_KEY,
                                  post=_ok(reply), counter=counter)
    assert [op["kind"] for op in result] == ["rect"]


def test_edit_image_note_becomes_error_with_reason(counter):
    """AI 回 note 表示做不到，要把原因丟出來"""
    reply = json.dumps([{"kind": "note", "text": "無法去背，只能裁切或調色"}])
    with pytest.raises(claude_ai.AIError) as exc:
        claude_ai.edit_image("幫我去背", _png_100x80(), 100, 80, FAKE_KEY,
                             post=_ok(reply), counter=counter)
    assert "無法去背" in str(exc.value)


def test_edit_image_validates_adjust_actions(counter):
    """修圖動作：角度取最近的 90 度、係數夾在 0~3、翻轉方向不對或裁切太小就丟掉"""
    reply = json.dumps([
        {"kind": "rotate", "angle": 85},
        {"kind": "brightness", "factor": 9},
        {"kind": "saturation", "factor": -1},
        {"kind": "flip", "dir": "diagonal"},
        {"kind": "crop", "box": [10, 10, 12, 12]},
        {"kind": "crop", "box": [90, 70, 10, 5]},
        {"kind": "blur", "radius": 999},
    ])
    result = claude_ai.edit_image("修圖", _png_100x80(), 100, 80, FAKE_KEY,
                                  post=_ok(reply), counter=counter)
    assert result == [
        {"kind": "rotate", "angle": 90},
        {"kind": "brightness", "factor": 3.0},
        {"kind": "saturation", "factor": 0.0},
        {"kind": "crop", "box": (10.0, 5.0, 90.0, 70.0)},
        {"kind": "blur", "box": None, "radius": 50.0},
    ]


def test_edit_image_fixes_bad_color_and_reversed_box(counter):
    """顏色不是 #RRGGBB 換成預設紅色；框的座標寫反要排正，否則畫圖會出錯"""
    reply = json.dumps([{"kind": "rect", "box": [60, 50, 10, 5], "color": "紅色"}])
    result = claude_ai.edit_image("加框", _png_100x80(), 100, 80, FAKE_KEY,
                                  post=_ok(reply), counter=counter)
    assert result[0]["color"] == "#FF3B30"
    assert result[0]["box"] == (10.0, 5.0, 60.0, 50.0)


def test_edit_image_filters_invalid_kind(counter):
    """非法 kind（如 'circle'）應被過濾掉，合法的 kind 留著"""
    ops_json = json.dumps([
        {"kind": "circle", "cx": 50, "cy": 40, "r": 20},
        {"kind": "rect", "box": [0, 0, 30, 20], "color": "#FF3B30", "width": 4},
    ])
    result = claude_ai.edit_image(
        "加圓圈", _png_100x80(), 100, 80, FAKE_KEY,
        post=_ok(ops_json), counter=counter,
    )
    assert len(result) == 1
    assert result[0]["kind"] == "rect"


def test_edit_image_clamps_coordinates_to_image_bounds(counter):
    """座標超出圖片邊界時應被 clamp 進來，不拋例外"""
    ops_json = json.dumps([
        {"kind": "rect",  "box": [-50, -20, 999, 888], "color": "#FF3B30", "width": 4},
        {"kind": "text",  "pos": [-5, 200], "text": "hi", "color": "#FF3B30", "size": 22},
        {"kind": "mosaic","box": [10, 10, 200, 150], "color": "#000000", "width": 1},
    ])
    result = claude_ai.edit_image(
        "加標注", _png_100x80(), 100, 80, FAKE_KEY,
        post=_ok(ops_json), counter=counter,
    )
    assert len(result) == 3
    rx0, ry0, rx1, ry1 = result[0]["box"]
    assert rx0 >= 0 and ry0 >= 0
    assert rx1 <= 100 and ry1 <= 80
    tx, ty = result[1]["pos"]
    assert tx >= 0 and ty >= 0
    assert tx <= 99 and ty <= 79
    mx0, my0, mx1, my1 = result[2]["box"]
    assert mx1 <= 100 and my1 <= 80


def test_edit_image_parses_json_inside_markdown_code_fence(counter):
    """Claude 有時把 JSON 包在 ```json ... ``` 裡，edit_image 應能正確解析"""
    ops_json = json.dumps([
        {"kind": "rect", "box": [5, 5, 40, 30], "color": "#FF3B30", "width": 4},
    ])
    fenced = f"```json\n{ops_json}\n```"
    result = claude_ai.edit_image(
        "加框", _png_100x80(), 100, 80, FAKE_KEY,
        post=_ok(fenced), counter=counter,
    )
    assert len(result) == 1
    assert result[0]["kind"] == "rect"


def test_edit_image_clamps_arrow_coordinates_to_image_bounds(counter):
    """arrow 的四個端點座標超出圖片邊界時也應被 clamp"""
    ops_json = json.dumps([
        {"kind": "arrow", "line": [-30, -10, 999, 888], "color": "#FF3B30", "width": 4},
    ])
    result = claude_ai.edit_image(
        "加箭頭", _png_100x80(), 100, 80, FAKE_KEY,
        post=_ok(ops_json), counter=counter,
    )
    assert len(result) == 1
    ax0, ay0, ax1, ay1 = result[0]["line"]
    assert ax0 >= 0 and ay0 >= 0, "起點不得為負"
    assert ax1 <= 99 and ay1 <= 79, "終點不得超出圖片"


def test_edit_image_clamps_multiple_arrows_independently(counter):
    """多條 arrow 各自 clamp，互不干擾（原本的 _cx/_cy 定義在迴圈內，確認移出後行為正確）"""
    ops_json = json.dumps([
        {"kind": "arrow", "line": [-10, -5, 50, 40],    "color": "#FF3B30", "width": 4},
        {"kind": "arrow", "line": [200, 300, 999, 888],  "color": "#00FF00", "width": 2},
        {"kind": "arrow", "line": [10, 10, 30, 30],      "color": "#0000FF", "width": 6},
    ])
    result = claude_ai.edit_image(
        "三條箭頭", _png_100x80(), 100, 80, FAKE_KEY,
        post=_ok(ops_json), counter=counter,
    )
    assert len(result) == 3

    ax0, ay0, ax1, ay1 = result[0]["line"]
    assert ax0 >= 0 and ay0 >= 0
    assert ax1 <= 99 and ay1 <= 79

    bx0, by0, bx1, by1 = result[1]["line"]
    assert bx0 <= 99 and by0 <= 79
    assert bx1 <= 99 and by1 <= 79

    cx0, cy0, cx1, cy1 = result[2]["line"]
    assert cx0 == 10.0 and cy0 == 10.0
    assert cx1 == 30.0 and cy1 == 30.0, "範圍內的座標不應被改動"


def test_edit_image_raises_on_empty_instruction(counter):
    """空指令應立刻拋 AIError，不呼叫 API"""
    called = []
    def post(body, key):
        called.append(True)
        return {"content": [{"type": "text", "text": "[]"}]}

    with pytest.raises(claude_ai.AIError):
        claude_ai.edit_image("   ", _png_100x80(), 100, 80, FAKE_KEY,
                             post=post, counter=counter)
    assert not called, "空指令不應呼叫 API"
