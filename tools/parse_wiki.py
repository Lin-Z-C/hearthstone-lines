# -*- coding: utf-8 -*-
"""解析维基抓取结果 data_src/wiki_raw.jsonl → data_src/wiki_voice.json

wiki_raw.jsonl 每行：{"title": 页面标题, "content": 页面 wikitext}
（抓取见 tools/scrape_wiki.js，需 Node + 浏览器通过维基的 Anubis 验证）

输出 wiki_voice.json：列表，元素 {n:角色/卡牌名, k:台词类型, a:音频ID, t:中文台词}
"""
import json, re, sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data_src" / "wiki_raw.jsonl"
OUT = ROOT / "data_src" / "wiki_voice.json"

# 维基语种类别 → 本项目统一的台词类型标签
KIND_MAP = {
    "打出": "登场", "攻击": "攻击", "死亡": "死亡", "触发": "触发",
    "开场白": "开场白", "开场白（镜像）": "镜像开场",
    "问候": "问候", "问候（镜像）": "镜像问候",
    "失误": "失误", "感谢": "感谢", "威胁": "威胁", "称赞": "称赞", "惊叹": "惊叹",
    "收藏栏选中": "选中", "投降": "认输", "抱歉": "抱歉", "战败": "战败",
    "烧绳子": "超时警告", "牌库快抽光": "牌库告急", "牌库空": "无牌可出",
    "思考": "思考", "思考1": "思考", "思考2": "思考", "思考3": "思考",
    "万圣节": "万圣节", "冬幕节": "冬幕节", "复活节": "复活节", "海盗节": "海盗节",
    "火焰节": "火焰节", "新年快乐": "春节", "春节快乐": "春节", "春节": "春节", "元旦": "春节",
    "需要武器": "提示·需要武器", "英雄已攻击": "提示·已攻击过", "随从已攻击": "提示·随从已攻击",
    "随从需准备": "提示·尚未就绪", "不能使用": "提示·无法这么做", "攻击潜行随从": "提示·目标潜行",
    "法力值不够": "提示·法力不足", "手牌满了": "提示·手牌已满", "非有效目标": "提示·无效目标",
    "面板满场": "提示·随从已满", "通用错误提示": "提示·无法这么做",
    "攻击略过嘲讽随从": "提示·嘲讽阻挡", "敌有嘲讽随从": "提示·嘲讽阻挡",
    "通用提示": "提示·无法这么做", "卡牌触发": "触发", "回应玩家": "回应", "回应玩家表情": "回应",
}


def map_kind(raw: str) -> str:
    raw = raw.strip()
    if raw in KIND_MAP:
        return KIND_MAP[raw]
    if "对战" in raw:
        return "对战彩蛋"
    m = re.fullmatch(r"(攻击|打出|死亡|触发|思考)(\d+)", raw)
    if m:
        return KIND_MAP.get(m.group(1), raw)
    if "[" in raw or ":" in raw or len(raw) > 8:
        return "其他"
    return raw


def split_template_params(s: str):
    """按 | 切分模板参数，但跳过 [[...]] 与 {{...}} 内部的 |。"""
    parts, buf, depth_sq, depth_cur = [], [], 0, 0
    i = 0
    while i < len(s):
        ch = s[i]
        if s.startswith("[[", i):
            depth_sq += 1; buf.append("[[")
            i += 2; continue
        if s.startswith("]]", i):
            depth_sq = max(0, depth_sq - 1); buf.append("]]")
            i += 2; continue
        if s.startswith("{{", i):
            depth_cur += 1; buf.append("{{")
            i += 2; continue
        if s.startswith("}}", i):
            depth_cur = max(0, depth_cur - 1); buf.append("}}")
            i += 2; continue
        if ch == "|" and depth_sq == 0 and depth_cur == 0:
            parts.append("".join(buf).strip()); buf = []
            i += 1; continue
        buf.append(ch); i += 1
    parts.append("".join(buf).strip())
    return parts


def clean_text(s: str) -> str:
    s = s.strip()
    s = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", s)  # [[a|b]] → b
    s = re.sub(r"\{\{[^}]*\}\}", "", s)
    s = re.sub(r"</?[a-z]+[^>]*>", "", s)
    return s.replace("\\n", "\n").strip()


def safe_audio_base(aid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]", "_", aid)


def main():
    rows = [json.loads(l) for l in open(RAW, encoding="utf-8") if l.strip()]
    out = {}
    stats = Counter()
    for r in rows:
        c = r.get("content", "")
        if not c:
            continue
        if "|合集=CREDITS" in c or "|代码=CRED_" in c:
            stats["credits_skipped"] += 1
            continue
        # 名称：{{#vardefine:名称|xxx}} 优先；回退去括号后缀的标题
        m = re.search(r"#vardefine\s*:\s*名称\s*\|\s*([^}]+)\}\}", c)
        name = m.group(1).strip() if m else re.sub(r"（.*?）$|\s*\(.*?\)$", "", r["title"]).strip()
        if not name:
            name = r["title"]
        # 语音段
        for vm in re.finditer(r"\{\{\s*VoiceItem\s*\|([^\n]*?)\}\}\s*(?:\n|$)", c):
            p = split_template_params(vm.group(1))
            if len(p) < 3:
                continue
            kind_raw, aid = p[1], p[2]
            zh = clean_text(p[3]) if len(p) > 3 else ""
            if not aid or "音效" in kind_raw or kind_raw.upper() == "BGM":
                stats["sfx_skipped"] += 1
                continue
            if not zh:
                stats["no_zh_skipped"] += 1
                continue
            if not re.fullmatch(r"[A-Za-z0-9_\-']+", aid):
                stats["weird_id_skipped"] += 1
                continue
            aid_key = aid
            if aid_key in out:
                stats["dup_skipped"] += 1
                continue
            out[aid_key] = {"n": name, "k": map_kind(kind_raw), "a": aid, "t": zh}
            stats["kept"] += 1

    rows_out = list(out.values())
    json.dump(rows_out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    print("wiki_voice.json:", len(rows_out), "条 |", dict(stats))
    print("类型 top15:", Counter(x["k"] for x in rows_out).most_common(15))
    print("样例:", rows_out[:3])


if __name__ == "__main__":
    main()
