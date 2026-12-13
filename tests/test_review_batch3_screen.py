"""整套審查第三批（2026-12-13，踩坑 94、95）：編輯與框選畫面的邊界情況、外面回來的東西可能是壞的。"""
import http.client
import importlib.util
import json
import os
import sys
import threading
import time
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path[:0] = [HERE, os.path.join(HERE, 'lib')]
spec = importlib.util.spec_from_file_location("截圖_review3_screen", os.path.join(HERE, "工具列.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
import AI對話  # noqa: E402
import claude_ai  # noqa: E402
import patch_ime_corrections  # noqa: E402
import yt_digest  # noqa: E402
import 圖片標注  # noqa: E402
import 字幕工具  # noqa: E402
import 編輯畫面  # noqa: E402
import 螢幕視窗  # noqa: E402
import 選取畫面  # noqa: E402
import 釘圖  # noqa: E402


@pytest.fixture
def root():
    r = tk.Tk()
    r.withdraw()
    yield r
    r.destroy()


# --- 踩坑 94：編輯畫面 ---

def bare_editor(**attrs):
    e = 編輯畫面.Editor.__new__(編輯畫面.Editor)
    e.__dict__.update(attrs)
    return e


@pytest.fixture
def ed():
    return bare_editor(base=Image.new("RGB", (400, 400), "white"), ops=[], _undo_stack=[], selected_idx=0, s=1.0, tool="select",
                       color="#FF3B30", width=6, cur=None, temp=None, _text_entry=None, _sel_drag_last=None,
                       _sel_resize_handle=None, _sel_changed=False, redraw=lambda: None,
                       canvas=SimpleNamespace(focus_set=lambda: None))


def at(x, y):
    return SimpleNamespace(x=x, y=y)


def stroke(kind, points, width=12):
    return {"kind": kind, "points": points, "color": "#FF3B30", "width": width}


@pytest.mark.parametrize("kind", ["pen", "marker", "mosaic_pen"])
def test_single_point_stroke_can_be_selected(ed, kind):
    ed.ops = [stroke(kind, [(100, 100)])]
    assert ed._hit_test(103, 100) == 0 and ed._hit_test(300, 300) is None


def test_hit_area_and_frame_match_painted_width(ed):
    ed.ops = [stroke("mosaic_pen", [(100, 100), (200, 100)])]  # 畫出來 72 像素粗
    assert ed._hit_test(150, 134) == 0
    assert ed._op_bbox(ed.ops[0]) == (64, 64, 236, 136)


def test_marker_single_point_is_visible():
    img = 圖片標注.render_ops(Image.new("RGB", (100, 100), "white"), [stroke("marker", [(50, 50)], 6)])
    assert img.getpixel((50, 50)) != (255, 255, 255) and img.getpixel((80, 80)) == (255, 255, 255)


def arrow(*line):
    return {"kind": "arrow", "line": line, "color": "#FF3B30", "width": 6}


@pytest.mark.parametrize("line,handle,want", [
    ((100, 100, 200, 200), "se", (100, 100, 220, 210)),  # 往右下畫：終點在右下
    ((200, 200, 100, 100), "se", (220, 210, 100, 100)),  # 往左上畫：右下是起點
    ((200, 200, 100, 100), "nw", (200, 200, 120, 110)),
    ((200, 100, 100, 200), "ne", (220, 110, 100, 200)),
    ((200, 100, 100, 200), "sw", (200, 100, 120, 210)),
])
def test_arrow_resize_moves_the_grabbed_corner(ed, line, handle, want):
    ed.ops = [arrow(*line)]
    ed._resize_op(0, handle, 20, 10)
    assert ed.ops[0]["line"] == want


@pytest.mark.parametrize("line,handle,dx,dy,want", [
    ((100, 200, 300, 200), "ne", 50, -50, (100, 200, 350, 150)),  # 水平往右：尖端整個跟著走，箭尾不動
    ((300, 200, 100, 200), "se", 50, 50, (350, 250, 100, 200)),   # 水平往左：右邊是箭尾
    ((200, 100, 200, 300), "sw", -50, 50, (200, 100, 150, 350)),  # 垂直往下
    ((200, 300, 200, 100), "ne", 50, -50, (200, 300, 250, 50)),   # 垂直往上
])
def test_flat_arrow_resize_moves_one_end_only(ed, line, handle, dx, dy, want):
    ed.ops = [arrow(*line)]
    ed._resize_op(0, handle, dx, dy)
    assert ed.ops[0]["line"] == want


def test_drag_that_changes_nothing_leaves_no_undo_step(ed):
    ed.ops = [stroke("pen", [(100, 100), (200, 200)], 6)]
    x0, y0 = (int(v) - 5 for v in ed._op_bbox(ed.ops[0])[:2])
    ed.press(at(x0, y0))
    assert ed._sel_resize_handle == "nw"  # 筆畫只有右下角能拉
    ed.drag(at(x0 - 20, y0 - 20))
    ed.release(at(x0 - 20, y0 - 20))
    assert ed._undo_stack == []


def test_arrow_does_not_flip_over(ed):
    ed.ops = [arrow(100, 100, 200, 200)]
    ed._resize_op(0, "se", -500, -500)
    x0, y0, x1, y1 = ed.ops[0]["line"]
    assert x1 > x0 and y1 > y0


def test_stroke_squashed_flat_can_be_pulled_back(ed):
    least = pytest.approx(圖片標注.MIN_OP_SIZE)
    ed.ops = [stroke("pen", [(100, 100), (150, 180), (200, 120)], 6)]
    ed._resize_op(0, "se", -900, -900)
    xs, ys = zip(*ed.ops[0]["points"])
    assert max(xs) - min(xs) == least and max(ys) - min(ys) == least
    ed._resize_op(0, "se", 96, 76)
    assert ed.ops[0]["points"][1] == pytest.approx((150, 180))


def test_slow_drag_resizes_text_the_same_as_fast_drag(ed):
    """一次動 1 像素，拉 20 次：原本每次不到 1 的零頭都捨掉，字完全不會變大"""
    ed.ops = [{"kind": "text", "pos": (50, 50), "text": "字", "color": "#FF3B30", "size": 30}]
    x1, y1 = (int(v) + 5 for v in ed._op_bbox(ed.ops[0])[2:])
    ed.press(at(x1, y1))
    assert ed._sel_resize_handle == "se"
    for i in range(1, 21):
        ed.drag(at(x1 + i, y1))
    ed.release(at(x1 + 20, y1))
    assert ed.ops[0]["size"] == 40 and len(ed._undo_stack) == 1


def test_big_capture_is_redrawn_after_shrinking(monkeypatch):
    steps = []
    e = bare_editor(_refit_canvas=lambda: steps.append("縮小"), redraw=lambda: steps.append("重畫"), update_idletasks=lambda: None,
                    winfo_reqheight=lambda: 900, winfo_width=lambda: 500, canvas=SimpleNamespace(winfo_reqheight=lambda: 800),
                    geometry=lambda s: None, lift=lambda: None, focus_force=lambda: None, _bring_to_foreground=lambda: None)
    monkeypatch.setattr(編輯畫面, "monitor_dpi_at_cursor", lambda: 96)
    e._place_window(SimpleNamespace(left=0, top=0, right=1000, bottom=800), 1000, 800)
    assert steps == ["縮小", "重畫"]


@pytest.mark.parametrize("pos,moved", [((900, 100), True), ((100, 700), True), ((100, 100), False),
                                       ((2100, 100), False), ((2900, 100), True)])
def test_rotated_window_stays_on_screen(monkeypatch, pos, moved):
    placed = []
    e = bare_editor(update_idletasks=lambda: None, winfo_reqwidth=lambda: 300, winfo_reqheight=lambda: 400,
                    winfo_x=lambda: pos[0], winfo_y=lambda: pos[1], geometry=placed.append)
    monkeypatch.setattr(編輯畫面, "monitor_dpi_at_cursor", lambda: 96)
    left = 2000 if pos[0] >= 2000 else 0  # 兩個螢幕：看視窗現在在哪一個

    def monitor(x, y):
        at_left = 2000 if x >= 2000 else 0
        return SimpleNamespace(rcWork=SimpleNamespace(left=at_left, top=0, right=at_left + 1000, bottom=800))
    monkeypatch.setattr(編輯畫面, "monitor_info_at", monitor)
    e._keep_in_work()
    assert bool(placed) is moved
    if placed:
        assert left <= int(placed[0].split("+")[1]) <= left + 700


def test_ai_edit_answer_for_an_old_image_is_dropped(monkeypatch):
    titles, polls, go = [], [], threading.Event()
    e = bare_editor(base=Image.new("RGB", (40, 20), "white"), ops=[], _commit_text=lambda: None, winfo_exists=lambda: True,
                    _ai_entry=Mock(get=lambda: "把標題圈起來"), _ai_send_btn=Mock(cget=lambda k: "送出"), title=titles.append,
                    after=lambda ms, f: polls.append(f), _apply_actions=lambda *a: pytest.fail("位置是舊圖的，不能套用"))
    monkeypatch.setattr(編輯畫面.claude_ai, "load_api_key", lambda: "k")
    monkeypatch.setattr(編輯畫面.claude_ai, "edit_image",
                        lambda *a: go.wait(2) and [{"kind": "rect", "box": (1, 1, 9, 9), "color": "#FF3B30", "width": 3}])
    e._ai_edit()
    e.base = e.base.rotate(90, expand=True)
    go.set()
    end = time.time() + 2
    while not titles and time.time() < end:
        time.sleep(0.01)
        polls.pop(0)()
    assert "再送一次" in titles[0]


# --- 踩坑 94：框選、工具列、釘圖 ---

def size_label_y(root, box):
    canvas = tk.Canvas(root)
    s = SimpleNamespace(canvas=canvas, vx=0, vy=0, full=Image.new("RGB", (300, 200)), crop_id=None, rect_id=None, size_id=None, crop_img=None)
    選取畫面.Selector._draw_selection(s, *box)
    return canvas.coords(s.size_id)[1]


def test_size_label_is_always_on_screen(root, monkeypatch):
    screen = SimpleNamespace(top=0, bottom=200)
    monkeypatch.setattr(選取畫面, "monitor_info_at", lambda x, y: SimpleNamespace(rcMonitor=screen))
    assert size_label_y(root, (10, 100, 90, 150)) == 86   # 平常在框上面
    assert size_label_y(root, (10, 0, 90, 150)) == 164    # 貼上邊：放下面
    assert size_label_y(root, (10, 0, 90, 200)) == 14     # 上下都貼邊：放框裡
    screen.top, screen.bottom = 60, 150                   # 這個螢幕比隔壁矮：上下有看不到的空白區
    assert size_label_y(root, (10, 60, 90, 100)) == 114
    assert size_label_y(root, (10, 60, 90, 150)) == 74


def test_toolbar_is_placed_on_the_monitor_of_the_selection(root, monkeypatch):
    asked = []

    def monitor(x, y):
        asked.append((x, y))
        return SimpleNamespace(rcMonitor=SimpleNamespace(left=-1920, top=0, right=0, bottom=1080))
    monkeypatch.setattr(選取畫面, "monitor_info_at", monitor)
    s = SimpleNamespace(canvas=tk.Canvas(root), bar=None, bar_id=None, sel_box=(100, 100, 300, 200), vx=-1920, vy=0)
    s._hide_bar = lambda: None
    選取畫面.Selector._show_bar(s)
    assert asked == [(-1720, 150)]


def test_monitor_lookup_really_works(monkeypatch):
    # 別的測試檔各載一次 工具列.py，共用同一個 user32：argtypes 會留著別的 MONITORINFO 類別
    monkeypatch.setattr(螢幕視窗.user32.GetMonitorInfoW, "argtypes", None)
    m = 螢幕視窗.monitor_info_at(1, 1).rcMonitor
    assert m.right > m.left and m.left <= 1 < m.right


def test_unpinning_by_double_click_then_moving_does_not_jump():
    tb = SimpleNamespace(_pinned=True, _dx=5, _dy=5, geometry=Mock())
    mod.Toolbar._drag_start(tb, SimpleNamespace(x_root=50, y_root=50))
    tb._pinned = False
    mod.Toolbar._drag_move(tb, SimpleNamespace(x_root=60, y_root=60))
    mod.Toolbar._drag_move(SimpleNamespace(_pinned=False, geometry=tb.geometry), SimpleNamespace(x_root=60, y_root=60))
    tb.geometry.assert_not_called()


def test_record_button_stops_when_ffmpeg_just_died():
    """ffmpeg 剛自己結束、還沒收尾的半秒內按錄影：是收尾，不能再開一支蓋掉"""
    tb = SimpleNamespace(rec_busy=False, rec_since=1.0, region_rec=SimpleNamespace(is_recording=lambda: False),
                         capture=Mock(), toggle_record=Mock())
    mod.Toolbar.record_button(tb)
    tb.toggle_record.assert_called_once_with()
    tb.capture.assert_not_called()


def test_pin_save_works_without_default_folder(monkeypatch, tmp_path):
    def denied(*a, **k):
        raise PermissionError("不能建")
    out = tmp_path / "圖.png"
    monkeypatch.setattr(釘圖.os, "makedirs", denied)
    monkeypatch.setattr(釘圖, "log", lambda t: None)
    monkeypatch.setattr(釘圖.filedialog, "asksaveasfilename", lambda **k: str(out))
    釘圖.PinWindow.save_as(SimpleNamespace(_save_dir=None, img=Image.new("RGB", (5, 5))))
    assert out.exists()


def test_pin_alt_f4_frees_the_image(root):
    win = 釘圖.PinWindow(root, Image.new("RGB", (5, 5)), (-30000, -30000), focus=False)
    root.tk.call(win.protocol("WM_DELETE_WINDOW"))
    assert win.img is None


# --- 踩坑 95：外面回來的東西可能是壞的 ---

@pytest.mark.parametrize("url,want", [
    ("https://example.com/新聞?q=台北", "https://example.com/%E6%96%B0%E8%81%9E?q=%E5%8F%B0%E5%8C%97"),
    ("https://example.com/%E6%96%B0?a=1&b=2#x", "https://example.com/%E6%96%B0?a=1&b=2"),
    ("http://台灣.tw:8080/a", "http://xn--kpry57d.tw:8080/a"),
])
def test_chinese_url(url, want):
    assert AI對話.ascii_url(url) == want


@pytest.mark.parametrize("content", ["[1, 2]", '{"2026-12-13": "壞"}', "壞掉", '{"2026-12-13": null}'])
def test_broken_usage_file_starts_over(tmp_path, content):
    path = tmp_path / "用量.json"
    path.write_text(content, encoding="utf-8")
    assert claude_ai.check_and_count(str(path), today="2026-12-13") == 1
    assert json.loads(path.read_text(encoding="utf-8")) == {"2026-12-13": 1}


def test_usage_counts_every_call_from_many_threads(tmp_path):
    path = str(tmp_path / "用量.json")
    threads = [threading.Thread(target=lambda: [claude_ai.check_and_count(path, today="d") for _ in range(10)]) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with open(path, encoding="utf-8") as f:
        assert json.load(f) == {"d": 50}


def raising(ex):
    def post(*a, **k):
        raise ex
    return post


@pytest.mark.parametrize("post", [raising(http.client.IncompleteRead(b"")), raising(json.JSONDecodeError("x", "", 0)),
                                  lambda *a, **k: ["不是物件"]])
def test_broken_ai_answer_is_a_readable_error(post):
    with pytest.raises(claude_ai.AIError, match="不完整"):
        claude_ai.rewrite_text("潤稿", "內容", "k", post=post, counter=lambda: 1)


@pytest.mark.parametrize("answer", [{}, {"content": None}, {"content": [None]}, {"content": [{"type": "text", "text": None}]}])
def test_ai_answer_with_missing_parts_is_a_readable_error(answer):
    with pytest.raises(claude_ai.AIError, match="不完整"):
        claude_ai.rewrite_text("潤稿", "內容", "k", post=lambda *a, **k: answer, counter=lambda: 1)


def test_real_post_survives_non_object_answer(monkeypatch):
    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self):
            return b"null"
    monkeypatch.setattr(claude_ai.urllib.request, "urlopen", lambda *a, **k: Reply())
    monkeypatch.setattr(claude_ai, "record_cost", lambda *a, **k: pytest.fail("沒有用量可以記"))
    assert claude_ai._http_post({}, "k") is None


@pytest.mark.parametrize("models,answer", [(None, {}), ({"models": [{}, None]}, {}), ("好", None), ("好", {"candidates": [None]}),
                                           ("好", {"candidates": [{"content": {"parts": [{"text": None}]}}]})])
def test_google_answer_with_missing_parts_is_a_readable_error(models, answer):
    with pytest.raises(yt_digest.YTError, match="不完整"):
        yt_digest.digest("u", "k", lambda m, *a: (MODELS if models == "好" else models) if m == "GET" else answer)


def test_missing_key_says_which_file():
    with pytest.raises(claude_ai.AIError) as e:
        claude_ai.rewrite_text("潤稿", "內容", None, counter=lambda: 1)
    assert claude_ai.ENV_FILE in str(e.value)
    with pytest.raises(yt_digest.YTError) as e:
        yt_digest.digest("u", None)
    assert yt_digest.ENV_FILE in str(e.value)


def pick(*names):
    models = {"models": [{"name": f"models/{n}", "supportedGenerationMethods": ["generateContent"]} for n in names]}
    return yt_digest.pick_model("k", lambda *a: models)


def test_stable_video_model_is_preferred():
    assert pick("gemini-3.8-flash", "gemini-4.0-flash-preview-09-2026", "gemini-9.0-flash-live",
                "gemini-9.0-flash-native-audio", "gemini-3.5-flash") == "models/gemini-3.8-flash"
    assert pick("gemini-4.0-flash-preview", "gemini-9.0-flash-tts") == "models/gemini-4.0-flash-preview"
    with pytest.raises(yt_digest.YTError):
        pick("gemini-9.0-flash-live")


MODELS = {"models": [{"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]}]}


def test_youtube_notes_leave_out_model_thinking():
    answer = {"candidates": [{"content": {"parts": [{"text": "我先想想", "thought": True}, {"text": "重點"}]}}]}
    assert yt_digest.digest("u", "k", lambda m, *a: MODELS if m == "GET" else answer)[0] == "重點"


@pytest.mark.parametrize("ex", [http.client.IncompleteRead(b""), json.JSONDecodeError("x", "", 0)])
def test_broken_google_answer_is_a_readable_error(ex):
    with pytest.raises(yt_digest.YTError, match="不完整"):
        yt_digest.digest("u", "k", raising(ex))


def test_subtitles_use_absolute_paths(tmp_path, monkeypatch, capsys):
    """燒字幕在暫存資料夾裡執行 ffmpeg，相對路徑到那裡就找不到"""
    (tmp_path / "a.mp4").write_bytes(b"x")
    monkeypatch.chdir(tmp_path)
    burned = []
    monkeypatch.setattr(字幕工具, "影片大小", lambda *a: (1280, 720))
    monkeypatch.setattr(字幕工具, "有聲音", lambda *a: True)
    monkeypatch.setattr(字幕工具, "辨識", lambda *a: ([(0, 1, "你好")], "zh"))
    monkeypatch.setattr(字幕工具, "燒字幕", lambda ffmpeg, video, srt, out: burned.extend((ffmpeg, video, srt, out)))
    assert 字幕工具.主程式(["a.mp4", "--ffmpeg", "ffmpeg", "--模型", "m"]) == 0
    assert burned[0] == "ffmpeg" and all(os.path.isabs(p) for p in burned[1:])


def test_video_without_sound_is_not_a_failure(monkeypatch, capsys):
    def probe(args, **k):
        return SimpleNamespace(stderr="Stream #0:0: Video: h264, 1280x720")
    assert 字幕工具.有聲音("f", "a.mp4", run=probe) is False
    assert 字幕工具.有聲音("f", "a.mp4", run=lambda *a, **k: SimpleNamespace(stderr="Stream #0:1: Audio: aac")) is True
    with pytest.raises(RuntimeError):  # 打不開不是沒有語音
        字幕工具.有聲音("f", "a.mp4", run=lambda *a, **k: SimpleNamespace(stderr="Invalid data found"))
    monkeypatch.setattr(字幕工具, "影片大小", lambda *a: (1280, 720))
    monkeypatch.setattr(字幕工具, "有聲音", lambda *a: False)
    monkeypatch.setattr(字幕工具, "辨識", lambda *a: pytest.fail("沒有聲音不用辨識"))
    assert 字幕工具.主程式(["a.mp4", "--ffmpeg", "f", "--模型", "m"]) == 0
    assert json.loads(capsys.readouterr().out)["狀態"] == "沒有語音"


def test_ime_patch_skips_words_that_do_not_fit(tmp_path, capsys):
    path = tmp_path / "詞庫.json"
    path.write_text(json.dumps({"_說明": "x", "以經": "已經", "長": "一二三四五六七八九", "空": "", "數": 5, "笑": "😀"},
                               ensure_ascii=False), encoding="utf-8-sig")
    assert patch_ime_corrections.load_corrections(str(path)) == {"以經": "已經"}
    assert "略過" in capsys.readouterr().out
