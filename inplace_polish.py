"""原地潤稿：在任何輸入框打完字按快捷鍵 → 抓字 → Claude 處理 → 直接換掉原文（董事長 2026-10-25：
「潤稿應該要在我打完字後、還沒送出時自動潤稿」）。

流程（所有會碰系統的動作都由參數傳入，方便測試）：
1. 等使用者放開快捷鍵的 Ctrl／Alt。
2. 先送 Ctrl+C：有反白選取就只處理選取的字；剪貼簿沒變（沒選取）再送 Ctrl+A、Ctrl+C 抓整個輸入框。
3. 送 Claude。
4. 結果放進剪貼簿；前景視窗還是原本那個才送 Ctrl+V 換掉原文。中途換了視窗就不貼，只提醒（不會貼錯地方）。
"""
import time

COPY_WAIT = 0.6   # Ctrl+C 後最多等剪貼簿更新幾秒
# 很慢的程式（大份 Word、遠端桌面）回應 Ctrl+C 超過 COPY_WAIT 時，前面送出的複製會排隊晚到，在我們放好 AI 結果
# 「之後」才寫進剪貼簿，把結果蓋回原文，照提示按 Ctrl+V 貼出來是原文（踩坑 44）。假設晚到不超過這麼久：
# 第一次複製逾時就等到離最後一次複製滿這麼久再往下；「再確認」那次沒等到，放好結果後看這麼久，被換掉就再放
LATE_COPY_WAIT = 2.0


class Deps:
    """實際環境用的系統動作（測試時換成假的）"""

    def __init__(self):
        import clipboard_win
        import keys_win
        self.clipboard_win, self.keys_win = clipboard_win, keys_win

    def wait_release(self):
        return self.keys_win.wait_modifiers_released()

    def keys_free(self):
        return not self.keys_win.modifier_down()

    def send(self, letter):
        return self.keys_win.send_ctrl(letter)

    def seq(self):
        return self.keys_win.clipboard_sequence()

    def foreground(self):
        return self.keys_win.foreground_window()

    def is_terminal(self, window):
        return self.keys_win.is_terminal_window(window)

    def get_text(self):
        return self.clipboard_win.get_text()

    def set_text(self, text):
        return self.clipboard_win.set_text(text)

    def sleep(self, s):
        time.sleep(s)


def _copy_and_wait(deps, before: int) -> bool:
    end = time.time() + COPY_WAIT
    while time.time() < end:
        if deps.seq() != before:
            deps.sleep(0.05)  # 讓來源程式寫完
            return True
        deps.sleep(0.03)
    return False


def _keep_result(deps, result: str) -> None:
    """結果放進剪貼簿後看一陣子：前面送出、還沒回來的 Ctrl+C 晚到時會把它蓋回原文，被換掉就再放一次。
    只在「沒自動貼上、要人按 Ctrl+V」時用；這段期間人自己複製的東西也會被換回結果"""
    end = time.time() + LATE_COPY_WAIT
    while time.time() < end:
        if deps.get_text() != result:
            deps.set_text(result)
        deps.sleep(0.1)


