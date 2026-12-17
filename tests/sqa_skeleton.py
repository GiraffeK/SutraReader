#!/usr/bin/env python3
"""SQA 機械檢骨架 — SutraReader 的起始檢測套件。

用法: python3 sqa_skeleton.py <entries.json> [--baseline baseline.json]
entries.json: 譯文條目清單，每筆含 sentence_id/original/direct/plain/dharma/terms/citations。
baseline.json: 已知存量問題，格式 {"T03": ["sentence_id", ...], ...}；
  列入 baseline 的句子不判 FAIL，新增的才 FAIL；已修復者提示從 baseline 移除。
輸出: 通過數/總數、FAIL 明細、待複判標記句；有 FAIL 時 exit code 1。

設計原則 (docs/04-自動化測試SQA.md):
- 機械檢先行，語意審查只看標記句。
- 踩坑即立檢: 新錯誤型態先加檢項 (先 FAIL) 再修資料 (後 PASS)。
- 負向驗證: 上線前故意弄壞一筆資料，確認檢項抓得到。
"""
import json, re, sys
from collections import Counter

RESULTS = []  # (code, name, offenders[(sid, reason)], flags[sid])
def check(code, name, offenders, flags=()):
    RESULTS.append((code, name, list(offenders), list(flags)))

# T01: sentence_id 唯一且格式正確
# 藏別 1–2 字母 (T/X/J/GA…)、冊號 2–3 碼、經號可帶字母尾碼 (T85n2732a)；舊站 T 系 ID 仍合法
ID_RE = re.compile(r"^[A-Z]{1,2}\d{2,3}n\d{4}[a-z]?_\d{3}_p\d{4}_s\d{3}$")
def t01_ids(entries):
    ids = [e.get("sentence_id", "") for e in entries]
    off = [(i, "重複") for i, c in Counter(ids).items() if c > 1]
    off += [(i, "格式錯誤") for i in ids if not ID_RE.match(i)]
    check("T01", "sentence_id 唯一且格式正確", off)

# T02: 四欄齊全，法義 >= 60 字
def t02_fields(entries):
    off = []
    for e in entries:
        sid = e.get("sentence_id")
        for f in ("direct", "plain", "dharma"):
            if not e.get(f): off.append((sid, f"缺 {f}"))
        if e.get("dharma") and len(e["dharma"]) < 60:
            off.append((sid, f"法義 {len(e['dharma'])} 字 < 60"))
    check("T02", "四欄齊全且法義>=60字", off)

# T03: 直譯不得近抄經文 (字元集合相似度粗檢)
# 注意: 短句 (<=14 字) 因否定詞與對象名詞不可避免重疊，相似度必然偏高，
# 一律改標記人工複判，不直接 FAIL (實戰校準: 無法義名詞先剔除再計相似度)。
def t03_no_copy(entries, threshold=0.85):
    off, review = [], []
    for e in entries:
        o, d = set(e.get("original", "")), set(e.get("direct", ""))
        if o and len(o & d) / len(o) >= threshold:
            if len(e.get("original", "")) <= 14: review.append(e.get("sentence_id"))
            else: off.append((e.get("sentence_id"), "疑似近抄"))
    check("T03", "直譯不得近抄經文", off, review)

# T04: 判別文字不得洩漏進譯文
LEAK = ["有據", "契心", "次第通達", "S0", "S1", "S2", "S3", "不通達"]
def t04_no_leak(entries):
    off = [(e.get("sentence_id"), "判別文字洩漏") for e in entries
           if any(w in (e.get("dharma", "") + e.get("plain", "")) for w in LEAK)]
    check("T04", "判別文字不入譯文", off)

# T05: 否定作用域檢 (docs/03「作用域，不用奇偶」)
# 原文與直譯逐子句對位 (直譯保留句構)，比對每個子句的否定有無；
# 抓得到奇偶檢抓不到的「否定移位」(06 踩坑 #3)。
# 限制: 子句數不一致時退回總數比較 (原文否定多於譯文才標)，此時抓不到移位。
NEG = ["不", "無", "非", "莫", "勿", "未", "弗"]
NEG_MODERN = NEG + ["沒"]  # 譯文為現代中文，「沒有」也是否定
LEXICAL = ["無明", "無我", "無常", "無為", "無上", "無量", "無邊", "無漏", "無間", "不二", "南無", "舍利弗"]
def neg_instances(text, neg=NEG):
    t = text
    for w in LEXICAL: t = t.replace(w, "")
    t = re.sub(r"不[？?。]?$", "", t)  # 句末疑問助詞
    return sum(t.count(c) for c in neg)
