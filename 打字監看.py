"""打字時自動改錯字（董事長 2026-11-04）：讀輸入框的字，停下來時看前後文，把選錯的同音字換掉。

為什麼不直接記鍵盤：用注音時鍵盤只知道按了哪些注音鍵，不知道最後選了哪個字，所以讀輸入框。
打過的字只放在記憶體；存檔的只有「錯字→正字」的配對，不存句子。密碼欄完全不讀。

只動這種地方（少一項就不動）：
- 可以編輯、不是密碼欄；
- 這一段字是用輸入法打的（貼上的、原本就有的都不碰）；
- 輸入框回報得出「還在選字」，而且現在沒有在選字；
- 改之前重讀一次，字沒變、人也沒有再按鍵。
"""
import faulthandler
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from http.client import HTTPException
from collections import namedtuple

import keys_win
import 打字校對
import 本機設定
import 送出把關
from process_win import release_job, tie_to_parent

HERE = os.path.dirname(os.path.abspath(__file__))
PAUSE = 0.6             # 停手幾秒才檢查
TICK = 0.25             # 閒置時幾秒看一次
TICK_TYPING = 0.1       # 正在打字時看勤一點
STUCK_LIMIT = 30        # 背景工作幾秒沒往下走算卡住（模型第一次載入約 25 秒、請求上限 15 秒，都比它短）
STUCK_CHECK = 5
SEND_MODEL_BUDGET = 1.2  # 送出前超過這麼久就不再問下一句；Enter 最多留 2 秒，要留時間替換
SEND_MODEL_LIMIT = 1.5  # 已經問出去的，送出前最多等到這裡，再久就當沒問到（踩坑 91）
CHAT_TIMEOUT = 15
DOWN_WAIT = 3           # 模型沒開時，幾秒內不再問
LAND_WAIT = 0.3         # 送字出去後最多等幾秒讀回來確認；慢的程式還沒收到就選下一個，字會打到別的地方（踩坑 90）
MAX_FIELD = 20000       # 太長的文件不處理
MIN_HAN = 4             # 太短的句子看不出前後文
PASTE_MIN_HAN = 6       # 沒在選字時一次多出這麼多中文字，當成貼上的（注音選字是邊打邊讀到，不會一次跳這麼多）
IDLE_STOP = 15 * 60     # 模型多久沒用就關掉，把記憶體還回去
IDLE_CHECK = 30         # 模型開著時幾秒看一次有沒有閒置（比 IDLE_STOP 短很多，關掉最多晚 30 秒）
RETRY_WAIT = 5 * 60     # 模型啟動失敗後多久才再試
LOAD_WAIT = 90          # 等模型載入幾秒：剛開機檔案不在記憶體，實測要 54 秒；原本 20 秒會被判失敗
UIA_TIMEOUT_MS = 2000   # 讀輸入框最多等幾毫秒：對方程式沒回應時不能整個卡住（11/05 00:35 卡在讀取 30 秒以上）
LOG_FILE = os.path.join(HERE, "打字校對紀錄.txt")
MODEL_EXE = 本機設定.設定["打字模型程式"]
MODEL_FILE = 本機設定.設定["打字模型檔"]
MODEL_PORT = 18091

Field = namedtuple("Field", "key text composing has_selection")
_HAN = re.compile(r"[\u4e00-\u9fff]")


def inserted_part(old: str, new: str) -> str:
    """new \u6bd4 old \u591a\u653e\u9032\u4f86\u7684\u90a3\u4e00\u6bb5\uff1a\u53bb\u6389\u524d\u5f8c\u76f8\u540c\u7684\u90e8\u5206\uff08\u53cd\u767d\u5f8c\u8cbc\u4e0a\uff1d\u820a\u7684\u90a3\u6bb5\u88ab\u6574\u6bb5\u63db\u6389\uff09"""
    n = min(len(old), len(new))
    head = 0
    while head < n and old[head] == new[head]:
        head += 1
    tail = 0
    while tail < n - head and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    return new[head:len(new) - tail]