def run(mode: str, rewrite, deps) -> tuple[str, str]:
    """回傳（狀態, 給使用者看的訊息）；狀態：replaced（已換掉原文）、clipboard（結果只放剪貼簿）、error"""
    if not deps.wait_release():
        return "error", "請放開快捷鍵再試一次"
    window = deps.foreground()
    is_terminal = getattr(deps, "is_terminal", None)
    if is_terminal and is_terminal(window):
        # 終端機沒反白時 Ctrl+C 是「中斷」不是複製：PowerShell 會放棄打到一半的整行、正在跑的程式會被中斷
        # （本機 PSReadLine 的 Ctrl+C＝CopyOrCancelLine，踩坑 45）。一個鍵都不送
        return "error", "命令列視窗不能原地處理（Ctrl+C 會中斷指令）；請反白複製後用工具列的 AI"
    original = deps.get_text()  # 中途失敗要還給使用者；成功的話結果留在剪貼簿（貼上還沒落地就換掉會貼錯）

    def give_up(message, copied=None):
        """copied＝我們複製進剪貼簿的內容。還是那一份才還原；人在等的時候自己複製了別的，就不能換掉"""
        if copied is not None and original is not None and (deps.get_text() or "") == copied:
            deps.set_text(original)
        return "error", message

    before = deps.seq()
    deps.send("C")
    first_timed_out = not _copy_and_wait(deps, before)
    if first_timed_out:  # 沒有選取任何字：抓整個輸入框（也可能是程式太慢，第一次的複製還在路上）
        # 等複製的這段時間可能切走、又按了別的鍵：全選會選到別的視窗（踩坑 90）
        if not deps.wait_release() or deps.foreground() != window:
            return give_up("視窗或按鍵動過了，沒有處理；請再按一次")
        before = deps.seq()
        deps.send("A")
        deps.sleep(0.05)
        deps.send("C")
        last_copy = time.time()
        if not _copy_and_wait(deps, before):
            return give_up("抓不到輸入框的字（這個視窗不能複製）")
    text = deps.get_text() or ""
    if not text.strip():
        return give_up("輸入框是空的", text)
    try:
        result = rewrite(mode, text)
    except Exception as e:  # AIError 的訊息已是中文、不含金鑰
        return give_up(f"{mode}失敗：{e}", text)
    if first_timed_out:
        # 第一次複製逾時，可能還有排隊沒回來的 Ctrl+C：等到離最後一次複製滿 LATE_COPY_WAIT 讓它們先落地，
        # 不然會被誤認成下面「再確認」那次的回應，誤判反白還在而貼上（Argon 審查 2026-11-11）。
        # AI 通常就要好幾秒，平常這裡不用多等
        left = LATE_COPY_WAIT - (time.time() - last_copy)
        if left > 0:
            deps.sleep(left)
    # 到這裡，前面送出的複製都已落地（或永遠不會來），之後只剩「再確認」那一次可能晚到
    released = deps.wait_release()  # 正按著 Shift、Ctrl 就送 Ctrl+C，會變成別的快捷鍵
    if not released or deps.foreground() != window:
        if not deps.set_text(result):
            return "error", "結果放不進剪貼簿，請再按一次"
        why = "你換了視窗" if released else "你正按著按鍵"
        return "clipboard", f"已{mode}，但{why}，沒有自動貼上；回到原視窗按 Ctrl+V"
    # 等 AI 的幾秒內人可能又打字或點別處，反白就沒了，這時貼上會多出一段重複的字。再複製一次，內容沒變才貼
    before = deps.seq()
    deps.send("C")
    copied = _copy_and_wait(deps, before)
    still_selected = copied and deps.get_text() == text
    if not deps.set_text(result):
        return "error", "結果放不進剪貼簿，請再按一次"
    if not still_selected:
        if not copied:
            _keep_result(deps, result)  # 這次複製沒等到，可能等一下才落地蓋掉結果；有等到就沒有在路上的複製
        return "clipboard", f"已{mode}，但輸入框的內容動過了，沒有自動貼上；確認後按 Ctrl+V"
    if deps.get_text() != result and not deps.set_text(result):  # 貼上前最後確認一次沒被晚到的複製換掉
        return "error", "結果放不進剪貼簿，請再按一次"
    # 貼上前最後看一次：貼錯視窗沒辦法收回。這時按著鍵就是人在做別的事，等他放開再貼，內容可能已經變了，所以不等
    if not deps.keys_free() or deps.foreground() != window:
        return "clipboard", f"已{mode}，但視窗或按鍵動過了，沒有自動貼上；回到原視窗按 Ctrl+V"
    deps.send("V")
    return "replaced", f"✓ 已{mode}，確認後按 Enter 送出"
