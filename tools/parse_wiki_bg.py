# -*- coding: utf-8 -*-
"""解析酒馆战棋页面（wikitext）→ data_src/wiki_bg_voice.json

输入：data_src/wiki_bg_raw.jsonl（由 tools/wiki/scrape_bg_wikitext.js 抓取）
输出：列表，元素 {n:酒馆战棋随从/英雄名, k:台词类型, a:音频ID(可空), t:中文台词}
"""
import json, re
from collections import Counter
from pathlib import Path

import parse_wiki as P

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data_src" / "wiki_bg_raw.jsonl"
ALT_RAW = ROOT / ".tmp" / "wiki_bg_raw.jsonl"
OUT = ROOT / "data_src" / "wiki_bg_voice.json"


def main():
    raw = ALT_RAW if ALT_RAW.exists() else RAW
    rows = [json.loads(l) for l in open(raw, encoding="utf-8") if l.strip()]
    out = {}
    stats = Counter()
    for r in rows:
        c = r.get("content", "")
        if not c:
            continue
        m = re.search(r"#vardefine\s*:\s*名称\s*\|\s*([^}]+)\}\}", c)
        if m:
            name = m.group(1).strip()
        else:
            name = re.sub(r"^酒馆战棋/", "", r["title"]).strip()
        for vm in re.finditer(r"\{\{\s*VoiceItem\s*\|([^\n]*?)\}\}\s*(?:\n|$)", c):
            p = P.split_template_params(vm.group(1))
            if len(p) < 3:
                continue
            kind_raw = p[1]
            aid = p[2] if len(p) > 2 else ""
            zh = P.clean_text(p[3]) if len(p) > 3 else ""
            if "音效" in kind_raw or kind_raw.upper() == "BGM":
                stats["sfx"] += 1
                continue
            if not zh:
                stats["no_zh"] += 1
                continue
            if aid and not re.fullmatch(r"[A-Za-z0-9_\-']+", aid):
                stats["weird_id"] += 1
                continue
            key = aid if aid else "TXT:" + zh
            if key in out:
                stats["dup"] += 1
                continue
            out[key] = {"n": name, "k": P.map_kind(kind_raw), "a": aid, "t": zh}
            stats["kept"] += 1
    items = list(out.values())
    json.dump(items, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    print("wiki_bg_voice.json:", len(items), dict(stats))
    print("类型 top:", Counter(x["k"] for x in items).most_common(12))
    print("样例:", items[:4])


if __name__ == "__main__":
    main()
