# -*- coding: utf-8 -*-
"""从本地炉石客户端提取台词，生成 docs/data.js（供纯静态网页使用）。

用法：D:/python/python.exe tools/build_data.py
输入：
  D:/hearthstone/Hearthstone/Strings/zhCN/{GAMEPLAY,MISSION,TUTORIAL}_AUDIO.txt
  data_src/cards_zhcn.json  data_src/cards_enus.json   （HearthstoneJSON 导出）
输出：
  docs/data.js  →  window.HS_DATA = { meta, lines: [[t, n, k, g, s, p], ...] }
    t=台词原文（已把字面 \n 换成真换行）  n=角色/卡牌中文名  k=台词类型
    g=原始 TAG  s=来源  p=无声调拼音串（音节用空格分隔，匹配用）
"""
import json, re, sys, time
from collections import Counter
from pathlib import Path

from pypinyin import lazy_pinyin

ROOT = Path(__file__).resolve().parent.parent
STR_DIR = Path(r"D:/hearthstone/Hearthstone/Strings/zhCN")
CARDS_ZH = ROOT / "data_src" / "cards_zhcn.json"
CARDS_EN = ROOT / "data_src" / "cards_enus.json"
OUT = ROOT / "docs" / "data.js"

# 性别 / 种族 token（不是角色名）
RACE_GENDER = {
    "male", "female", "human", "orc", "nightelf", "draenei", "dwarf", "gnome", "troll",
    "tauren", "undead", "bloodelf", "worgen", "goblin", "pandaren", "demon", "dragon",
    "elemental", "beast", "murloc", "mech", "mechagnome", "naga", "ogre", "furbolg",
    "vulpera", "undeadhuman", "highelf", "felorc", "halfelf", "nightborne", "titan",
    "dracthyr", "earthen", "haranir", "ethereal", "gnoll", "quilboar", "centaur",
    "venthyr", "kyrian", "necrolord", "nightfae", "goblin", "kobold", "murloc", "ogre",
}
# 台词类型词（不会出现在角色名里）
KIND_WORDS = {
    "attack", "attacked", "death", "start", "intro", "greetings", "threaten", "thanks", "wow",
    "oops", "thinking", "think", "picked", "concede", "idle", "play", "played", "trigger",
    "summon", "time", "timer", "lowcards", "nocards", "sorry", "emote", "well", "mirror",
    "bossstart", "heropower", "cheer", "celebrate", "brawl", "puzzle", "restart", "victory",
    "defeat", "defeatplayer", "exchange", "misc", "shrine", "complete", "lorebook",
    "coineselect", "error", "generic", "full", "minions", "hand", "mana", "weapon", "stealth",
    "target", "taunt", "just", "need", "lowhealth", "greetings", "response", "festival",
    "holidays", "halloween", "new", "year", "lunar", "winterveil", "winter", "frost", "end",
    "noblegarden", "fire", "pirate", "day", "happy", "holiday", "card", "cards", "turn",
}
# 代码/标签 token（不是角色名）
STOP_TOKENS = {
    "story", "prologue", "mission", "boss", "tutorial", "tb", "hm", "vo", "emote",
    "hero", "announcer", "anno", "expert", "intro", "start", "end", "inmm", "in_game", "hls",
}
# 常见英文短名 → 中文名（en 全名对不上的）
ALIAS = {
    "innkeeper": "旅店老板",
    "announcer": "播报员",
    "bob": "鲍勃",
    "annoyo": "吵吵机器人",
    "ahune": "艾胡恩",
    "mechajar": "机械加拉克苏斯",
    "leeroy": "火车王里诺艾",
    "elise": "伊莉斯·逐星",
    "reno": "雷诺·杰克逊",
    "brann": "布莱恩·铜须",
    "finley": "芬利·莫格顿爵士",
    "uther": "乌瑟尔·光明使者",
    "arthas": "阿尔萨斯",
    "rexxar": "雷克萨",
    "guldan": "古尔丹",
    "anduin": "安度因",
    "thrall": "萨尔",
    "jaina": "吉安娜",
    "malfurion": "玛法里奥",
    "valeera": "瓦莉拉",
    "illidan": "伊利丹",
    "garrosh": "加尔鲁什",
}


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", s.lower())


