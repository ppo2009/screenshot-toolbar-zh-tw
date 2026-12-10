"""打字校對：看前後文挑出選錯的同音字（董事長 2026-11-04：打出字的前後意思不對就要自動修改）。

只決定「哪幾個字要換」，不碰畫面；呼叫模型的函式由外面傳入，方便測試。
寧可漏改也不亂改，所以模型的答案要過三關：字數不變、只換中文字、換的字要同音。
"""
import ctypes
import re
from ctypes import wintypes

import 本機設定

MAX_SENTENCE = 120
PROMPT_PLAIN = """你是台灣繁體中文的錯字校對員。使用者用注音輸入，常選錯同音字。
規則：
1. 只把選錯的同音字或近音字換成正確的字，字數必須完全一樣。
2. 不可潤飾、不可改語氣、不可加標點、不可翻譯、不可改成簡體。
3. 句子沒有錯字就原樣輸出。沒把握就不要改。
4. 只輸出校對後的句子，不要任何說明。
例子：
我以經上船了 → 我已經上傳了
他正在做功課 → 他正在做功課
這個工具還有再用嗎 → 這個工具還有在用嗎
等一下在說 → 等一下再說"""
PROMPT_DETAIL = """你是台灣繁體中文的錯字校對員。使用者用注音輸入，常選錯同音字。
只把選錯的同音字換成正確的字，字數必須完全一樣。不可潤飾、不可換詞、不可加標點。沒有錯就原樣輸出。只輸出句子。
例子：
我以經上船了 → 我已經上傳了
他正在做功課 → 他正在做功課
這個工具還有再用嗎 → 這個工具還有在用嗎
等一下在說 → 等一下再說
我們在試一次 → 我們再試一次
他跑的很快 → 他跑得很快
程式要修政 → 程式要修正
這個位置不適合 → 這個位置不適合"""
PROMPT_CHOOSE = """下面兩個句子只差幾個字，其中一句可能打錯同音字。哪一句的意思正確通順？只回答 A 或 B。
A：{a}
B：{b}"""

# 詞庫裡這些詞本身也是正確用語（「他在說」「他指著」），要看前後文才能改；其他詞看到就是打錯
_REAL_WORDS = {"上船", "他指", "不適", "下在", "式的", "依樣", "事跡", "太號", "作夢", "作到", "作好", "作完", "作事",
               "渡過難關", "渡過時間", "部會", "畚箕", "豬鬃", "重典", "看步道", "上一夜", "一職"}

_HAN = re.compile(r"[一-鿿]")
WORD_LIST = 本機設定.設定["注音詞表"]
REAL_WORD_FREQ = 50   # 詞頻到這裡才算常用詞；「甚麼」在詞表裡是 0，不算
NO_WORDS = frozenset()  # 沒有詞表（唯讀）：把關退回原本的做法，只看音近、不看是不是常用詞


def load_words(path=None):
    """讀新酷音內建詞表（詞→詞頻）；讀不到回傳空表。每次呼叫都重讀，要快取請用 WordList"""
    words = {}
    try:
        with open(path or WORD_LIST, encoding="utf-8") as f:
            for line in f:
                if line.strip() and not line.startswith("#"):
                    parts = line.split()
                    words[parts[0]] = max(words.get(parts[0], 0), int(parts[1]))
    except (OSError, ValueError, IndexError):
        words = {}
    return words


class WordList:
    """詞表第一次用到才讀，之後用同一份（檔案約 5 MB）。由用的人自己保管、一路傳下去，
    不再放全域變數：以前全域快取第一次讀了誰的路徑，之後換路徑也拿不到（2026-11-15 收進物件）"""

    def __init__(self, path=None):
        self.path = path or WORD_LIST
        self._words = None

    def get(self) -> dict:
        if self._words is None:
            self._words = load_words(self.path)
        return self._words


def _freq(words, word):
    if isinstance(words, dict):
        return words.get(word, 0)
    return REAL_WORD_FREQ if word in words else 0


