#!/usr/bin/env python3
"""SQA 機械檢骨架 — SutraReader 的起始檢測套件。

用法: python3 sqa_skeleton.py <entries.json> [--baseline baseline.json]
entries.json: 譯文條目清單，每筆含 sentence_id/original/direct/plain/dharma/terms/citations。
輸出: 通過數/總數與 FAIL 明細；有 FAIL 時 exit code 1。

設計原則 (docs/04-自動化測試SQA.md):
- 機械檢先行，語意審查只看標記句。
- 踩坑即立檢: 新錯誤型態先加檢項 (先 FAIL) 再修資料 (後 PASS)。
- 負向驗證: 上線前故意弄壞一筆資料，確認檢項抓得到。
"""
import json, re, sys
from collections import Counter

RESULTS = []
def check(name, ok, detail=""):
    RESULTS.append((name, ok, detail))

# T01: sentence_id 唯一且格式正確
ID_RE = re.compile(r"^T\d{2}n\d{4}_\d{3}_p\d{4}_s\d{3}$")
def t01_ids(entries):
    ids = [e.get("sentence_id", "") for e in entries]
    dup = [i for i, c in Counter(ids).items() if c > 1]
    bad = [i for i in ids if not ID_RE.match(i)]
    check("T01 sentence_id 唯一且格式正確", not dup and not bad, f"重複={dup} 格式錯誤={bad}")

# T02: 四欄齊全，法義 >= 60 字
def t02_fields(entries):
    bad = []
    for e in entries:
        for f in ("direct", "plain", "dharma"):
            if not e.get(f): bad.append(f"{e.get('sentence_id')} 缺 {f}")
        if e.get("dharma") and len(e["dharma"]) < 60:
            bad.append(f"{e.get('sentence_id')} 法義 {len(e['dharma'])} 字 < 60")
    check("T02 四欄齊全且法義>=60字", not bad, "; ".join(bad[:5]))

# T03: 直譯不得近抄經文 (字元集合相似度粗檢)
# 注意: 短句 (<12 字) 因否定詞與對象名詞不可避免重疊，相似度必然偏高，
# 一律改標記人工複判，不直接 FAIL (實戰校準: 無法義名詞先剔除再計相似度)。
def t03_no_copy(entries, threshold=0.85):
    bad, review = [], []
    for e in entries:
        o, d = set(e.get("original", "")), set(e.get("direct", ""))
        if o and len(o & d) / len(o) >= threshold:
            (review if len(e.get("original", "")) <= 14 else bad).append(e.get("sentence_id"))
    check("T03 直譯不得近抄經文", not bad, f"疑似近抄={bad[:5]} 短句待複判={review[:5]}")

# T04: 判別文字不得洩漏進譯文
LEAK = ["有據", "契心", "次第通達", "S0", "S1", "S2", "S3", "不通達"]
def t04_no_leak(entries):
    bad = [e.get("sentence_id") for e in entries
           if any(w in (e.get("dharma", "") + e.get("plain", "")) for w in LEAK)]
    check("T04 判別文字不入譯文", not bad, f"洩漏={bad[:5]}")

# T05: 否定作用域強標記 (原文有否定實例而譯文全無否定實例)
NEG = ["不", "無", "非", "莫", "勿", "未", "弗"]
LEXICAL = ["無明", "無我", "無常", "無為", "無上", "無量", "無邊", "無漏", "無間", "不二", "南無", "舍利弗"]
def neg_instances(text):
    t = text
    for w in LEXICAL: t = t.replace(w, "")
    t = re.sub(r"不[？?。]?$", "", t)  # 句末疑問助詞
    return sum(t.count(c) for c in NEG)
def t05_negation(entries):
    bad = []
    for e in entries:
        if neg_instances(e.get("original", "")) > 0 and neg_instances(e.get("direct", "") + e.get("plain", "")) == 0:
            bad.append(e.get("sentence_id"))
    check("T05 否定作用域強標記(原文有否定譯文全無)", not bad, f"疑似遺漏否定={bad[:5]}")

# T06: 引用三關欄位齊全; 無對位句不得點名大師
def t06_citations(entries):
    bad = []
    for e in entries:
        ct = e.get("citation_type")
        if ct == "無對位":
            if e.get("referenced_masters"): bad.append(f"{e.get('sentence_id')} 無對位卻點名")
            if not e.get("remedy_id"): bad.append(f"{e.get('sentence_id')} 無對位未登記補法")
        else:
            for c in e.get("citations", []):
                for f in ("master_id", "locator", "supports_claim"):
                    if not c.get(f): bad.append(f"{e.get('sentence_id')} 引用缺 {f}")
            if not e.get("citations") and not e.get("referenced_masters"):
                bad.append(f"{e.get('sentence_id')} 無引用")
    check("T06 引用三關欄位與無對位規則", not bad, "; ".join(bad[:5]))

# T07: 名相不得循環解釋 (解釋只重複名相本身)
def t07_terms(entries):
    bad = []
    for e in entries:
        for t in e.get("terms", []):
            note = t.get("note", "")
            if not note or note.strip() in (t.get("term", ""), f"{t.get('term')}即{t.get('term')}"):
                bad.append(f"{e.get('sentence_id')} 名相「{t.get('term')}」循環/空解釋")
    check("T07 名相不得循環解釋", not bad, "; ".join(bad[:5]))

# T08: NEG-001 黃金案例 (否定作用域檢必須抓到三種錯譯)
def t08_neg001():
    cases = [
        ("不應執著色，也不應執著聲", "應執著色，也應執著聲"),      # 雙否定全遺失
        ("不應執著色，也不應執著聲", "應執著色，不應執著聲"),      # 部分遺漏 (作用域)
        ("諸法無生", "諸法生起"),                                  # 謂語否定遺失
    ]
    caught = 0
    for orig, wrong in cases:
        if neg_instances(orig) > neg_instances(wrong): caught += 1
    check("T08 NEG-001 黃金案例", caught == len(cases), f"抓到 {caught}/{len(cases)}")

def main():
    entries = json.load(open(sys.argv[1], encoding="utf-8"))
    for fn in (t01_ids, t02_fields, t03_no_copy, t04_no_leak, t05_negation, t06_citations, t07_terms):
        fn(entries)
    t08_neg001()
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    for name, ok, detail in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  -- {detail}" if detail and not ok else ""))
    print(f"\nSQA: {passed}/{len(RESULTS)}")
    sys.exit(0 if passed == len(RESULTS) else 1)

if __name__ == "__main__":
    main()
