"""自動記錄打錯的字，通過把關就補進修正詞庫（董事長 2026-11-05：看到打錯的字，自動記錄、自動補進）。

兩個來源：
- 自己改過的字：打了「依職」又改成「一直」，最可靠。
- 定期掃描：今天在 Claude 對話裡打的短句，讓校對模型找疑似錯字。

自動寫進詞庫的規則不能把對的字改錯，所以要全部通過：
換的字同音、錯的那段不是正常詞（對照新酷音 16 萬詞的詞表）、改完的那段是正常詞、模型兩種順序都選改過的句子。
詞表讀不到就只記候選、不寫進詞庫。只存「錯→對」配對和統計，不存句子。
"""
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time

import keys_win
import 打字校對
import 本機設定
from 打字監看 import write_note

HERE = os.path.dirname(os.path.abspath(__file__))
DICT_FILE = os.path.join(HERE, "修正詞庫.json")
STATE_FILE = os.path.join(HERE, "錯字學習狀態.json")
BACKUP_DIR = os.path.join(HERE, "_備份")
WORD_LIST = 本機設定.設定["注音詞表"]
CHEWING_CLI = r"C:\Program Files\ChewingTextService\chewing-cli.exe"
CHEWING_TSI = r"C:\Program Files\ChewingTextService\Dictionary\tsi.dat"
TRANSCRIPTS = os.path.expanduser(r"~\.claude\projects")
MAX_TEXT = 160
MAX_READ = 4 * 1024 * 1024
FIRST_SCAN = 5 * 60
SCAN_EVERY = 60 * 60
IDLE_NEEDED = 5     # 人在打字時讓路：校對模型只有一個座位，打字時的改字優先
_HAN = re.compile(r"^[\u4e00-\u9fff]+$")


