"""
IME 優先詞修補工具
讀取 修正詞庫.json，把「正確詞」加入 TCHFTL.DAT 使其優先顯示。
寫入前先備份（第一次的原檔留在 .bak，之後每次另存帶時間的備份），再把增量（新詞）附加到 section1，並更新 header。

使用方式：python patch_ime_corrections.py [詞庫路徑]
預設詞庫：同資料夾的 修正詞庫.json
"""
import argparse
import io
import json
import os
import shutil
import struct
import sys
from datetime import datetime


# ── 設定 ─────────────────────────────────────────────────
IME_DIR   = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Ime", "15.0", "IMETC")
TCHFTL    = os.path.join(IME_DIR, "TCHFTL.DAT")
DEFAULT_JSON = os.path.join(os.path.dirname(__file__), "修正詞庫.json")
HEADER, RECORD = 64, 68

def parse_args():
    p = argparse.ArgumentParser(description="IME 優先詞修補工具")
    p.add_argument("json_path", nargs="?", default=DEFAULT_JSON)
    p.add_argument("--dry-run", action="store_true", help="只分析，不寫入")
    return p.parse_args()

# ── 從現有記錄建立「字碼 → 拼音碼」對照表 ─────────────────
def build_phonetic_map(data, record_count):
    char_to_phone = {}
    for i in range(record_count):
        off = HEADER + i * RECORD
        char_count = struct.unpack_from('<I', data, off + 20)[0]
        if char_count == 0 or char_count > 8:
            continue
        for k in range(char_count):
            cp = struct.unpack_from('<H', data, off + k * 2)[0]
            if cp == 0:
                break
            phone = struct.unpack_from('<I', data, off + 24 + k * 4)[0]
            if phone and (phone & 0xFFFF0000) == 0:
                char_to_phone[cp] = phone
    return char_to_phone

# ── 建立一筆 68-byte 記錄 ─────────────────────────────────
def make_record(chars_phones, priority=4):
    n = len(chars_phones)
    assert 1 <= n <= 8
    rec = bytearray(68)
    for i, (cp, _) in enumerate(chars_phones):
        struct.pack_into('<H', rec, i * 2, cp)
    struct.pack_into('<I', rec, 16, 0)
    struct.pack_into('<I', rec, 20, n)
    for i, (_, ph) in enumerate(chars_phones):
        struct.pack_into('<I', rec, 24 + i * 4, ph)
    struct.pack_into('<I', rec, 60, n)
    struct.pack_into('<I', rec, 64, priority)
    return bytes(rec)

# ── 找出檔案中已存在的詞（以前 n*2 bytes 的字元比對）─────────
def find_existing_words(data, record_count):
    existing = set()
    for i in range(record_count):
        off = HEADER + i * RECORD
        cc = struct.unpack_from('<I', data, off + 20)[0]
        if cc == 0 or cc > 8:
            continue
        word = ''
        for k in range(cc):
            cp = struct.unpack_from('<H', data, off + k * 2)[0]
            if cp == 0:
                break
            word += chr(cp)
        if word:
            existing.add(word)
    return existing

# ── 主程式：讀詞庫 → 同拼音直接替換 → 附加新詞 → 備份後寫回 ─────────────
def load_corrections(json_path):
    """讀修正詞庫（{錯字: 正確詞}），忽略 _ 開頭的說明欄位"""
    with open(json_path, encoding='utf-8-sig') as f:  # 錯字學習寫的詞庫開頭有 BOM（踩坑 57）
        raw = json.load(f)
    corrections, skipped = {}, []
    for k, v in raw.items():
        if k.startswith('_'):
            continue
        # 注音詞庫一筆最多 8 個字、一個字 2 個位元組；超過的原本寫到一半才出錯
        if isinstance(v, str) and 1 <= len(v) <= 8 and all(ord(c) <= 0xFFFF for c in k + v):
            corrections[k] = v
        else:
            skipped.append(k)
    if skipped:
        print(f"[略過] {len(skipped)} 筆放不進注音詞庫（要 1～8 個字、不能有表情符號）")
    print(f"詞庫載入：{len(corrections)} 對修正詞（{json_path}）")
    return corrections


def find_direct_fixes(corrections, pmap):
    """字數一樣、每個字拼音都相同、只是選錯字的（例如「在試」→「再試」）：原地換字最安全"""
    fixes = []
    for wrong, correct in corrections.items():
        if len(wrong) != len(correct):
            continue
        cps_w = [ord(c) for c in wrong]
        cps_c = [ord(c) for c in correct]
        phones_w = [pmap.get(cp) for cp in cps_w]
        phones_c = [pmap.get(cp) for cp in cps_c]
        if None not in phones_w and None not in phones_c and phones_w == phones_c and cps_w != cps_c:
            fixes.append((wrong, correct, cps_w, cps_c))
    return fixes


