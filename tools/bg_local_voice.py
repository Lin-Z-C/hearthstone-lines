# -*- coding: utf-8 -*-
"""酒馆战棋本地语音（从炉石安装目录的音频包提取）→ 识别 → 数据源。

子命令：
  map       扫描本地音频包索引 + 维基（中文/英文）→ .tmp/bg_map.json
  extract   UnityPy 解码目标片段为 wav（.tmp/bg_wav）
  encode    ffmpeg 转 mp3（.tmp/bg_mp3）
  batches   生成 ASR 批次（.tmp/bg_asr/batch-NNN.wav + manifest）
  import    读回 ASR 结果 → .tmp/bg_asr_text.json
  finalize  合并成 data_src/bg_local_voice.json
  pack      追加新音频到 docs/audio/pack-03.bin 并更新 packidx.js

依赖：UnityPy（D:/python）、imageio_ffmpeg、项目内 parse_wiki.py
"""
import glob
import io
import json
import os
import re
import subprocess
import sys
import time
import wave
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = ROOT / ".tmp"
HS_WIN = Path("D:/hearthstone/Hearthstone/Data/Win")
NAMES_JSON = TMP / "audio_names.json"
BG_RAW = TMP / "wiki_bg_raw.jsonl" if (TMP / "wiki_bg_raw.jsonl").exists() else ROOT / "data_src" / "wiki_bg_raw.jsonl"
MAP_JSON = TMP / "bg_map.json"
WAV_DIR = TMP / "bg_wav"
TRIM_DIR = TMP / "bg_trim"
MP3_DIR = TMP / "bg_mp3"
ASR_DIR = TMP / "bg_asr"
ASR_TEXT = TMP / "bg_asr_text.json"
FINAL_JSON = ROOT / "data_src" / "bg_local_voice.json"
GG_CACHE = TMP / "wiki_gg_cache.json"

sys.path.insert(0, str(ROOT / "tools"))


# ----------------------------------------------------------------------------- 扫描
def scan_names(force=False):
    if NAMES_JSON.exists() and not force:
        return json.load(open(NAMES_JSON, encoding="utf-8"))
    import UnityPy
    UnityPy.config.FALLBACK_UNITY_VERSION = "2022.3.22f1"
    files = []
    for pat in ["*-audio-*.unity3d"]:
        files += glob.glob(str(HS_WIN / pat))
    files = [f for f in files if not os.path.basename(f).startswith(("cardasset", "carddef", "initial_", "cardtexture"))]
    out = {}
    for f in files:
        b = os.path.basename(f)
        try:
            env = UnityPy.load(f)
            for o in env.objects:
                if o.type.name == "AudioClip":
                    try:
                        n = o.read().m_Name
                        out.setdefault(n, []).append(b)
                    except Exception:
                        pass
        except Exception:
            pass
    json.dump(out, open(NAMES_JSON, "w", encoding="utf-8"), ensure_ascii=False)
    return out