def load_words(path=WORD_LIST, cli=CHEWING_CLI, tsi=CHEWING_TSI):
    """新酷音內建詞表：第一次用它的工具匯出，之後讀檔；都拿不到回傳 None"""
    if not os.path.exists(path) and os.path.exists(cli) and os.path.exists(tsi):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            subprocess.run([cli, "dump", tsi, path], capture_output=True, timeout=120,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            return None
    words = 打字校對.load_words(path)
    return words or None


def rule_from_change(old: str, new: str, start: int, end: int):
    """把換掉的字連同前後各一個字變成規則：太短容易誤傷；前後不是中文就不算進去"""
    left = start - 1 if start > 0 and _HAN.match(old[start - 1]) else start
    right = end + 1 if end < len(old) and _HAN.match(old[end]) else end
    return old[left:right], new[left:right]


def covered_by_word(text: str, start: int, end: int, words) -> bool:
    """換過的字要落在一個正常的詞裡：「一直」算；隨便兩個字湊起來不算"""
    for size in range(2, 7):
        for i in range(max(0, end - size), min(start, len(text) - size) + 1):
            if text[i:i + size] in words:
                return True
    return False


def safe_rule(wrong: str, right: str, words, rules: dict, blocked=()) -> bool:
    if words is None or wrong in rules or wrong in blocked or len(wrong) != len(right) or len(wrong) < 2:
        return False
    if not (_HAN.match(wrong) and _HAN.match(right)):
        return False
    if wrong in words:  # 錯的那段本身是正常詞（「在說」「下在」）：看到就改會把對的字改錯
        return False
    pairs = [(a, b) for a, b in zip(wrong, right) if a != b]
    changed = [i for i, (a, b) in enumerate(zip(wrong, right)) if a != b]
    if changed and 打字校對.in_real_word(wrong, changed[0], changed[-1] + 1, words):  # 「到會錢」裡的「到會」是常用詞
        return False
    return bool(pairs) and len(pairs) <= 2 and all(打字校對.sounds_alike(a, b) for a, b in pairs)


def fix_forms_word(wrong: str, right: str, words) -> bool:
    """改完的字要成一個正常的詞（「匯錢」「讓利」）。「自己改過的字」這個來源原本只看同音，
    前後兩則不相干的訊息字數一樣時，「我傳一→我存一」也會被學進詞庫（踩坑 39）"""
    changed = [i for i, (a, b) in enumerate(zip(wrong, right)) if a != b]
    return bool(changed) and words is not None and covered_by_word(right, changed[0], changed[-1] + 1, words)


def typed_today(state, root=TRANSCRIPTS, today=None):
    """讀今天 Claude 對話裡新增的短句；只記讀到檔案哪裡，不存內容"""
    today = today or datetime.date.today()
    offsets = state.setdefault("offsets", {})
    start_of_day = datetime.datetime.combine(today, datetime.time()).timestamp()
    found = []
    for path in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        if "subagents" in path:
            continue
        try:
            size = os.path.getsize(path)
            if os.path.getmtime(path) < start_of_day or size <= offsets.get(path, 0):
                continue
            begin = max(offsets.get(path, 0), size - MAX_READ)  # 工具列的記憶體不能被大檔案撐爆
            with open(path, "rb") as f:
                f.seek(begin)
                data = f.read()
            if begin and begin != offsets.get(path, 0):  # 從檔案中間開始讀：第一行不完整，丟掉
                cut = data.find(b"\n") + 1
                data, begin = data[cut:], begin + cut
            offsets[path] = begin + data.rfind(b"\n") + 1  # 最後一行可能還沒寫完，下次再讀
        except OSError:
            continue
        for raw in data.split(b"\n"):
            if b'"user"' not in raw[:600]:
                continue
            text = _user_text(raw, today)
            if text:
                found.append(text)
    return list(dict.fromkeys(found))


def _user_text(raw: bytes, today):
    try:
        e = json.loads(raw)
        if e.get("type") != "user" or e.get("isMeta") or e.get("isSidechain"):
            return None
        stamp = datetime.datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).astimezone()
        if stamp.date() != today:
            return None
        content = e["message"]["content"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if isinstance(content, list):
        content = " ".join(x.get("text", "") for x in content if isinstance(x, dict) and x.get("type") == "text")
    if not isinstance(content, str):
        return None
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", content, flags=re.S).strip()
    if not text or text.startswith("<") or len(text) > MAX_TEXT or not re.search(r"[\u4e00-\u9fff]", text):
        return None
    return text


DICT_LOCK = threading.Lock()  # 修正詞庫「讀→改→寫」要一次做完：詞庫管理和錯字學習同時存，後寫的會蓋掉先寫的


class TypoLearner:
    def __init__(self, get_chat, notify=lambda text: None, dict_file=DICT_FILE, state_file=STATE_FILE,
                 backup_dir=BACKUP_DIR, words_loader=load_words):
        self.get_chat, self.notify = get_chat, notify
        self.dict_file, self.state_file, self.backup_dir, self.words_loader = dict_file, state_file, backup_dir, words_loader
        self.pending = []
        self._words = None  # 詞表讀到一次就留著（約 5 MB）；讀不到下次掃描再試
        self._lock = threading.Lock()

    # --- 狀態 ---
    def _load_state(self):
        try:
            with open(self.state_file, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save_state(self, state):
        tmp = self.state_file + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.state_file)
        except OSError:
            pass

    def _load_dict(self):
        try:
            with open(self.dict_file, encoding="utf-8-sig") as f:
                return json.load(f)
        except FileNotFoundError:  # 還沒有詞庫：從空的開始。讀得到但壞掉的照樣丟錯，不能拿空的蓋掉
            return {}

    def add_rules(self, new_rules: dict) -> int:
        """寫進修正詞庫：一天備份一次；寫入失敗不動原檔"""
        if not new_rules:
            return 0
        with DICT_LOCK:
            return self._add_rules_locked(new_rules)

    def _add_rules_locked(self, new_rules):
        data = self._load_dict()
        os.makedirs(self.backup_dir, exist_ok=True)
        backup = os.path.join(self.backup_dir, f"修正詞庫_自動學習前_{time.strftime('%Y%m%d')}.json")
        if os.path.exists(self.dict_file) and not os.path.exists(backup):
            shutil.copyfile(self.dict_file, backup)
        data.update(new_rules)
        # 暫存檔名跟詞庫管理視窗錯開（同一支程式、不同執行緒），兩邊剛好同時存才不會寫壞同一個暫存檔（踩坑 43）
        tmp = f"{self.dict_file}.{os.getpid()}_{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8-sig") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=2))
        os.replace(tmp, self.dict_file)
        return len(new_rules)

    # --- 來源一：自己改過的字 ---
    def self_fixed(self, old: str, new: str):
        """打字監看通知：同一段字被人改過。在打字的執行緒裡呼叫，只記下來，掃描時才處理"""
        with self._lock:
            for start, end, _ in 打字校對.changes(old, new):
                self.pending.append(rule_from_change(old, new, start, end))

    # --- 來源二：掃描今天打的句子 ---
    def _suspects(self, text, chat, words, rules):
        for start, end in 打字校對.sentences(text):
            body = text[start:end].rstrip("。！？!?\n，,、；; 　")
            if len(re.findall(r"[\u4e00-\u9fff]", body)) < 4:
                continue
            while keys_win.idle_seconds() < IDLE_NEEDED:
                time.sleep(1)
            fixed = 打字校對.correct_sentence(body, {}, chat, words or 打字校對.NO_WORDS)
            for a, b, _ in 打字校對.changes(body, fixed):
                wrong, right = rule_from_change(body, fixed, a, b)
                if safe_rule(wrong, right, words, rules) and covered_by_word(fixed, a, b, words) \
                        and 打字校對._prefers(chat, body, fixed):
                    yield wrong, right

    def scan(self, chat):
        state = self._load_state()
        if self._words is None:
            self._words = self.words_loader()
        words = self._words
        rules = {k: v for k, v in self._load_dict().items() if not k.startswith("_")}
        blocked = state.get("blocked", [])
        with self._lock:
            found, self.pending = list(self.pending), []
        fixes = {w: r for w, r in found if safe_rule(w, r, words, rules, blocked) and fix_forms_word(w, r, words)}
        state.pop("candidates", None)  # 舊版沒有詞表時會把改過的字原樣存起來，可能是密碼；沒人讀它，拿掉（踩坑 89）
        # 沒有模型就先不讀；讀到一半模型掛了，進度退回去。不然那些句子會被記成看過、再也不會看（踩坑 92）
        offsets = dict(state.get("offsets", {}))
        down = []

        def ask(messages, max_tokens):
            if down:
                raise OSError("校對模型剛才斷了")  # 同一則剩下的句子不用再試
            try:
                return chat(messages, max_tokens)
            except OSError:
                down.append(1)  # correct_sentence 會自己吞掉連線錯誤，只能在這裡記
                raise
        # 沒有詞表時一條都不會採用（safe_rule），讀了也是白讀
        for text in typed_today(state) if chat is not None and words is not None else ():
            try:
                for wrong, right in self._suspects(text, ask, words, rules):
                    if wrong not in blocked:
                        fixes[wrong] = right
            except (OSError, ValueError, KeyError, IndexError):
                pass  # 回傳格式不對：這句略過，不影響其他
            if down:
                state["offsets"] = offsets
                break
        added = self.add_rules(fixes)
        self._save_state(state)
        if added:
            write_note("自動補進詞庫：" + "、".join(f"{w}→{r}" for w, r in fixes.items()))
            self.notify(f"✓ 自動補進 {added} 個錯字")
        return fixes

    # --- 背景 ---
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        """背景執行緒跟著工具列結束（daemon），不需要另外停"""
        wait = FIRST_SCAN
        while True:
            time.sleep(wait)
            wait = SCAN_EVERY
            try:
                self.scan(self.get_chat())
            except Exception as ex:
                write_note(f"錯字學習出錯：{type(ex).__name__}")