def in_real_word(text: str, start: int, end: int, words=None) -> bool:
    """text[start:end] 跟前後的字已經組成常用詞（駭客、反映、到會）：模型想改它就是改錯（2026-11-06 實測「駭客」被改成「黑客」）"""
    words = NO_WORDS if words is None else words
    for size in range(2, 5):
        for i in range(max(0, end - size), min(start, len(text) - size) + 1):
            if _freq(words, text[i:i + size]) >= REAL_WORD_FREQ:
                return True
    return False
# 空格、逗號也要切：實測整段 25 字模型改不出來，單獨一小句「等一下要下在檔案」就改對了
_SENTENCE = re.compile(r"[^。！？!?\n，,、；; 　]+[。！？!?\n，,、；; 　]*")

_kernel32 = ctypes.WinDLL("kernel32")
_kernel32.LCMapStringEx.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPCWSTR, ctypes.c_int, wintypes.LPWSTR,
                                    ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
_kernel32.LCMapStringEx.restype = ctypes.c_int
_LCMAP_SIMPLIFIED = 0x02000000


def _to_simplified(ch: str) -> str:
    buf = ctypes.create_unicode_buffer(4)
    n = _kernel32.LCMapStringEx("zh-CN", _LCMAP_SIMPLIFIED, ch, len(ch), buf, 4, None, None, None)
    return buf.value if n else ch


def _sound_position(ch: str):
    """GB2312 一級字依拼音排序，編碼相近就是音相近；罕用字沒有位置"""
    try:
        code = _to_simplified(ch).encode("gb2312")
    except UnicodeEncodeError:
        return None
    if len(code) != 2 or not 0xB0 <= code[0] <= 0xD7:
        return None
    return (code[0] - 0xB0) * 94 + (code[1] - 0xA1)


def sounds_alike(a: str, b: str, reach: int = 60) -> bool:
    if _to_simplified(a) == _to_simplified(b):  # 「週」和「周」是異體字，不是選錯字，不必動
        return False
    x, y = _sound_position(a), _sound_position(b)
    return x is not None and y is not None and abs(x - y) <= reach


# 只在打字時改、複製時不改：「城市」本身是正常的詞，但董事長打的幾乎都是「程式」（2026-11-05 指示程式優先）。
# 複製網頁或文章時不能把真的城市改掉；打字時這些明顯在講城市的說法也不改
TYPING_ONLY = {"城市"}
PROTECTED = {"城市": ("大城市", "小城市", "座城市", "城市規劃", "城市發展", "都市", "城市裡", "城市的人")}


def is_real_word(wrong: str) -> bool:
    return wrong in _REAL_WORDS or wrong.startswith("在")


def sure_rules(rules: dict) -> dict:
    """看到就能改的詞庫規則；「在做」「不適」這類本身也是正確用語的，不看前後文不能自動改"""
    return {wrong: right for wrong, right in rules.items() if not is_real_word(wrong) and wrong not in TYPING_ONLY}


def guard(source: str, answer: str, words=None) -> str:
    """把模型的答案過濾成安全的版本：不合規定的改動一律放棄，原字留著。words＝詞表（原本就成詞的字不准改）"""
    answer = answer.strip()
    if source[-1:] not in ("。", "？", "！"):  # 模型愛在句尾加標點，不算改字
        answer = answer.rstrip("。？！")
    if len(answer) != len(source):
        return source
    result = list(source)
    i = 0
    while i < len(source):
        if source[i] == answer[i]:
            i += 1
            continue
        j = i
        while j < len(source) and source[j] != answer[j]:
            j += 1
        pairs = list(zip(source[i:j], answer[i:j]))
        if j - i <= 2 and all(_HAN.match(x) and _HAN.match(y) and sounds_alike(x, y) for x, y in pairs) \
                and not in_real_word(source, i, j, words):
            result[i:j] = answer[i:j]
        i = j
    return "".join(result)


def _prefers(chat, original: str, candidate: str) -> bool:
    """兩種順序都問，兩次都選改過的句子才算，模型偏好 A 或 B 不會影響結果"""
    first = chat([{"role": "user", "content": PROMPT_CHOOSE.format(a=original, b=candidate)}], 2)
    second = chat([{"role": "user", "content": PROMPT_CHOOSE.format(a=candidate, b=original)}], 2)
    return first.startswith("B") and second.startswith("A")