CHAR_PY = {}


def to_py(m: str) -> str:
    """逐字转无声调拼音，音节用空格分隔；同时收集 汉字→拼音 字典（给前端转查询用）。"""
    out = []
    for ch in m:
        if "\u4e00" <= ch <= "\u9fff":
            v = CHAR_PY.get(ch)
            if v is None:
                v = lazy_pinyin(ch)[0]
                CHAR_PY[ch] = v
            out.append(v)
        else:
            out.append(ch)
    return " ".join(out)


EN_FUZZY = {}   # 英文名片段（前缀/后缀）→ 中文名；有歧义的不收


def load_cards():
    zh = {c["id"]: (c.get("name") or "").strip() for c in json.load(open(CARDS_ZH, encoding="utf-8"))}
    en = {c["id"]: (c.get("name") or "").strip() for c in json.load(open(CARDS_EN, encoding="utf-8"))}
    en2zh = {}
    for cid, en_name in en.items():
        z = zh.get(cid, "")
        key = norm(en_name)
        if key and z and key not in en2zh:
            en2zh[key] = z
    # 英文名前后缀 → 中文名（处理 "Denathrius" ↔ "Sire Denathrius" 这类）
    # 同一片段对应多个不同中文名时，取英文原名最短的那个（通常就是本体）
    for key in sorted(en2zh, key=len):
        z = en2zh[key]
        for n in range(4, len(key) + 1):
            for frag in (key[:n], key[-n:]):
                if frag == key or frag in EN_FUZZY:
                    continue
                EN_FUZZY[frag] = z
    return zh, en2zh


def lookup_en(tok):
    """英文名/片段 → 中文名，找不到返回空串。"""
    k = norm(tok)
    if not k:
        return ""
    return EN_FUZZY.get(k, "")


# ---------- 台词类型（先具体后宽泛，子串匹配） ----------
KIND_RULES = [
    (("ERROR_FULL_MINIONS",), "提示·随从已满"),
    (("ERROR_HAND_FULL",), "提示·手牌已满"),
    (("ERROR_I_ATTACKED",), "提示·已攻击过"),
    (("ERROR_MINION_ATTACKED",), "提示·随从已攻击"),
    (("ERROR_NEED_MANA",), "提示·法力不足"),
    (("ERROR_NEED_WEAPON",), "提示·需要武器"),
    (("ERROR_STEALTH",), "提示·目标潜行"),
    (("ERROR_TARGET",), "提示·无效目标"),
    (("ERROR_TAUNT",), "提示·嘲讽阻挡"),
    (("ERROR_JUST_PLAYED",), "提示·刚上场"),
    (("ERROR_SUMMON_SICKNESS",), "提示·尚未就绪"),
    (("ERROR_SUMMON",), "提示·无法召唤"),
    (("ERROR_GENERIC",), "提示·无法这么做"),
    (("ERROR",), "提示·无法这么做"),
    (("MIRROR_GREETINGS",), "镜像问候"),
    (("MIRROR_START",), "镜像开场"),
    (("GREETINGS_RESPONSE",), "问候回应"),
    (("HAPPY_HOLIDAYS",), "节日祝福"),
    (("HAPPY_HALLOWEEN",), "万圣节"),
    (("HAPPY_NEW_YEAR", "LUNAR_NEW_YEAR"), "春节"),
    (("WINTERVEIL", "FROST_FESTIVAL", "WINTER"), "冬幕节"),
    (("HALLOWS_END",), "万圣节"),
    (("NOBLEGARDEN",), "复活节"),
    (("FIRE_FESTIVAL",), "火焰节"),
    (("PIRATE_DAY",), "海盗节"),
    (("GREETINGS",), "问候"),
    (("RESTART",), "重开"),
    (("BOSSSTART",), "开场白"),
    (("PREMISSION",), "任务前"),
    (("INTRO",), "开场白"),
    (("START",), "开场白"),
    (("ATTACKED",), "被攻击"),
    (("ATTACK",), "攻击"),
    (("DEATH",), "死亡"),
    (("CONCEDE",), "认输"),
    (("THANKS",), "感谢"),
    (("WELL_PLAYED", "WELLPLAYED"), "称赞"),
    (("OOPS",), "失误"),
    (("THREATEN",), "威胁"),
    (("TAUNT",), "威胁"),
    (("WOW",), "惊叹"),
    (("THINK", "THINKING"), "思考"),
    (("PICKED",), "选中"),
    (("SORRY",), "抱歉"),
    (("TIMER",), "超时警告"),
    (("TIME",), "超时警告"),
    (("LOWCARDS", "LOW_CARDS"), "手牌告急"),
    (("NOCARDS", "NO_CARDS"), "无牌可出"),
    (("LOWHEALTH", "LOW_HEALTH", "LOWHP"), "生命告急"),
    (("IDLE",), "待机"),
    (("VICTORY",), "胜利"),
    (("DEFEATPLAYER",), "胜利"),
    (("EXCHANGE",), "交换"),
    (("COINSELECT",), "选牌"),
    (("LOREBOOK",), "典籍"),
    (("PLAYERSTART",), "开场白"),
    (("MISC",), "杂项"),
    (("SHRINE",), "神龛"),
    (("PLAYED",), "登场"),
    (("PLAY",), "登场"),
    (("SUMMON",), "召唤"),
    (("TRIGGER",), "触发"),
    (("EMOTERESPONSE",), "表情回应"),
    (("EMOTE",), "表情"),
    (("DEFEAT",), "击败"),
    (("HEROPOWER",), "英雄技能"),
    (("PUZZLE",), "谜题"),
    (("BRAWL",), "乱斗"),
    (("CHEER",), "欢呼"),
    (("CELEBRATE",), "庆祝"),
    (("COMPLETE",), "完成"),
]