# ----------------------------------------------------------------------------- 词尾 → 中文类型
KIND_RULES = [
    (r"_Buddy_(?:[A-Za-z]+_)?Play", "登场（伙伴）"),
    (r"_BG_Play", "登场"),
    (r"_EnterPlay(?:[_]?\d+)?$", "登场"),
    (r"_Play(?:[_]?\d+)?$", "登场"),
    (r"_BG_Attack(?:[_]?\d+)?$", "攻击"),
    (r"_Attack(?:[_]?\d+)?$", "攻击"),
    (r"_BG_Death", "死亡"),
    (r"_Death(?:[_]?\d+)?$", "死亡"),
    (r"_Deathrattle", "亡语"),
    (r"_NewGame", "游戏开始"),
    (r"_AfterShopUpgrade", "升级酒馆"),
    (r"_Hire", "招揽随从"),
    (r"_AfterTriple", "三连之后"),
    (r"_Triple", "三连"),
    (r"_FirstPlace", "吃鸡"),
    (r"_CombatWin", "战斗胜利"),
    (r"_CombatLoss", "战斗失利"),
    (r"_ShopToCombat", "进入战斗"),
    (r"_AfterFreezing", "冻结之后"),
    (r"_AfterSelling", "出售之后"),
    (r"_RecruitSmallMinion", "招募小型随从"),
    (r"_RecruitMediumMinion", "招募中型随从"),
    (r"_RecruitLargeMinion", "招募大型随从"),
    (r"_Ahead", "领先"),
    (r"_Behind", "落后"),
    (r"_Flavor", "闲聊"),
    (r"_Idle", "闲置"),
    (r"_General", "通用"),
    (r"_Emote_Greetings", "表情·问候"),
    (r"_Emote_HeroGreetings", "表情·英雄问候"),
    (r"_Emote_BartenderGreetings", "表情·调酒师问候"),
    (r"_Emote_Thanks", "表情·感谢"),
    (r"_Emote_Wow", "表情·惊叹"),
    (r"_Emote_Threaten", "表情·威胁"),
    (r"_Emote_Sorry", "表情·抱歉"),
    (r"_Emote_Oops", "表情·失误"),
    (r"_Emote_Concede", "表情·认输"),
    (r"_Emote_WellPlayed", "表情·打得好"),
    (r"_Emote_Well_Played", "表情·打得好"),
    (r"_Winstreak", "连胜"),
    (r"_WinStreak", "连胜"),
    (r"_Knockout", "淘汰"),
    (r"_BartenderPicked", "调酒师被选中"),
    (r"_BartenderSelected", "调酒师被选中"),
    (r"_Picked", "被选中"),
    (r"_RecruitWork", "招募"),
    (r"_Greetings", "问候"),
    (r"_HeroGreetings", "英雄问候"),
    (r"_BartenderGreetings", "调酒师问候"),
]


def guess_kind(clip):
    for pat, k in KIND_RULES:
        if re.search(pat, clip, re.I):
            return k
    if clip.startswith("VO_BGBAR_"):
        return "选择英雄"
    return "其他"


# ----------------------------------------------------------------------------- 维基数据
def load_wiki():
    rows = [json.loads(l) for l in open(BG_RAW, encoding="utf-8") if l.strip()]
    cards, aid2, bar2name, en2title = {}, {}, {}, {}
    for r in rows:
        c = r.get("content", "")
        mc = re.search(r"\|\s*代码\s*=\s*([^\n|}]+)", c)
        code = mc.group(1).strip() if mc else ""
        mn = re.search(r"#vardefine\s*:\s*名称\s*\|\s*([^}]+)\}\}", c)
        nm = mn.group(1).strip() if mn else re.sub(r"^酒馆战棋/", "", r["title"]).strip()
        me = re.search(r"#vardefine\s*:\s*name\s*\|\s*([^}]+)\}\}", c)
        en = me.group(1).strip() if me else ""
        mt = re.search(r"\|\s*类型\s*=\s*([^\n|]+)", c)
        tp = mt.group(1).strip() if mt else ""
        if code:
            cards[code] = (nm, tp)
        if en:
            en2title[en.lower()] = r["title"]
        for b in re.findall(r"VO_(BGBAR_\d+)_", c):
            bar2name.setdefault(b, nm)
        for vm in re.finditer(r"\{\{\s*VoiceItem\s*\|([^\n]*?)\}\}", c):
            p = [x.strip() for x in vm.group(1).split("|")]
            if len(p) >= 3 and p[2]:
                aid2[p[2]] = (nm, tp, p[1], p[3] if len(p) > 3 else "")
    return cards, aid2, bar2name, en2title


def gg_lookup(code, cache):
    """英文维基搜音频 ID → 英文卡名 → 中文维基页名。"""
    if code in cache:
        return cache[code]
    import urllib.request
    import urllib.parse
    res = {"en": "", "zh": "", "type": ""}
    try:
        u = "https://hearthstone.wiki.gg/api.php?action=query&list=search&srsearch=" + urllib.parse.quote('"%s"' % code) + "&format=json&srlimit=1"
        d = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 hs-lines"}), timeout=15).read())
        hits = d.get("query", {}).get("search", [])
        if hits:
            t = hits[0]["title"]
            if t.startswith("Battlegrounds/"):
                res["en"] = t[len("Battlegrounds/"):]
    except Exception:
        pass
    cache[code] = res
    return res


