#!/usr/bin/env python3
"""Check that every quote in the extraction JSON really appears in the paper's text.

The prompt asks the LLM for a verbatim quote next to every number. A quote that is
not in the paper is the clearest sign of a made-up number, and a program can catch
it without understanding the paper. Three checks, per object that has a "quote" key:

  1. quote not empty  -> it must be a substring of the source text      (fail)
  2. quote empty      -> the object must not hold any number            (fail)
  3. quote found      -> each number in the object should be in the quote (reminder only)
A file with no "quote" key anywhere also fails: there is nothing to check.

Before comparing, both sides go through normalize(): differences made by layout
(line breaks, full-width forms, dash and quote-mark variants, letter case) are
ignored; differences in content are not. A quote shortened with "..." fails on
purpose: it is no longer verbatim.

Usage: python check_quotes.py json_folder_or_file source_text_folder
The source text of <PMID>.json is <PMID>.txt or PMID_<PMID>.txt in the text folder.
Everything stays on your computer; nothing is sent anywhere.
Standard library only. License: MIT.
"""
import json
import os
import re
import sys
import unicodedata

NOT_VALUE_KEYS = {"quote", "location"}
DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
QUOTE_MARKS = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"'}
# Soft hyphen and zero-width characters: invisible, and PDF tools scatter them.
INVISIBLE = dict.fromkeys([0x00AD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF])
LETTER_RE = re.compile(r"[^\W\d_]")


def normalize(s):
    """Remove layout-only differences so that a verbatim quote matches its source.

    NFKC folds full-width forms and ligatures (the single character "fi" that PDF
    tools produce) into plain letters. Superscripts and subscripts are left alone:
    folding them would make 10 cubed equal to 103. Whitespace runs, including line
    breaks, become one space. Nothing here forgives a changed word or number.
    """
    s = "".join(c if unicodedata.decomposition(c).startswith(("<super>", "<sub>"))
                else unicodedata.normalize("NFKC", c) for c in (s or ""))
    s = s.translate(INVISIBLE).translate(DASHES).translate(QUOTE_MARKS)
    return re.sub(r"\s+", " ", s).strip().casefold()


def as_number_text(v):
    """Return v as text if it is a number as printed ("12.3", "-4", "45%", 20), else None.

    Text that merely contains a digit ("95% CI", "week 4", "Group 2") is a label,
    not a number, so anything with a letter in it is left out.
    """
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str) and re.search(r"\d", v) and not LETTER_RE.search(v):
        return v.strip()
    return None


def number_in(value, quote):
    """True if value stands in quote as a whole number: 2.5 is not in "12.5",
    and 3.2 is not in "-3.2" (a lost minus sign), but 50 is in the range "10-50"."""
    pat = r"(?<![\d.])(?<!(?<!\d)-)" + re.escape(value) + r"(?!\d|\.\d)"
    return re.search(pat, quote) is not None


def walk(node, path="$"):
    """Yield (path, object) for every object that has a "quote" key."""
    if isinstance(node, dict):
        if "quote" in node:
            yield path, node
        for k, v in node.items():
            yield from walk(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from walk(v, f"{path}[{i}]")


def check(doc, source_text):
    """Return (errors, reminders): two lists of Chinese messages."""
    errors, reminders = [], []
    src = normalize(source_text)
    found = list(walk(doc))
    if not found:
        return ["$：整份文件沒有任何 quote 欄位，無從檢查"], []
    for path, obj in found:
        quote = obj.get("quote")
        quote = quote if isinstance(quote, str) else ""
        numbers = {k: as_number_text(v) for k, v in obj.items()
                   if k not in NOT_VALUE_KEYS and as_number_text(v) is not None}
        q = normalize(quote)
        if not q:
            if numbers:
                errors.append(f"{path}：有數值 {sorted(numbers)} 卻沒有引句")
            continue
        if q not in src:
            hint = "（引句裡有省略號，不算逐字）" if ("..." in q or "…" in quote) else ""
            errors.append(f"{path}：原文裡找不到這句引句{hint}：{quote[:60]!r}")
            continue
        for k, v in sorted(numbers.items()):
            if not number_in(normalize(v), q):
                reminders.append(f"{path}.{k}：數值 {v!r} 不在引句裡，請人看一下")
    return errors, reminders


def find_source(text_dir, stem):
    for name in (f"{stem}.txt", f"PMID_{stem}.txt"):
        p = os.path.join(text_dir, name)
        if os.path.isfile(p):
            return p
    return None


def main(argv):
    if len(argv) != 3:
        sys.exit("用法：python check_quotes.py json資料夾或檔案 原文文字檔資料夾")
    target, text_dir = argv[1], argv[2]
    if os.path.isdir(target):
        files = [os.path.join(target, x) for x in sorted(os.listdir(target)) if x.endswith(".json")]
    else:
        files = [target]
    if not files:
        print("找不到任何 .json 檔，請確認路徑。")
        return 1
    bad = n_remind = 0
    for fp in files:
        stem = os.path.splitext(os.path.basename(fp))[0]
        try:
            with open(fp, encoding="utf-8-sig") as f:
                doc = json.load(f)
        except (OSError, ValueError) as e:
            print(f"[壞檔] {fp}：{e}")
            bad += 1
            continue
        src_path = find_source(text_dir, stem)
        if not src_path:
            print(f"[缺原文] {fp}：在 {text_dir} 找不到 {stem}.txt 或 PMID_{stem}.txt")
            bad += 1
            continue
        try:
            with open(src_path, encoding="utf-8-sig") as f:
                source = f.read()
        except UnicodeDecodeError:
            print(f"[壞原文] {src_path}：不是 UTF-8 編碼，請另存成 UTF-8 再跑")
            bad += 1
            continue
        if not source.strip():
            print(f"[壞原文] {src_path}：檔案是空的")
            bad += 1
            continue
        errors, reminders = check(doc, source)
        n_remind += len(reminders)
        if errors:
            bad += 1
            print(f"[不合格] {fp}")
        else:
            print(f"[合格] {fp}")
        for e in errors:
            print("   -", e)
        for r in reminders:
            print("   ?", r)
    print(f"共 {len(files)} 檔，不合格 {bad} 檔，提醒 {n_remind} 則。")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