def classify(rest: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", rest).upper().strip("_")
    for keys, label in KIND_RULES:
        for k in keys:
            if k in s:
                return label
    return "其他"


def is_code(tok: str) -> bool:
    t = tok.lower()
    if not t or len(t) <= 1:
        return True
    if t in STOP_TOKENS or t in RACE_GENDER or t in KIND_WORDS:
        return True
    if re.fullmatch(r"\d+[a-z]*", t):
        return True
    if tok.isupper() and (len(tok) <= 4 or re.search(r"\d", tok)):
        return True
    return False


def _zh_variants(cand: str):
    out = [cand]
    if cand and cand[-1].isalpha():
        out.append(cand[:-1] + cand[-1].lower())
        out.append(cand[:-1] + cand[-1].upper())
    if "_" in cand:
        head, rest = cand.split("_", 1)
        if head.upper() != head:
            out.append(head.upper() + "_" + rest)  # Hero_10b → HERO_10b
    return out


def resolve_character(tokens, zh, en2zh):
    """把一串 tag token 解析成中文角色名（尽力而为，失败给英文原名）。"""
    toks = [t for t in tokens if t]
    if not toks:
        return ""
    # 1) 连续片段作卡牌 ID（最长优先）：ULDA_BOSS_01h / GILA_900h / SC_004 / EX1_323h
    best = None
    for i in range(len(toks)):
        for j in range(len(toks), i, -1):
            cand = "_".join(toks[i:j])
            hit = next((zh[v] for v in _zh_variants(cand) if zh.get(v)), "")
            if hit and (best is None or (j - i) > (best[2] - best[1])):
                best = (hit, i, j)
    if best:
        return best[0]
    # 2) 从右往左逐 token 查：别名 → 英文名→中文名 → 片段模糊 → 原样 ID
    for tok in reversed(toks):
        key = tok.lower()
        if key in ALIAS:
            return ALIAS[key]
        if is_code(tok):
            continue
        k = norm(tok)
        if k in en2zh:
            return en2zh[k]
        if zh.get(tok):
            return zh[tok]
        fz = lookup_en(tok)
        if fz:
            return fz
    # 3) 回退：最右边非代码 token 原样返回（英文）
    for tok in reversed(toks):
        if not is_code(tok):
            return tok
    return "_".join(toks)


def _find_card_slice(tokens, zh):
    """在 token 序列里找最长的、能映射到中文卡名的连续片段，返回 (name, i, j) 或 None。"""
    best = None
    for i in range(len(tokens)):
        for j in range(len(tokens), i, -1):
            cand = "_".join(tokens[i:j])
            hit = next((zh[v] for v in _zh_variants(cand) if zh.get(v)), "")
            if hit and (best is None or (j - i) > (best[2] - best[1])):
                best = (hit, i, j)
    return best


def strip_digits(tokens):
    out = list(tokens)
    while out and out[-1].isdigit():
        out.pop()
    return out


def parse_gameplay(tag, zh, en2zh):
    t = tag.replace(" ", "").strip()
    low = t.lower()
    if low.startswith("vo_hero_"):
        parts = t.split("_")
        hid = ("HERO_" + parts[2]) if len(parts) > 2 else ""
        name = next((zh[v] for v in _zh_variants(hid) if zh.get(v)), "")
        rest_toks = parts[3:]
        if not name:
            cand = [x for x in rest_toks if x.lower() not in RACE_GENDER and x.lower() not in KIND_WORDS and not is_code(x)]
            name = resolve_character(cand, zh, en2zh) if cand else ""
            if not name:
                name = hid
        return name, classify("_".join(rest_toks))
    if t.startswith("GAMEPLAY_EMOTE_"):
        body = t[len("GAMEPLAY_EMOTE_"):]
        segs = body.split("_")
        cardid, kind, name = "", "", ""
        for end in range(len(segs), 0, -1):
            cand = "_".join(segs[:end])
            hit = next((zh[v] for v in _zh_variants(cand) if zh.get(v)), "")
            if hit:
                name, cardid, kind = hit, cand, "_".join(segs[end:])
                break
        if not cardid:
            cardid = "_".join(segs[:2]) if len(segs) > 2 else segs[0]
            kind = "_".join(segs[2:]) if len(segs) > 2 else ""
        return name or cardid, classify(kind)
    if t.startswith("VO_"):
        parts = t.split("_")
        gi = next((i for i, x in enumerate(parts) if x in ("Male", "Female")), None)
        if gi is not None and gi >= 1:
            name = resolve_character(parts[1:gi], zh, en2zh)
            kind = classify("_".join(strip_digits(list(parts[gi + 2:]))))
            return name, kind
        body = [x for x in parts[1:] if x]
        while body and body[-1].isdigit():
            body.pop()
        for end in range(len(body), 0, -1):
            cand = "_".join(body[:end])
            hit = next((zh[v] for v in _zh_variants(cand) if zh.get(v)), "")
            if hit:
                return hit, classify("_".join(strip_digits(body[end:])))
        name = resolve_character(body[:1], zh, en2zh)
        return name, classify("_".join(strip_digits(body[1:])))
    return "", classify(t)


def _parse_event_tag(tag, zh, en2zh):
    """处理形如 BossName_Event / BTA_BOSS_03h_BossStart_01 的 tag。"""
    body = [x for x in tag.replace(" ", "").split("_") if x]
    while len(body) > 1 and body[-1].isdigit():
        body.pop()
    if not body:
        return "", "其他"
    best = _find_card_slice(body, zh)
    if best:
        name, i, j = best
        rest = body[:i] + body[j:]
        return name, classify("_".join(rest))
    name_tok = next((x for x in body if not is_code(x)), body[0])
    rest = [x for x in body if x != name_tok]
    return resolve_character([name_tok], zh, en2zh), classify("_".join(rest))


def parse_mission(tag, zh, en2zh):
    if tag.startswith("VO_"):
        parts = tag.replace(" ", "").split("_")
        gi = next((i for i, x in enumerate(parts) if x in ("Male", "Female")), None)
        if gi is not None and gi >= 1:
            name = resolve_character(parts[1:gi], zh, en2zh)
            kind = classify("_".join(strip_digits(list(parts[gi + 2:]))))
            return name, kind
    return _parse_event_tag(tag, zh, en2zh)


def parse_tutorial(tag, zh, en2zh):
    parts = tag.split("_")
    tok = ""
    for x in parts:
        if not re.search(r"TUTORIAL|\d+", x) and x not in ("Intro", "Start", "Attack", "Death"):
            tok = x
            break
    return (resolve_character([tok], zh, en2zh) if tok else ""), "教程"


def load_rows(fn):
    rows = []
    with open(STR_DIR / fn, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i == 0:
                continue
            p = line.rstrip("\n").split("\t")
            if len(p) < 2:
                continue
            tag, text = p[0].strip(), p[1].strip()
            if not tag or not text:
                continue
            if "replace me" in text.lower():
                continue
            rows.append((tag, text))
    return rows


def safe_audio(aid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]", "_", aid)


def main():
    t0 = time.time()
    zh, en2zh = load_cards()
    packidx = ROOT / "docs" / "audio" / "packidx.js"
    audio_set = set()
    audio_map = {}
    if packidx.exists():
        pj = packidx.read_text(encoding="utf-8").strip()
        audio_map = json.loads(pj[len("window.HS_AUDIO="):].rstrip(";"))
        audio_set = set(audio_map.keys())

    lines = []
    stats = {"empty_norm": 0, "by_src": {}, "name_empty": 0, "name_english": Counter(), "audio": 0}

    sources = [
        ("GAMEPLAY_AUDIO.txt", 1, parse_gameplay),
        ("MISSION_AUDIO.txt", 2, parse_mission),
        ("TUTORIAL_AUDIO.txt", 3, parse_tutorial),
    ]
    for fn, sid, parser in sources:
        n_src = 0
        for tag, text in load_rows(fn):
            name, kind = parser(tag, zh, en2zh)
            disp = text.replace("\\n", "\n")
            disp = re.sub(r"</?[bi]>", "", disp)
            m = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", disp.lower())
            if not m:
                stats["empty_norm"] += 1
                continue
            py = to_py(m)
            ab = safe_audio(tag.replace(" ", ""))
            if ab in audio_set:
                af = ab
            elif (ab + "_01") in audio_set:  # 少数占位 TAG 与本地片段名差一个 _01 后缀
                af = ab + "_01"
            else:
                af = ""
            if af:
                stats["audio"] += 1
            lines.append([disp, name, kind, tag, sid, py, af])
            if not name:
                stats["name_empty"] += 1
            elif not re.search(r"[\u4e00-\u9fff]", name):
                stats["name_english"][name] += 1
            n_src += 1
        stats["by_src"][fn] = n_src

    # ---- 维基补充：普通随从 / 法术 / 首领台词（带音频） ----
    n_wiki = 0
    n_wiki_dup = 0
    local_tags = set(x[3].replace(" ", "") for x in lines)
    seen_zh = set()
    for x in lines:  # 本地已有的台词文本（按 归一化文本+角色名）用于去重
        seen_zh.add((re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", x[0].lower()), x[1]))
    wiki_path = ROOT / "data_src" / "wiki_voice.json"
    if wiki_path.exists():
        wiki_items = json.load(open(wiki_path, encoding="utf-8"))
        # 本地台词若没有 TAG 音频，可按（归一化文本 + 角色名）去维基找同句音频
        wiki_by_text = {}
        for it in wiki_items:
            zt = (it.get("t") or "").strip()
            if not zt:
                continue
            k = (re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", zt.lower()), it.get("n", ""))
            if k not in wiki_by_text:
                wiki_by_text[k] = safe_audio((it.get("a") or "").strip())
        for x in lines:
            if x[6]:
                continue
            af = wiki_by_text.get((re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", x[0].lower()), x[1]), "")
            if af and af in audio_set:
                x[6] = af
                stats["audio"] += 1
        for it in wiki_items:
            aid = (it.get("a") or "").strip()
            if not aid or aid in local_tags:
                continue  # 本地数据里已有同一条语音，音频已挂到本地那条
            zh_text = (it.get("t") or "").strip()
            if not zh_text:
                continue
            key = (zh_text, it.get("n", ""))
            if key in seen_zh:
                n_wiki_dup += 1
                continue
            seen_zh.add(key)
            m = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", zh_text.lower())
            if not m:
                continue
            af = safe_audio(aid)
            if af not in audio_set:
                af = ""
            lines.append([zh_text, it.get("n", ""), it.get("k", "其他"), aid, 4, to_py(m), af])
            if af:
                stats["audio"] += 1
            n_wiki += 1
    stats["by_src"]["wiki_voice.json"] = n_wiki

    # ---- 卡牌趣闻（flavor text）：简体 + 繁体（两地文案不同，都收） ----
    n_fl_cn = n_fl_tw = 0
    SKIP_SETS = {"BATTLEGROUNDS", "LETTUCE", "CREDITS", "MISSIONS", "TB", "TUTORIAL"}
    SKIP_TYPES = {"ENCHANTMENT", "HERO_POWER", "GAME_MODE_BUTTON", "MOVE_MINION_HOVER_TARGET"}
    tw_path = ROOT / "data_src" / "cards_zhtw.json"
    tw = {}
    if tw_path.exists():
        tw = {c["id"]: c for c in json.load(open(tw_path, encoding="utf-8"))}
    zh_all = {c["id"]: c for c in json.load(open(CARDS_ZH, encoding="utf-8"))}
    for cid, c in zh_all.items():
        if c.get("set") in SKIP_SETS or c.get("type") in SKIP_TYPES:
            continue
        name = (c.get("name") or "").strip()
        for lang, card, sid, label in (("CN", c, 5, "卡牌趣闻"), ("TW", tw.get(cid), 6, "卡牌趣闻·繁中")):
            if not card:
                continue
            fl = (card.get("flavor") or "").strip()
            if not fl:
                continue
            fl = re.sub(r"</?[bi]>", "", fl)
            m = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", fl.lower())
            if not m:
                continue
            nm = name or (card.get("name") or "").strip()
            tag = "FLAVOR_" + cid + ("" if lang == "CN" else "_TW")
            lines.append([fl, nm, "卡牌趣闻", tag, sid, to_py(m), ""])
            if lang == "CN":
                n_fl_cn += 1
            else:
                n_fl_tw += 1
    stats["by_src"]["flavor_cn"] = n_fl_cn
    stats["by_src"]["flavor_tw"] = n_fl_tw

    # ---- 手工补充（玩家提供 / 官方文本表未收录的语音） ----
    n_manual = 0
    manual_path = ROOT / "data_src" / "manual_lines.json"
    if manual_path.exists():
        for it in json.load(open(manual_path, encoding="utf-8")):
            txt = (it.get("text") or "").strip()
            if not txt:
                continue
            m = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", txt.lower())
            if not m:
                continue
            lines.append([txt, it.get("name", ""), it.get("kind", "其他"), it.get("tag", "MANUAL"), 7, to_py(m), ""])
            n_manual += 1
    stats["by_src"]["manual_lines.json"] = n_manual

    # ---- 酒馆战棋页面（wiki 的「酒馆战棋/」前缀页）里的语音 ----
    n_bg = 0
    bg_path = ROOT / "data_src" / "wiki_bg_voice.json"
    if bg_path.exists():
        existing_keys = set((re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", x[0].lower()), x[1]) for x in lines)
        for it in json.load(open(bg_path, encoding="utf-8")):
            t = (it.get("t") or "").strip()
            if not t:
                continue
            name = it.get("n") or ""
            m = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", t.lower())
            if not m:
                continue
            key = (m, name)
            if key in existing_keys:
                continue
            existing_keys.add(key)
            aid = (it.get("a") or "").strip()
            af = safe_audio(aid) if aid else ""
            if af not in audio_set:
                af = ""
            lines.append([t, name, it.get("k") or "其他", aid or ("BGTXT_%d" % n_bg), 7, to_py(m), af])
            if af:
                stats["audio"] += 1
            n_bg += 1
    stats["by_src"]["wiki_bg_voice.json"] = n_bg

    # ---- 酒馆战棋本地语音（从游戏音频包提取 + 语音识别转写） ----
    n_bgl = 0
    bg_local_path = ROOT / "data_src" / "bg_local_voice.json"
    if bg_local_path.exists():
        existing_keys = set((re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", x[0].lower()), x[1]) for x in lines)
        for it in json.load(open(bg_local_path, encoding="utf-8")):
            t = (it.get("t") or "").strip()
            name = it.get("n") or ""
            aid = (it.get("a") or "").strip()
            af = safe_audio(aid) if aid else ""
            if af not in audio_set:
                af = ""
            if not t:
                # 无语音文本的画面/吼叫音（死亡、攻击等）：保留为「仅音效」条目，
                # 文本为空，只靠角色名检索；没有音频就没有意义，跳过
                if not af:
                    continue
                key = ("\x00audio", af)
                if key in existing_keys:
                    continue
                existing_keys.add(key)
                lines.append(["", name, it.get("k") or "其他", aid, 9, "", af])
                stats["audio"] += 1
                n_bgl += 1
                continue
            m = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", t.lower())
            if not m:
                continue
            key = (m, name)
            if key in existing_keys:
                continue
            existing_keys.add(key)
            sid = 8 if int(it.get("s") or 8) == 8 else 7
            lines.append([t, name, it.get("k") or "其他", aid or ("BGLTXT_%d" % n_bgl), sid, to_py(m), af])
            if af:
                stats["audio"] += 1
            n_bgl += 1
    stats["by_src"]["bg_local_voice.json"] = n_bgl

    meta = {
        "total": len(lines),
        "bySrc": stats["by_src"],
        "builtAt": time.strftime("%Y-%m-%d %H:%M"),
        "nameEmpty": stats["name_empty"],
        "nameEnglish": sum(stats["name_english"].values()),
        "emptySkipped": stats["empty_norm"],
        "audioLines": stats["audio"],
        "srcLabels": {"1": "语音文本", "2": "冒险台词", "3": "新手教程", "4": "中文维基", "5": "卡牌趣闻", "6": "卡牌趣闻·繁中", "7": "酒馆战棋", "8": "酒馆战棋·语音转写", "9": "酒馆战棋·音效"},
        "py": CHAR_PY,
    }
    # 语音位置（包号:偏移:长度）直接写进 data.js：页面点击 ▶ 时不必再单独下载 1.4MB 的 packidx.js
    for x in lines:
        a = x[6]
        if a and a in audio_map:
            pk, of, ln = audio_map[a]
            x[6] = "%d:%d:%d" % (pk, of, ln)
        else:
            x[6] = ""

    # 拼音单独拆成 docs/data-py.js（window.HS_PY，与 lines 下标一一对应）：
    # 台词正文先到就能先搜（字面匹配），拼音到了再补上同音字检索，首屏少下载约 0.8MB。
    py_list = [x[5] for x in lines]
    slim = [x[:5] + ["", x[6]] for x in lines]
    payload = "window.HS_DATA=" + json.dumps({"meta": meta, "lines": slim}, ensure_ascii=False, separators=(",", ":")) + ";\n"
    OUT.write_text(payload, encoding="utf-8")
    OUT_PY = ROOT / "docs" / "data-py.js"
    OUT_PY.write_text("window.HS_PY=" + json.dumps(py_list, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")

    print("总条数:", len(lines), "| 用时 %.1fs" % (time.time() - t0))
    print("各来源:", stats["by_src"], "| 维基去重跳过:", n_wiki_dup)
    print("带音频的台词条数:", stats["audio"], "/", len(lines))
    print("角色名为空:", stats["name_empty"], "| 仍是英文的台词条数:", sum(stats["name_english"].values()),
          "(%.1f%%)" % (100 * sum(stats["name_english"].values()) / max(1, len(lines))))
    print("类型分布:", Counter(x[2] for x in lines).most_common(12))
    print("输出:", OUT, "%.1f MB" % (OUT.stat().st_size / 1e6), "|", OUT_PY.name, "%.1f MB" % (OUT_PY.stat().st_size / 1e6))


if __name__ == "__main__":
    main()