def apply_direct_fixes(data, rec_count, fixes, existing):
    """在注音詞庫裡找到錯的詞，原地換成正確的字；回傳換了幾筆"""
    if not fixes:
        return 0
    print(f"\n=== 直接替換（同拼音）：{len(fixes)} 筆 ===")
    replaced = 0
    for wrong, correct, cps_w, cps_c in fixes:
        target = b''.join(cp.to_bytes(2, 'little') for cp in cps_w)
        for i in range(rec_count):
            off = HEADER + i * RECORD
            if struct.unpack_from('<I', data, off + 20)[0] != len(wrong) or data[off:off + len(wrong) * 2] != target:
                continue
            old = data[off:off + len(wrong) * 2].hex()
            for j, (cw, cc) in enumerate(zip(cps_w, cps_c)):
                if cw != cc:
                    struct.pack_into('<H', data, off + j * 2, cc)
            print(f"  record #{i}: '{wrong}'→'{correct}'（{old}→{data[off:off + len(wrong) * 2].hex()}）")
            replaced += 1
            existing.discard(wrong)
            existing.add(correct)
            break
        else:
            print(f"  未找到 '{wrong}'，跳過")
    return replaced


def plan_additions(corrections, pmap, existing):
    """還沒在詞庫裡、而且每個字都查得到拼音的正確詞，排進待附加清單"""
    to_add = []
    for correct in corrections.values():
        if correct in existing:
            continue  # 已存在，不重複
        cps = [ord(c) for c in correct]
        phones = [pmap.get(cp) for cp in cps]
        if None in phones:
            missing = [chr(c) for c, p in zip(cps, phones) if p is None]
            print(f"  [略過] '{correct}'：缺少拼音碼 {''.join(missing)}")
            continue
        to_add.append((correct, list(zip(cps, phones))))
        existing.add(correct)  # 兩個錯字對到同一個正確詞，只附加一筆（踩坑 57）
    return to_add


def append_records(data, rec_count, sec1_end, to_add, dry_run):
    """把新詞寫進空槽；空間不夠就停。回傳附加了幾筆"""
    print(f"\n=== 附加新記錄：{len(to_add)} 筆 ===")
    current_off = HEADER + rec_count * RECORD
    added = 0
    for word, chars_phones in to_add:
        if current_off + RECORD > sec1_end:
            print(f"  空間不足（剩 {(sec1_end - current_off) // RECORD} 槽），停止")
            break
        if dry_run:
            print(f"  [dry-run] '{word}' @ 0x{current_off:X}")
        else:
            data[current_off:current_off + RECORD] = make_record(chars_phones, priority=4)
            print(f"  [+{added}] '{word}' @ 0x{current_off:X}")
        current_off += RECORD
        added += 1
    return added


def save_dictionary(data, rec_count, added, replaced):
    """先備份再寫回。第一次的原檔留在 .bak（永遠不蓋掉），每次寫之前另外留一份帶時間的備份（踩坑 62）"""
    new_count = rec_count + added
    struct.pack_into('<I', data, 0x0C, new_count)
    first_backup = TCHFTL + ".bak"
    if not os.path.exists(first_backup):
        shutil.copy2(TCHFTL, first_backup)
        print(f"\n備份（原檔）：{first_backup}")
    stamped = base = TCHFTL + ".bak_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    n = 1
    while os.path.exists(stamped):  # 同一秒跑兩次也不能蓋掉前一份
        n += 1
        stamped = f"{base}_{n}"
    shutil.copy2(TCHFTL, stamped)  # 這次寫之前的樣子：寫壞了可以退回上一次，不只能退回最原始的
    print(f"備份（這次寫之前）：{stamped}")
    with open(TCHFTL, 'wb') as f:
        f.write(data)
    print(f"\n寫入完成：直接替換 {replaced} 筆，record_count {rec_count} → {new_count}")


def main():
    args = parse_args()
    corrections = load_corrections(args.json_path)
    with open(TCHFTL, 'rb') as f:
        data = bytearray(f.read())
    rec_count = struct.unpack_from('<I', data, 0x0C)[0]
    sec1_end = struct.unpack_from('<I', data, 0x18)[0]
    max_slots = (sec1_end - HEADER) // RECORD
    print(f"目前 record_count={rec_count}, 最大槽數={max_slots}, 可用空槽={max_slots - rec_count}")

    pmap = build_phonetic_map(data, rec_count)
    print(f"拼音對照表：{len(pmap)} 個字")
    existing = find_existing_words(data, rec_count)  # 已存在的詞不重複插入

    replaced = apply_direct_fixes(data, rec_count, find_direct_fixes(corrections, pmap), existing)
    added = append_records(data, rec_count, sec1_end, plan_additions(corrections, pmap, existing), args.dry_run)

    # 只有直接替換、沒有新詞時也要存檔，不然印出「已替換」其實沒寫進去（踩坑 57）
    if args.dry_run:
        print("\n（dry-run 模式：未寫入檔案）")
    elif added or replaced:
        save_dictionary(data, rec_count, added, replaced)
    else:
        print("\n沒有新記錄需要附加")
    print("\n完成後請重新啟動微軟注音 IME（登出再登入，或重啟 ctfmon.exe）")


if __name__ == "__main__":
    # 只在直接執行時換掉輸出編碼；被 import（測試）時不能動 sys.stdout
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    main()