def apply_sure_rules(text: str, rules: dict, words=None) -> str:
    """不用模型就能確定的詞庫規則；words＝詞表（會拆壞旁邊常用詞的就不改）"""
    for wrong, right in sorted(rules.items(), key=lambda kv: -len(kv[0])):
        if wrong in text and len(wrong) == len(right) and not is_real_word(wrong):
            text = _replace_except_protected(text, wrong, right, words)
    return text


def breaks_real_word(text: str, start: int, right: str, words=None) -> bool:
    """把 text[start:start+len(right)] 換成 right，會不會拆壞一個跨在邊界上的常用詞：
    「可以完成」把「以完成」換成「已完成」，「可以」就變成沒這個詞的「可已」；「專案完成」→「專按」、「不是阿姨」→「啊姨」。
    看到就改的規則碰到這種情況會把對的句子改錯（踩坑 39）。換完一樣是常用詞（「玩了」→「完了」）就照改"""
    words = NO_WORDS if words is None else words
    end = start + len(right)
    new = text[:start] + right + text[end:]
    for size in range(2, 5):
        for i in range(max(0, start - size + 1), min(end, len(text) - size + 1)):
            if not (i < start < i + size or i < end < i + size):
                continue  # 整個在要換的字裡面（就是錯字本身）或沒碰到邊界
            if not any(text[k] != new[k] for k in range(i, i + size)):
                continue  # 這個詞沒有被換到的字
            before = _freq(words, text[i:i + size])
            if before >= REAL_WORD_FREQ and before > _freq(words, new[i:i + size]):
                return True
    return False


def _replace_unless_crossing(text: str, wrong: str, right: str, words=None) -> str:
    out, i = [], 0
    while True:
        j = text.find(wrong, i)
        if j < 0:
            out.append(text[i:])
            return "".join(out)
        out.append(text[i:j])
        out.append(wrong if breaks_real_word(text, j, right, words) else right)
        i = j + len(wrong)


def _replace_except_protected(text: str, wrong: str, right: str, words=None) -> str:
    keep = PROTECTED.get(wrong, ())
    if not keep:
        return _replace_unless_crossing(text, wrong, right, words)
    pieces = re.split("(" + "|".join(map(re.escape, keep)) + ")", text)
    return "".join(p if p in keep else _replace_unless_crossing(p, wrong, right, words) for p in pieces)


def correct_sentence(text: str, rules: dict, chat=None, words=None) -> str:
    """回傳校對後的句子。chat 是 None 或模型出錯時，只套用確定的詞庫規則；words＝詞表"""
    text = apply_sure_rules(text, rules, words)
    if chat is None or not _HAN.search(text):
        return text
    try:
        for wrong, right in sorted(rules.items(), key=lambda kv: -len(kv[0])):
            if wrong in text and len(wrong) == len(right) and is_real_word(wrong):
                candidate = text.replace(wrong, right)
                if _prefers(chat, text, candidate):
                    text = candidate
        for prompt in (PROMPT_PLAIN, PROMPT_DETAIL):
            answer = chat([{"role": "system", "content": prompt}, {"role": "user", "content": text}],
                          len(text) * 3 + 16)
            text = guard(text, answer, words)
    except (OSError, ValueError, KeyError, IndexError):
        pass  # 模型沒開、回傳格式不對：目前改好的先用
    return text


def sentences(text: str) -> list:
    """切成句子：[(起點, 終點), ...]；太長的句子不處理"""
    return [m.span() for m in _SENTENCE.finditer(text) if m.end() - m.start() <= MAX_SENTENCE]


def changes(old: str, new: str) -> list:
    """同長度兩字串的差異：[(起點, 終點, 新字), ...]；長度不同回傳空清單"""
    if len(old) != len(new):
        return []
    found, i = [], 0
    while i < len(old):
        if old[i] == new[i]:
            i += 1
            continue
        j = i
        while j < len(old) and old[j] != new[j]:
            j += 1
        found.append((i, j, new[i:j]))
        i = j
    return found