# ----------------------------------------------------------------------------- map
def cmd_map():
    names = scan_names()
    zh_clip = {}
    for n, bs in names.items():
        z = [b for b in bs if "zhcn" in b]
        if z:
            zh_clip[n] = sorted(z)[0]
    cards, aid2, bar2name, en2title = load_wiki()
    allcodes = sorted(cards.keys(), key=len, reverse=True)

    def code_match(clip):
        body = clip[3:] if clip.startswith("VO_") else clip
        for c in allcodes:
            if body.startswith(c + "_"):
                return c
        return None

    target = [n for n in zh_clip if n.startswith(("VO_BG", "VO_TB_BaconShop_"))]
    # 经典随从（维基酒馆页代码 BG_<原代码>）
    classic = {}
    for c, (nm, tp) in cards.items():
        if c.startswith("BG_") and tp == "随从":
            orig = c[3:]
            clips = [n for n in zh_clip if n.startswith(orig + "_") or n.startswith("VO_" + orig + "_")]
            if clips:
                classic[c] = (nm, clips)
    classic_clip = {cl: (c, nm) for c, (nm, clips) in classic.items() for cl in clips}

    gg_cache = json.load(open(GG_CACHE, encoding="utf-8")) if GG_CACHE.exists() else {}
    out = []
    stats = Counter()
    unmatched = []
    for clip in target:
        e = {"c": clip, "b": zh_clip[clip], "n": "", "t": "", "k": "", "z": "", "s": "", "code": ""}
        if clip == "VO_BGBAR_01_Male_Human_MasterNguyen_01":
            e.update(n="调酒师鲍勃", t="调酒师", k="选择英雄", s="manual", code="BGBAR_01")
            out.append(e); stats["manual"] += 1; continue
        if clip.startswith("VO_BG31_000_"):
            e.update(n="调酒师鲍勃", t="英雄", k=guess_kind(clip), s="manual", code="BG31_000")
            out.append(e); stats["manual"] += 1; continue
        if clip in aid2:
            nm, tp, kraw, z = aid2[clip]
            kk = kraw_map(kraw) or guess_kind(clip)
            e.update(n=nm, t=tp, k=kk, z=clean(z), s="wiki_voiceitem", code="")
        elif code_match(clip):
            c = code_match(clip)
            nm, tp = cards[c]
            e.update(n=nm, t=tp, k=guess_kind(clip), s="code", code=c)
        elif re.match(r"VO_(BGBAR_\d+)_", clip) and re.match(r"VO_(BGBAR_\d+)_", clip).group(1) in bar2name:
            b = re.match(r"VO_(BGBAR_\d+)_", clip).group(1)
            e.update(n=bar2name[b], t="调酒师", k=guess_kind(clip), s="bgbarcode", code=b)
        else:
            m = re.match(r"VO_((?:BG[A-Za-z0-9]*_\d+[A-Za-z0-9]*|BGDUO_\d+|BGS_\d+|TB_[A-Za-z0-9_]+?))_", clip)
            code = m.group(1) if m else ""
            if not code and clip.startswith("VO_BGBAR_"):
                code = "_".join(clip.split("_")[:3])  # VO_BGBAR_01_Male... -> BGBAR_01
            if code.startswith("BGBAR_"):
                # 调酒师：英文名在片段名末尾（MasterNguyen）
                tail = clip.split("_")[-2] if clip.endswith("_01") else clip.split("_")[-1]
                r = gg_lookup("Master Nguyen" if "MasterNguyen" in clip else tail, gg_cache)
                if r.get("en"):
                    page = en2title.get(r["en"].lower())
                    nm = re.sub(r"^酒馆战棋/", "", page).strip() if page else r["en"]
                    e.update(n=nm, t="调酒师", k=guess_kind(clip), s="wiki_gg", code=code)
                    out.append(e); stats["wiki_gg"] += 1; continue
            r = gg_lookup(code, gg_cache) if code else {"en": "", "zh": ""}
            nm = ""
            tp = ""
            if r.get("en"):
                page = en2title.get(r["en"].lower())
                if page:
                    nm = re.sub(r"^酒馆战棋/", "", page).strip()
                else:
                    nm = r["en"]
            if nm:
                e.update(n=nm, t="随从", k=guess_kind(clip), s="wiki_gg", code=code)
            else:
                e.update(k=guess_kind(clip), code=code)
                unmatched.append(clip)
        out.append(e)
        stats[e["s"] or "unmatched"] += 1

    # 经典随从
    for clip, (c, nm) in classic_clip.items():
        e = {"c": clip, "b": zh_clip[clip], "n": nm, "t": "随从", "k": guess_kind(clip), "z": "", "s": "classic", "code": c}
        if clip in aid2 and aid2[clip][3]:
            e["z"] = clean(aid2[clip][3])
        out.append(e)
        stats["classic"] += 1

    json.dump(gg_cache, open(GG_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    json.dump(out, open(MAP_JSON, "w", encoding="utf-8"), ensure_ascii=False)
    print("目标片段", len(out), dict(stats))
    print("卡数", len(set(x["n"] for x in out if x["n"])), "| 有维基中文", sum(1 for x in out if x["z"]), "| 需ASR", sum(1 for x in out if x["n"] and not x["z"]))
    print("类型分布", Counter(x["t"] for x in out).most_common(10))
    print("action 分布", Counter(x["k"] for x in out).most_common(20))
    if unmatched:
        print("未匹配", len(unmatched), unmatched[:10])


def clean(s):
    if not s:
        return ""
    sys.path.insert(0, str(ROOT / "tools"))
    import parse_wiki as P
    return P.clean_text(s)


KIND_NORM = [
    ("和对手战斗", "战斗开始"), ("游戏进场", "游戏开始"), ("酒馆进入战场", "进入战斗"),
    ("领先时进入战场", "进入战斗"), ("空档闲聊", "闲聊"), ("趣味爆料", "闲聊"),
    ("触发三连", "三连"), ("获得三连", "三连"), ("冻结随从", "冻结"),
    ("出售随从", "出售"), ("回应", "回应"), ("跟班", "其他"),
]


def kraw_map(kraw):
    import parse_wiki as P
    raw = (kraw or "").strip()
    if raw.startswith("选择"):
        return "选择英雄"
    k = P.map_kind(raw) or ""
    k = re.sub(r"\d+$", "", k).strip()
    for a, b in KIND_NORM:
        if k.startswith(a):
            k = b; break
    if not k or k == "其他" or "[" in k or ":" in k or len(k) > 10:
        return ""
    return k


# ----------------------------------------------------------------------------- extract
def cmd_extract():
    import UnityPy
    UnityPy.config.FALLBACK_UNITY_VERSION = "2022.3.22f1"
    mp = [x for x in json.load(open(MAP_JSON, encoding="utf-8")) if x["n"] and x["b"]]
    WAV_DIR.mkdir(parents=True, exist_ok=True)
    by_bundle = defaultdict(list)
    for x in mp:
        by_bundle[x["b"]].append(x["c"])
    todo = {c for cs in by_bundle.values() for c in cs if not (WAV_DIR / (c + ".wav")).exists()}
    print("待提取", len(todo), "bundle", len(by_bundle), flush=True)
    got = 0
    t0 = time.time()
    for b, clips in by_bundle.items():
        need = [c for c in clips if c in todo]
        if not need:
            continue
        try:
            env = UnityPy.load(str(HS_WIN / b))
        except Exception as e:
            print("ERR bundle", b, repr(e)[:80]); continue
        want = set(need)
        for o in env.objects:
            if o.type.name != "AudioClip":
                continue
            try:
                c = o.read()
            except Exception:
                continue
            if c.m_Name in want:
                try:
                    for k, v in c.samples.items():
                        (WAV_DIR / (c.m_Name + ".wav")).write_bytes(v)
                        got += 1
                except Exception as e:
                    print("ERR clip", c.m_Name, repr(e)[:60])
        if got and got % 500 < 20:
            print(" ...", got, "%.0fs" % (time.time() - t0), flush=True)
    print("提取完成", got, "总 wav", len(list(WAV_DIR.glob("*.wav"))), "%.0fs" % (time.time() - t0))


# ----------------------------------------------------------------------------- encode
def _trim_wav(src, dst, thresh=110, pad=0.12):
    import numpy as np
    w = wave.open(str(src), "rb")
    ch, sw, fr, nf = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
    raw = w.readframes(nf); w.close()
    if sw != 2:
        open(dst, "wb").write(open(src, "rb").read()); return
    a = np.frombuffer(raw, dtype="<i2")
    if ch > 1:
        a2 = a.reshape(-1, ch)
        env = np.abs(a2).max(axis=1)
    else:
        env = np.abs(a)
    idx = np.where(env > thresh)[0]
    if len(idx) == 0:
        s, e = 0, len(env)
    else:
        p = int(pad * fr)
        s = max(0, idx[0] - p); e = min(len(env), idx[-1] + p)
    out = raw[s * 2 * ch: e * 2 * ch]
    o = wave.open(str(dst), "wb")
    o.setnchannels(ch); o.setsampwidth(sw); o.setframerate(fr); o.writeframes(out); o.close()


def cmd_encode():
    import imageio_ffmpeg
    from concurrent.futures import ThreadPoolExecutor
    TRIM_DIR.mkdir(parents=True, exist_ok=True); MP3_DIR.mkdir(parents=True, exist_ok=True)
    mp = [x for x in json.load(open(MAP_JSON, encoding="utf-8")) if x["n"]]
    FF = imageio_ffmpeg.get_ffmpeg_exe()
    # 1) 静音裁剪
    todo = [x["c"] for x in mp if (WAV_DIR / (x["c"] + ".wav")).exists() and not (TRIM_DIR / (x["c"] + ".wav")).exists()]
    if todo:
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(lambda c: _trim_wav(WAV_DIR / (c + ".wav"), TRIM_DIR / (c + ".wav")), todo))
    print("裁剪完成", len(list(TRIM_DIR.glob("*.wav"))), flush=True)

    # 2) 转 mp3
    def conv(c):
        out = MP3_DIR / (c + ".mp3")
        if out.exists() and out.stat().st_size > 300:
            return "skip"
        r = subprocess.run([FF, "-y", "-loglevel", "error", "-i", str(TRIM_DIR / (c + ".wav")), "-ac", "1", "-ar", "22050", "-b:a", "24k", "-map_metadata", "-1", str(out)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "ok" if out.exists() and out.stat().st_size > 300 else "fail"
    clips = [x["c"] for x in mp if (TRIM_DIR / (x["c"] + ".wav")).exists()]
    st = Counter()
    with ThreadPoolExecutor(max_workers=8) as ex:
        for r in ex.map(conv, clips):
            st[r] += 1
    tot = sum(p.stat().st_size for p in MP3_DIR.glob("*.mp3"))
    print("编码完成", dict(st), "mp3 数", len(list(MP3_DIR.glob("*.mp3"))), "合计 %.1f MB" % (tot / 1e6), flush=True)


# ----------------------------------------------------------------------------- batches
def cmd_batches(per_batch=140, max_sec=330, gap=1.5):
    import imageio_ffmpeg
    from concurrent.futures import ThreadPoolExecutor
    ASR_DIR.mkdir(parents=True, exist_ok=True)
    ASR16 = TMP / "bg_asr16"; ASR16.mkdir(parents=True, exist_ok=True)
    FF = imageio_ffmpeg.get_ffmpeg_exe()
    mp = json.load(open(MAP_JSON, encoding="utf-8"))
    need = [x for x in mp if x["n"] and not x["z"] and (TRIM_DIR / (x["c"] + ".wav")).exists()]
    # 按卡名+类型排序，方便阅读核对
    need.sort(key=lambda x: (x["n"], x["t"], x["c"]))
    # 统一转成 16k 单声道 wav，保证批次可拼接
    def norm(c):
        out = ASR16 / (c + ".wav")
        if out.exists() and out.stat().st_size > 1000:
            return
        subprocess.run([FF, "-y", "-loglevel", "error", "-i", str(TRIM_DIR / (c + ".wav")), "-ac", "1", "-ar", "16000", "-acodec", "pcm_s16le", str(out)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    todo = [x["c"] for x in need if not (ASR16 / (x["c"] + ".wav")).exists()]
    if todo:
        print("统一采样率", len(todo), flush=True)
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(norm, todo))
    batches = []; cur = []; cur_t = 0.0
    for x in need:
        w = wave.open(str(ASR16 / (x["c"] + ".wav")), "rb")
        dur = w.getnframes() / w.getframerate(); w.close()
        if cur and (len(cur) >= per_batch or cur_t + dur + gap > max_sec):
            batches.append(cur); cur = []; cur_t = 0.0
        cur.append((x["c"], dur)); cur_t += dur + gap
    if cur:
        batches.append(cur)
    total_dur = 0.0
    for bi, b in enumerate(batches, 1):
        out = ASR_DIR / ("batch-%03d.wav" % bi)
        man = []
        ww = wave.open(str(out), "wb")
        params = None
        t = 0.0
        for c, dur in b:
            w = wave.open(str(ASR16 / (c + ".wav")), "rb")
            if params is None:
                params = (w.getnchannels(), w.getsampwidth(), w.getframerate())
                ww.setnchannels(params[0]); ww.setsampwidth(params[1]); ww.setframerate(params[2])
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == params, c
            frames = w.readframes(w.getnframes()); w.close()
            ww.writeframes(frames)
            man.append({"c": c, "a": round(t, 2), "b": round(t + dur, 2)})
            t += dur
            ww.writeframes(b"\x00" * int(params[2] * gap) * params[1] * params[0])
            t += gap
        ww.close()
        json.dump(man, open(ASR_DIR / ("batch-%03d.json" % bi), "w", encoding="utf-8"), ensure_ascii=False)
        total_dur += t
        print("batch", bi, "clips", len(b), "duration %.0fs" % t, "size %.1fMB" % (out.stat().st_size / 1e6))
    print("总批次", len(batches), "片段", len(need), "总时长 %.0f 分钟" % (total_dur / 60))


# ----------------------------------------------------------------------------- import ASR
def cmd_import():
    seg_lines = re.compile(r"\[(\d+):([\d.]+),(\d+):([\d.]+),(\d+)\]\s*(.*)")
    retry_clips = set()
    rlist = TMP / "bg_retry.json"
    if rlist.exists():
        retry_clips = set(json.load(open(rlist, encoding="utf-8")))
    per = defaultdict(list)  # clip -> [(batch, st, en, text)]
    for bj in sorted(ASR_DIR.glob("batch-*.json")):
        txt = bj.with_suffix(".txt")
        if not txt.exists():
            continue
        man = json.load(open(bj, encoding="utf-8"))
        segs = []
        for line in txt.read_text(encoding="utf-8").splitlines():
            m = seg_lines.search(line)
            if not m:
                continue
            st = int(m.group(1)) * 60 + float(m.group(2))
            en = int(m.group(3)) * 60 + float(m.group(4))
            t = m.group(6).strip()
            if t:
                segs.append((st, en, t))
        for st, en, t in segs:
            hits = []
            for item in man:
                ov = min(en, item["b"] + 0.35) - max(st, item["a"] - 0.35)
                if ov > 0.3:
                    hits.append((ov, item["c"]))
            if len(hits) == 1:  # 跨多个片段的不明确，交给重试批次
                per[hits[0][1]].append((bj.stem, st, en, t))
    # 重试批次覆盖同名片段
    retry_batches = sorted({b for c in retry_clips for b, *_ in per.get(c, [])})
    texts = {}
    for c, segs in per.items():
        has_retry = any(b >= "batch-013" for b, *_ in segs)
        if has_retry:
            segs = [x for x in segs if x[0] >= "batch-013"]
        segs.sort(key=lambda x: x[1])
        buf = ""
        for _, st, en, t in segs:
            if not buf:
                buf = t
            elif t in buf or buf.endswith(t):
                continue
            elif buf.endswith(("。", "！", "？", "，", "、")):
                buf += t
            else:
                buf += "，" + t
        if buf:
            texts[c] = buf
    json.dump(texts, open(ASR_TEXT, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("有文本片段", len(texts))


# ----------------------------------------------------------------------------- finalize
def cmd_finalize():
    mp = json.load(open(MAP_JSON, encoding="utf-8"))
    asr = json.load(open(ASR_TEXT, encoding="utf-8")) if ASR_TEXT.exists() else {}
    out = []
    for x in mp:
        if not x["n"]:
            continue
        if x["z"]:
            t = x["z"]; src = 7
        else:
            t = (asr.get(x["c"]) or "").strip(); src = 8
        if not t:
            # 没有语音文本（死亡 / 攻击时的吼叫等）：仍保留为「仅音效」条目，
            # 挂在对应角色名下，按角色名搜索时可以看到并播放
            out.append({"n": x["n"], "k": x["k"], "a": x["c"], "t": "", "s": 9})
            continue
        t = re.sub(r"\s+", " ", t).strip()
        # 去掉首尾多余标点（保留句尾）
        t = t.strip(" -—")
        if not t:
            out.append({"n": x["n"], "k": x["k"], "a": x["c"], "t": "", "s": 9})
            continue
        out.append({"n": x["n"], "k": x["k"], "a": x["c"], "t": t, "s": src})
    json.dump(out, open(FINAL_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("bg_local_voice.json", len(out), "条 | 来源", Counter(x["s"] for x in out), "| 卡数", len(set(x["n"] for x in out)))
    print("类型", Counter(x["k"] for x in out).most_common(15))


# ----------------------------------------------------------------------------- pack
def cmd_pack():
    mp = json.load(open(MAP_JSON, encoding="utf-8"))
    fin = json.load(open(FINAL_JSON, encoding="utf-8"))
    need_clips = [x["a"] for x in fin]
    packidx_path = ROOT / "docs" / "audio" / "packidx.js"
    pj = packidx_path.read_text(encoding="utf-8").strip()
    idx = json.loads(pj[len("window.HS_AUDIO="):].rstrip(";"))
    old_keys = set(idx)
    todo = [c for c in need_clips if c not in old_keys]
    # 去重保持顺序
    seen = set(); todo2 = []
    for c in todo:
        if c not in seen:
            seen.add(c); todo2.append(c)
    todo = todo2
    print("需要新增音频", len(todo), "已有", len(need_clips) - len(todo))
    # 起始包号 = 现有最大 + 1
    maxpk = max((v[0] for v in idx.values()), default=-1)
    pack_no = maxpk + 1
    dst = ROOT / "docs" / "audio"
    LIMIT = 90 * 1024 * 1024
    out = None; off = LIMIT; total = 0
    files = []
    for c in todo:
        mp3 = MP3_DIR / (c + ".mp3")
        if not mp3.exists():
            print("缺 mp3", c); continue
        key = re.sub(r"[^A-Za-z0-9_\-]", "_", c)
        if key in idx:
            continue
        data = mp3.read_bytes()
        if off + len(data) > LIMIT:
            if out: out.close()
            out = open(dst / ("pack-%02d.bin" % pack_no), "wb")
            files.append("pack-%02d.bin" % pack_no)
            off = 0; pack_no += 1
        out.write(data)
        idx[key] = [pack_no - 1, off, len(data)]
        off += len(data); total += len(data)
    if out: out.close()
    packidx_path.write_text("window.HS_AUDIO=" + json.dumps(idx, separators=(",", ":")) + ";\n", encoding="utf-8")
    print("新增包", files, "合计 %.1f MB" % (total / 1e6), "| packidx 条目", len(idx))


def cmd_stats():
    mp = json.load(open(MAP_JSON, encoding="utf-8"))
    print(Counter(x["s"] for x in mp))
    print(Counter(x["k"] for x in mp).most_common(30))
    print(Counter((x["t"], bool(x["z"])) for x in mp).most_common(15))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "map"
    if cmd == "scan":
        scan_names(force=True)
    elif cmd == "map":
        cmd_map()
    elif cmd == "extract":
        cmd_extract()
    elif cmd == "encode":
        cmd_encode()
    elif cmd == "batches":
        cmd_batches(*(int(a) if a.isdigit() else float(a) for a in sys.argv[2:]))
    elif cmd == "import":
        cmd_import()
    elif cmd == "finalize":
        cmd_finalize()
    elif cmd == "pack":
        cmd_pack()
    elif cmd == "stats":
        cmd_stats()
    else:
        print("unknown", cmd)