class LocalModel:
    """自己開一支只用 CPU 的 llama-server；不碰 18080 的大模型（它只有一個座位，還要搶顯卡）"""

    def __init__(self, exe=MODEL_EXE, model=MODEL_FILE, port=MODEL_PORT, clock=time.monotonic):
        self.exe, self.model, self.port, self.clock = exe, model, port, clock
        self.proc = None
        self.job = None
        self._job_lock = threading.Lock()  # 閒置檢查和下一次啟動可能同時叫 stop：同一個代號只能還一次
        self._start_lock = threading.Lock()
        self._idle_thread = None
        self.last_used = 0.0
        self.down_until = 0.0  # 剛問過沒開：一句話有好幾段，不能每一段都再白等一次連線
        self.retry_at = 0.0  # 啟動失敗後先別再試：每次都等 20 秒，打字時會一直白等

    def _healthy(self, timeout=1.0) -> bool:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=timeout) as r:
                return r.status == 200
        except (OSError, HTTPException):
            return False

    def available(self) -> bool:
        return os.path.exists(self.exe) and os.path.exists(self.model)

    def _ensure(self):
        if self._healthy():
            return
        with self._start_lock:
            self._ensure_locked()

    def _ensure_locked(self):
        if self._healthy():
            return
        if not self.available():
            raise OSError("找不到校對模型")
        if self.clock() < self.retry_at:
            raise OSError("校對模型剛啟動失敗，稍後再試")
        self.stop()
        self.last_used = time.monotonic()  # 先記時間：正在載入不算閒置，否則會被閒置檢查當場關掉
        proc = self.proc = subprocess.Popen(
            [self.exe, "-m", self.model, "--host", "127.0.0.1", "--port", str(self.port), "-ngl", "0", "-t", "6",
             "-c", "2048", "-np", "1", "--no-webui"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        self.job = tie_to_parent(self.proc)
        self._start_idle_watch()
        end = time.monotonic() + LOAD_WAIT
        while time.monotonic() < end:
            if self._healthy():
                return
            if self.proc is not proc:  # 載入途中被關掉（工具列要結束、使用者關掉開關）：不是壞掉，不用等重試時間
                raise OSError("校對模型啟動到一半被關掉")
            if proc.poll() is not None:
                break  # 一啟動就掛掉（檔案壞、記憶體不夠）：再等也不會好
            time.sleep(0.3)
        self.stop()
        self.retry_at = self.clock() + RETRY_WAIT
        raise OSError("校對模型啟動失敗或逾時")

    def ensure_ready(self):
        """模型沒開就開、等它載入（可能要一分鐘）；只能在背景呼叫，不能在打字那條路上"""
        self._ensure()
        self.down_until = 0.0
        self.last_used = time.monotonic()

    def chat_when_ready(self, messages, max_tokens) -> str:
        """給背景工作（錯字學習）用：先等模型開好再問"""
        self.ensure_ready()
        return self.chat(messages, max_tokens)

    def chat(self, messages, max_tokens, deadline=None) -> str:
        """給打字改字用：模型沒開好就馬上放棄、先只用詞庫，不能讓打字卡住（11/06 22:42 卡了 53 秒）。
        deadline＝最晚等到什麼時候（time.monotonic）"""
        now = time.monotonic()
        if deadline is not None and now >= deadline:
            raise OSError("來不及問校對模型")
        if now < self.down_until:
            raise OSError("校對模型剛才沒開")
        if not self._healthy(1.0 if deadline is None else min(1.0, deadline - now)):  # 沒開時連線會等滿這個時間
            self.down_until = time.monotonic() + DOWN_WAIT
            raise OSError("校對模型沒開或正在啟動")
        self.last_used = time.monotonic()
        wait = CHAT_TIMEOUT if deadline is None else min(CHAT_TIMEOUT, deadline - time.monotonic())
        if wait <= 0:
            raise OSError("來不及問校對模型")
        body = json.dumps({"messages": messages, "temperature": 0, "max_tokens": max_tokens}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", body,
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=wait) as r:
                return json.load(r)["choices"][0]["message"]["content"].strip()
        except HTTPException as ex:  # 回到一半斷線：跟連不上一樣處理
            raise OSError("校對模型回應中斷") from ex

    def stop(self):
        if self.proc is not None:
            try:
                self.proc.terminate()
            except OSError:
                pass  # 已經結束了
            self.proc = None
        with self._job_lock:
            job, self.job = self.job, None
        release_job(job)  # 原本只設成 None，代號要等工具列結束才還，模型每關一次多留一個（2026-12-02）

    def stop_if_idle(self, now=None):
        now = time.monotonic() if now is None else now
        if self.proc is not None and now - self.last_used > IDLE_STOP:
            self.stop()

    def _start_idle_watch(self):
        """模型開著就自己看閒置：關掉打字改錯字後，錯字學習還是會把模型叫起來，
        原本只有打字監看的迴圈會關它，迴圈停了就沒人關（踩坑 58）。模型關掉這條就結束"""
        if self._idle_thread is not None and self._idle_thread.is_alive():
            return

        def run():
            while self.proc is not None:
                time.sleep(IDLE_CHECK)
                self.stop_if_idle()
        self._idle_thread = threading.Thread(target=run, daemon=True)
        self._idle_thread.start()


class TypingWatch:
    """判斷什麼時候該檢查、該改；不直接碰系統，ui 和 corrector 由外面傳入，方便測試"""

    def __init__(self, ui, corrector, notify, clock=time.monotonic, pause=PAUSE, gate=None, quick=None):
        self.ui, self.corrector, self.notify, self.clock, self.pause = ui, corrector, notify, clock, pause
        self.quick = quick or (lambda text: text)  # 只查詞庫、不問模型：很短的詞，或 Enter 留住快到時間時用
        self.on_self_fix = lambda old, new: None   # 人自己改過字時通知（給錯字學習）
        self.stable_text = None                    # 上一次檢查時的字，用來比對人有沒有自己改字
        self.gate = gate
        self.key = None
        self.text = ""
        self.checked = set()
        self.used_ime = False
        self.dirty = False
        self.changed_at = 0.0
        self.last_input = None
        self.rejected = set()   # 董事長用 Ctrl+Z 退回的改法，之後不要再改一次
        self.undo_text = None   # 改字前的整段文字：字變回這樣就是被復原了
        self.undo_pairs = []
        self.undo_key = None    # 是哪個輸入框；別的輸入框剛好有一樣的字不算復原
        self.committed = None   # 按 Enter 確定選字時的（輸入框, 裡面的字）
        self.model_deadline = None  # 送出前問模型最晚等到什麼時候；平常不限

    def _reset(self):
        self.key, self.text, self.used_ime, self.dirty = None, "", False, False
        self.checked = set()
        self.stable_text = None  # 換了地方，上一則的字不能拿來跟下一則比（踩坑 39）

    def _mark_all_checked(self, text):
        self.checked.update(text[s:e] for s, e in 打字校對.sentences(text))

    def step(self):
        try:
            self._step()
        finally:
            if self.gate is not None:
                self.gate.active = self.used_ime

    def _handle_held_enter(self, field, stamp):
        """Enter 被留住：還在選字就馬上放行（這個 Enter 是確定選字）；已確定就先改字再放行送出"""
        started = time.monotonic()
        step = "沒有輸入框"
        try:
            if field is None or field.key != self.key:
                return
            if field.composing:
                step = "選字中，放行確定"
                self.committed = (field.key, field.text)  # 這個 Enter 確定選字；之後字沒變就算已確定
                return
            if field.has_selection or not self.used_ime:
                step = "有反白或不是注音打的，直接放行"
                return
            self.text = field.text
            step = "送出前檢查"
            self._check(field, stamp, sending=True)
            self.stable_text = None  # 這則要送出了；下一則不能拿來比（送出到開始打下一則之間不一定讀得到清空）
            return True
        finally:
            self.gate.release()
            write_note(f"Enter 留住：{step}，{time.monotonic() - started:.2f} 秒")

    def _read(self):
        """輸入框的「選字中」在按 Enter 確定後不會更新（23:04:59 確定後連續 4 秒都還回報選字中，直到字清空）。
        所以按過確定、字又沒變，就算已確定"""
        field = self.ui.read()
        if field is None or self.committed is None:
            return field
        if (field.key, field.text) != self.committed:
            self.committed = None  # 字動過了：之後又打出一樣的字，是新的選字，不能還當成已確定
            return field
        return field._replace(composing=False)

    def _step(self):
        stamp = self.ui.input_stamp()
        holding = self.gate is not None and self.gate.holding
        if stamp == self.last_input and not self.dirty and not holding:
            return  # 沒人碰鍵盤滑鼠就不讀，平常幾乎不耗資源
        self.last_input = stamp
        field = self._read()
        if holding:
            handled = self._handle_held_enter(field, stamp)
            if handled:  # 字可能剛改過，手上這份已經是舊的；不能拿來比對，否則會把工具自己改的當成人按復原
                return
        if field is None:
            if self.key is not None:
                write_note(f"讀不到輸入框（原本打字中={self.used_ime}）")
            self._reset()
            return
        now = self.clock()
        if field.key != self.key:  # 換了輸入框：裡面原本的字都不動
            write_note(f"換輸入框：{len(field.text)} 字當成原本就有，選字中={field.composing}")
            self.key, self.text, self.used_ime, self.dirty = field.key, field.text, field.composing, field.composing
            self.checked = set()
            self.stable_text = None
            self._mark_all_checked(field.text)
            self.changed_at = now
            return
        if field.composing:
            self.used_ime, self.dirty, self.text, self.changed_at = True, True, field.text, now
            return
        if field.text != self.text:
            if field.text == self.undo_text and field.key == self.undo_key:
                self.rejected.update(self.undo_pairs)
                self.undo_text, self.undo_pairs = None, []
            if not field.text.strip():
                # 送出後字被清空：下一則是新的訊息，不能跟上一則比成「自己改字」（踩坑 39：幫我傳一下→幫我存一下被學成錯字）
                self.stable_text = None
            if len(_HAN.findall(inserted_part(self.text, field.text))) >= PASTE_MIN_HAN:
                # 沒在選字、一次放進好幾個中文字＝貼上的。前面打過注音 used_ime 還是 True，
                # 不擋的話貼上的文章會被改（「可以完成」→「可已完成」、「城市」→「程式」，踩坑 39）。
                # 看「新放進來的那一段」，不看總數差：全選貼上是 5 個字換 10 個字，淨增只有 5（踩坑 56）
                self.checked.update(field.text[s:e] for s, e in 打字校對.sentences(field.text)
                                    if field.text[s:e] not in self.text)
                write_note(f"一次多出 {len(field.text) - len(self.text)} 字，當成貼上的，不改")
            self.text, self.dirty, self.changed_at = field.text, True, now
            return
        if not self.dirty or now - self.changed_at < self.pause or self.ui.idle_seconds() < self.pause:
            return
        if not self.used_ime:  # 貼上或打英文：不是這個工具要管的
            self._mark_all_checked(field.text)
            self.dirty = False
            return
        if field.has_selection:
            return
        self._check(field, stamp)

    def _check(self, field, stamp, sending=False):
        """sending＝Enter 留住中：按鍵是我們自己擋下的，時間戳記一定變，不能當成「人又動了」"""
        # 字數一樣但有幾個字不同＝人自己把字改掉了（刪掉重打）。工具自己改的在下面會更新 stable_text，不會算進來
        if self.stable_text and len(self.stable_text) == len(field.text) and self.stable_text != field.text:
            self.on_self_fix(self.stable_text, field.text)
        self.stable_text = field.text
        fixes, added = [], []
        seen = old = short = 0
        started = time.monotonic()
        self.model_deadline = started + SEND_MODEL_LIMIT if sending else None
        for start, end in 打字校對.sentences(field.text):
            seen += 1
            sentence = field.text[start:end]
            if sentence in self.checked:
                old += 1
                continue
            body = sentence.rstrip("。！？!?\n，,、；; 　")
            # 太短看不出前後文，模型幫不上忙，但詞庫還是要查（「宏框」空格分開時只有兩個字）。
            # Enter 最多留 GATE_WAIT 秒：快到了就不再問模型，後面幾段只查詞庫
            too_short = len(_HAN.findall(body)) < MIN_HAN
            short += too_short
            out_of_time = sending and time.monotonic() - started > SEND_MODEL_BUDGET
            fixed = self.quick(body) if too_short or out_of_time else self.corrector(body)
            self.checked.add(sentence)
            added.append(sentence)
            for a, b, new in 打字校對.changes(body, fixed):
                if (body[a:b], new) not in self.rejected:
                    fixes.append((start + a, start + b, body[a:b], new))
        write_note(f"檢查：{len(field.text)} 字切成 {seen} 段，已看過 {old}、太短 {short}、新的 {len(added)}，要改 {len(fixes)} 處")
        if not fixes:
            self.used_ime = self.dirty = False
            return
        latest = self._read()  # 模型想的這段時間人可能又動了：有任何變化就放棄，等下一次停手
        # 送出時 Enter 可能已經因為時間到被放行：那則訊息已經送出去了，再改會改到空的或下一則
        moved = not self.ui.modifiers_released() or (
            not self.gate.holding if sending else self.ui.input_stamp() != stamp)
        if (latest is None or latest.key != field.key or latest.text != field.text or latest.composing
                or latest.has_selection or moved):
            write_note(f"改字取消：找到 {len(fixes)} 處，但輸入框內容或按鍵動過了")
            self.checked.difference_update(added)  # 只退回這次的新句子，原本就在的舊句子還是不能動
            self.text = "" if latest is None else latest.text
            self.changed_at = self.clock()
            return
        done, stopped = [], False
        write_note(f"開始替換 {len(fixes)} 處")
        for start, end, wrong, right in fixes:
            if sending and not self.gate.holding:
                write_note("Enter 已經放行，剩下的不改")
                stopped = True
                break
            replaced = self.ui.replace(start, end, wrong, right)
            if replaced is None:  # 送出去了但讀不回來：對方程式太慢，再往下改會打到別的位置
                write_note("送出的字沒有等到落地，剩下的不改")
                stopped = True
                break
            if replaced:
                done.append((wrong, right))
            else:
                write_note(f"替換失敗：{wrong}→{right}（位置對不上或輸入框不接受）")
        if not stopped:  # 中途停手就別再動游標：晚到的字會打到游標那裡，已經送出的也會被拉回上一行（踩坑 96）
            self.ui.restore_caret()
        write_note(f"替換結束：成功 {len(done)} 處")
        fresh = self.ui.read()
        if fresh is not None and fresh.key == field.key:  # 焦點換到別的輸入框了，那裡的字不是我們改的
            self.text = self.stable_text = fresh.text
            self.committed = (fresh.key, fresh.text)  # 改過字：這段字還是已確定，舊的選字狀態不算
            self._mark_all_checked(fresh.text)
        self.used_ime = self.dirty = False
        self.last_input = self.ui.input_stamp()
        if done:
            self.undo_text, self.undo_pairs, self.undo_key = field.text, done, field.key
            self.notify(done)


def set_uia_timeout(auto, ms=UIA_TIMEOUT_MS) -> bool:
    try:
        auto.ConnectionTimeout = ms
        auto.TransactionTimeout = ms
        return True
    except Exception:
        return False


def create_uia(U, create=None):
    """有時間上限的讀取物件要用 CUIAutomation8 建（實測舊的 CUIAutomation 不支援設定上限）；建不起來退回舊的"""
    import comtypes.client
    create = create or comtypes.client.CreateObject
    try:
        auto = create(U.CUIAutomation8, interface=U.IUIAutomation2)
        return auto, set_uia_timeout(auto)
    except Exception:
        return create(U.CUIAutomation, interface=U.IUIAutomation), False


class WindowsUI:
    """用 Windows 的 UI Automation 讀輸入框；只在背景執行緒裡使用"""

    def __init__(self):
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        self.U = U
        self.auto = create_uia(U)[0]  # 第二個值（有沒有設好時間上限）只給測試核對，這裡用不到
        self._caret = None
        self._key = None  # 上一次讀的是哪個輸入框；替換前要確認焦點還在它上面

    def input_stamp(self):
        return keys_win.last_input_tick()

    def idle_seconds(self) -> float:
        return keys_win.idle_seconds()

    def modifiers_released(self) -> bool:
        return not keys_win.modifier_down()

    def read(self):
        U = self.U
        try:
            element = self.auto.GetFocusedElement()
            if element is None or element.CurrentIsPassword:
                return None
            value = element.GetCurrentPattern(U.UIA_ValuePatternId)
            text_p = element.GetCurrentPattern(U.UIA_TextPatternId)
            edit = element.GetCurrentPattern(U.UIA_TextEditPatternId)
            if not (value and text_p and edit):
                return None
            if value.QueryInterface(U.IUIAutomationValuePattern).CurrentIsReadOnly:
                return None
            text_p = text_p.QueryInterface(U.IUIAutomationTextPattern)
            edit = edit.QueryInterface(U.IUIAutomationTextEditPattern)
            doc = text_p.DocumentRange
            text = doc.GetText(MAX_FIELD)
            if len(text) >= MAX_FIELD:
                return None
            composition = edit.GetActiveComposition()
            # 實測：輸入框空的時候也可能回報一個換行當組字，那不算在選字
            composing = bool(composition and composition.GetText(8).strip())
            selection = text_p.GetSelection()
            has_selection = True  # 不知道游標在哪就當成有反白：改完放不回去，接著打的字會插到句子中間
            self._caret = None
            if selection and selection.Length == 1:
                current = selection.GetElement(0)
                has_selection = bool(current.GetText(1))
                self._caret = self._offset(doc, current)
            self._key = self._element_key(element)
            return Field(self._key, text, composing, has_selection)
        except Exception:  # 對方程式關掉、不支援：當作沒有輸入框，這輪不做事
            return None

    def _offset(self, doc, current) -> int:
        U = self.U
        head = doc.Clone()
        head.MoveEndpointByRange(U.TextPatternRangeEndpoint_End, current, U.TextPatternRangeEndpoint_Start)
        return len(head.GetText(MAX_FIELD))

    @staticmethod
    def _element_key(element):
        return element.CurrentProcessId, tuple(element.GetRuntimeId() or ())

    def _same_field(self):
        """焦點所在的輸入框；已經不是剛才讀的那一個，或變成密碼欄，就丟錯（踩坑 90）"""
        element = self.auto.GetFocusedElement()
        if element is None or element.CurrentIsPassword or self._element_key(element) != self._key:
            raise OSError("焦點換到別的地方")
        return element

    def _range_at(self, start: int, length: int):
        U = self.U
        # 每次重抓：改過字之後，輸入框可能重畫內容，舊的範圍就失效了，游標會放不回去
        pattern = self._same_field().GetCurrentPattern(U.UIA_TextPatternId)
        r = pattern.QueryInterface(U.IUIAutomationTextPattern).DocumentRange
        r.MoveEndpointByRange(U.TextPatternRangeEndpoint_End, r, U.TextPatternRangeEndpoint_Start)
        if start:
            r.Move(U.TextUnit_Character, start)
        if length:
            r.MoveEndpointByUnit(U.TextPatternRangeEndpoint_End, U.TextUnit_Character, length)
        return r

    def _landed(self, start, right) -> bool:
        end = time.monotonic() + LAND_WAIT
        while True:
            try:
                if self._range_at(start, len(right)).GetText(len(right) + 1) == right:
                    return True
            except Exception:
                pass  # 輸入框正在重畫：再看一次
            if time.monotonic() >= end:
                return False
            time.sleep(0.01)

    def replace(self, start, end, wrong, right):
        """True＝改好了；False＝沒有動手；None＝字送出去了，但沒有讀回來確認"""
        try:
            r = self._range_at(start, end - start)
            if r.GetText(end - start + 1) != wrong:  # 位置算出來對不上就不動手
                return False
            r.Select()
            self._same_field()  # 送字前最後看一次：選取的這一下也可能讓焦點換掉
            if not keys_win.send_unicode(right):
                return False
        except Exception:
            return False
        return True if self._landed(start, right) else None

    def restore_caret(self):
        if self._caret is None:
            return
        try:
            self._range_at(self._caret, 0).Select()
        except Exception:
            pass  # 游標放不回原位只是要自己點一下；改好的字已經在框裡了


def write_pairs(pairs, path=None):
    """只記錯字配對，之後可以拿來補詞庫；不記句子"""
    try:
        with open(path or LOG_FILE, "a", encoding="utf-8") as f:
            for wrong, right in pairs:
                f.write(f"{time.strftime('%m/%d %H:%M:%S')} {wrong}→{right}\n")
    except OSError:
        pass


def dump_threads(path=None):
    try:
        with open(path or LOG_FILE, "a", encoding="utf-8") as f:
            faulthandler.dump_traceback(file=f, all_threads=True)
    except (OSError, ValueError):
        pass


def write_note(text, path=None):
    try:
        with open(path or LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%m/%d %H:%M:%S')} {text}\n")
    except OSError:
        pass


class TypingWatcher:
    """背景執行緒：開關、例外保護、閒置時關掉模型"""

    def __init__(self, get_rules, on_fixed, on_self_fix=None):
        self._get_rules, self._on_fixed, self._on_self_fix = get_rules, on_fixed, on_self_fix
        self._stop = threading.Event()
        self._thread = None
        self.paused = False  # 原地潤稿正在全選、貼上時暫停
        self._warm_after = 0.0
        self._watch = None
        self.model = LocalModel()
        self.words = 打字校對.WordList()  # 詞表由這裡保管，改字時傳下去（2026-11-15 不再放全域）

    def start(self):
        if self._thread and self._thread.is_alive():
            if not self._stop.is_set():
                return
            self._thread.join(timeout=2)  # 剛按關又馬上按開：等舊的停完，否則開關顯示開著、其實沒在跑
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self.model.stop()

    def _correct(self, text):
        chat = None
        if self.model.available():
            deadline = self._watch.model_deadline if self._watch else None
            chat = lambda messages, n: self.model.chat(messages, n, deadline)  # noqa: E731
        return 打字校對.correct_sentence(text, self._get_rules(), chat, self.words.get())

    def _quick(self, text):
        return 打字校對.apply_sure_rules(text, self._get_rules(), self.words.get())

    def _fixed(self, pairs):
        write_pairs(pairs)
        self._on_fixed(pairs)

    def _warm_model(self):
        """一開始打注音就先把模型叫起來：等到要送出才載入就來不及了"""
        now = time.monotonic()
        if now < self._warm_after or not self.model.available():
            return
        self._warm_after = now + 60

        def warm():
            try:
                if not self.model._healthy():
                    self.model.ensure_ready()
                    write_note("校對模型已就緒")
                self.model.last_used = time.monotonic()
            except OSError as ex:
                write_note(f"校對模型起不來：{ex}")
        threading.Thread(target=warm, daemon=True).start()

    def _watch_stuck(self, gate, clock=time.monotonic, sleep=time.sleep, limit=STUCK_LIMIT):
        """背景工作超過 limit 秒沒往下走就記下卡在哪一行（只有程式位置，沒有打字內容），一次卡住只記一次。
        模型正常要等的時間遠小於 limit，正常使用不會誤判；卡住時也先放掉 Enter，不影響打字"""
        reported = False
        while not self._stop.is_set():
            sleep(STUCK_CHECK)
            if clock() - self._beat <= limit:
                reported = False
                continue
            gate.active = False
            gate.release_all()
            if not reported:
                reported = True
                write_note(f"打字監看卡住超過 {limit} 秒，位置：")
                dump_threads()

    def _run(self):
        self._beat = time.monotonic()
        gate = 送出把關.SendGate(keys_win.send_enter, keys_win.foreground_window)
        hook = 送出把關.KeyboardHook(gate, keys_win.modifier_down, write_note, replay=keys_win.replay_key_down,
                                 shift_only=keys_win.only_shift_down)
        try:
            watch = self._watch = TypingWatch(WindowsUI(), self._correct, self._fixed, gate=gate, quick=self._quick)
            if self._on_self_fix:
                watch.on_self_fix = self._on_self_fix
        except Exception as ex:
            write_note(f"打字監看無法啟動：{type(ex).__name__}")  # 工具列其他功能照常，但要留下原因
            return
        hook.start()
        threading.Thread(target=self._watch_stuck, args=(gate,), daemon=True).start()
        write_note("打字監看已啟動")
        try:
            while not self._stop.is_set():
                self._beat = time.monotonic()
                try:
                    if self.paused:
                        watch._reset()  # 這段期間的變化不是使用者打的
                        gate.active = False
                        gate.release_all()
                    else:
                        watch.step()
                        if watch.used_ime:
                            self._warm_model()
                    self.model.stop_if_idle()
                except Exception as ex:
                    write_note(f"打字監看出錯：{type(ex).__name__}")
                    gate.release_all()  # 背景監看不能把工具列帶掛，也不能吃掉 Enter
                gate.wake.wait(TICK_TYPING if watch.dirty else TICK)  # 按 Enter 時立刻醒來
                gate.wake.clear()
        finally:
            gate.active = False
            hook.stop()