def clauses(text):
    return re.findall(r"[^，。；：、！？,;:!?]+[，。；：、！？,;:!?]?", text)
def neg_scope_mismatch(orig, trans):
    oc, tc = clauses(orig), clauses(trans)
    if len(oc) == len(tc):
        return any((neg_instances(a) > 0) != (neg_instances(b, NEG_MODERN) > 0) for a, b in zip(oc, tc))
    return neg_instances(orig) > neg_instances(trans, NEG_MODERN)
def t05_negation(entries):
    off = [(e.get("sentence_id"), "否定作用域不符") for e in entries
           if neg_scope_mismatch(e.get("original", ""), e.get("direct", ""))]
    check("T05", "否定作用域(原文與直譯逐子句對位)", off)

# T06: 引用三關欄位齊全; 無對位句不得點名大師
def t06_citations(entries):
    off = []
    for e in entries:
        sid, ct = e.get("sentence_id"), e.get("citation_type")
        if ct == "無對位":
            if e.get("referenced_masters"): off.append((sid, "無對位卻點名"))
            if not e.get("remedy_id"): off.append((sid, "無對位未登記補法"))
        else:
            for c in e.get("citations", []):
                for f in ("master_id", "locator", "supports_claim"):
                    if not c.get(f): off.append((sid, f"引用缺 {f}"))
            if not e.get("citations") and not e.get("referenced_masters"):
                off.append((sid, "無引用"))
    check("T06", "引用三關欄位與無對位規則", off)

# T07: 名相不得循環解釋 (解釋只重複名相本身)
def t07_terms(entries):
    off = []
    for e in entries:
        for t in e.get("terms", []):
            note = t.get("note", "")
            if not note or note.strip() in (t.get("term", ""), f"{t.get('term')}即{t.get('term')}"):
                off.append((e.get("sentence_id"), f"名相「{t.get('term')}」循環/空解釋"))
    check("T07", "名相不得循環解釋", off)

# T08: NEG-001 黃金案例 — 直接以 T05 的同一判定函式回測
# 三種錯譯必須標記 (召回)，正確譯文不得標記 (誤報)。
NEG001 = [
    ("雙否定遺失", "不應執著色，也不應執著聲", "應執著色，也應執著聲", True),
    ("移位",       "不應執著色，也不應執著聲", "應執著色，也不應執著聲", True),  # 奇偶相同，作用域才抓得到
    ("部分遺漏",   "不應執著色，也不應執著聲", "不應執著色，也應執著聲", True),
    ("謂語否定遺失", "諸法無生", "諸法生起", True),
    ("正確譯文(誤報守衛)", "不應執著色，也不應執著聲", "不應執取色境，也不應執取聲境", False),
    ("現代否定詞(誤報守衛)", "諸法無生", "諸法沒有生起", False),
]
def t08_neg001():
    off = [(label, f"預期{'標記' if want else '不標記'}") for label, orig, trans, want in NEG001
           if neg_scope_mismatch(orig, trans) != want]
    check("T08", f"NEG-001 黃金案例 ({len(NEG001) - len(off)}/{len(NEG001)})", off)

def main():
    args = sys.argv[1:]
    baseline = {}
    if "--baseline" in args:
        i = args.index("--baseline")
        baseline = json.load(open(args[i + 1], encoding="utf-8"))
        del args[i:i + 2]
    entries = json.load(open(args[0], encoding="utf-8"))
    for fn in (t01_ids, t02_fields, t03_no_copy, t04_no_leak, t05_negation, t06_citations, t07_terms):
        fn(entries)
    t08_neg001()

    passed = 0
    for code, name, off, flags in RESULTS:
        known = set(baseline.get(code, []))
        new = [(s, r) for s, r in off if s not in known]
        fixed = sorted(known - {s for s, _ in off})
        passed += not new
        print(f"{'PASS' if not new else 'FAIL'}  {code} {name}")
        for s, r in new[:10]: print(f"        FAIL {s}: {r}")
        if len(new) > 10: print(f"        ...另 {len(new) - 10} 筆")
        if known & {s for s, _ in off}: print(f"        baseline 存量 {len(known & {s for s, _ in off})} 筆")
        if fixed: print(f"        baseline 已修復可移除: {fixed}")
        if flags: print(f"        待複判 {len(flags)} 句: {flags}")
    print(f"\nSQA: {passed}/{len(RESULTS)}")
    sys.exit(0 if passed == len(RESULTS) else 1)

if __name__ == "__main__":
    main()
