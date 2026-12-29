#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""用炉石本地中文音频包补齐「有文本但缺 ▶」的台词。

data.js 里没有音频的条目（大多是冒险模式台词与部分触发台词）里，有约 1.4 万条的
TAG 与本地 zhcn 音频包中的片段同名——之前只下载过维基的 ogg，没有从本地包提取。
本脚本把这些片段提取出来、裁剪静音、转 mp3，追加成新的 pack-NN.bin 并更新 packidx.js。

用法:
    python tools/fill_local_audio.py scan      # 生成 .tmp/lf_targets.json
    python tools/fill_local_audio.py extract   # UnityPy 解码 wav → .tmp/lf_wav
    python tools/fill_local_audio.py encode    # 裁剪 + ffmpeg 转 mp3 → .tmp/lf_mp3
    python tools/fill_local_audio.py pack      # 打包进 docs/audio/pack-NN.bin 并更新 packidx.js
    python tools/fill_local_audio.py all
"""
import json
import os
import re
import subprocess
import sys
import time
import wave
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = ROOT / ".tmp"
HS_WIN = Path("D:/hearthstone/Hearthstone/Data/Win")
AUDIO_NAMES = TMP / "audio_names.json"
DOCS = ROOT / "docs"
PACKIDX = DOCS / "audio" / "packidx.js"
DATA_JS = DOCS / "data.js"
TARGETS = TMP / "lf_targets.json"
LF_WAV = TMP / "lf_wav"
LF_TRIM = TMP / "lf_trim"
LF_MP3 = TMP / "lf_mp3"


def safe_audio(aid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]", "_", aid)


def load_idx():
    pj = PACKIDX.read_text(encoding="utf-8").strip()
    return json.loads(pj[len("window.HS_AUDIO="):].rstrip(";"))


def cmd_scan():
    names = json.load(open(AUDIO_NAMES, encoding="utf-8"))
    # 本地 zhcn 片段名按「安全化」后的名字建索引（TAG 与片段名可能带空格/撇号）
    zh_safe = {}
    for n in names:
        if any("zhcn" in b for b in names[n]):
            zh_safe.setdefault(safe_audio(n), n)
    pj = DATA_JS.read_text(encoding="utf-8").strip()
    data = json.loads(pj[len("window.HS_DATA="):].rstrip(";"))
    idx = load_idx()
    targets = {}
    skipped_no_zh = 0
    for r in data["lines"]:
        if r[6]:
            continue
        k = safe_audio(r[3].replace(" ", ""))
        if k in zh_safe:
            key, clip = k, zh_safe[k]
        elif k + "_01" in zh_safe:
            key, clip = k + "_01", zh_safe[k + "_01"]
        else:
            skipped_no_zh += 1
            continue
        if key in idx:
            continue
        targets[key] = {"clip": clip, "tag": r[3], "text": r[0][:40], "name": r[1]}
    json.dump(targets, open(TARGETS, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("待补片段", len(targets), "| 本地无中文音频", skipped_no_zh, flush=True)


def cmd_extract():
    import UnityPy
    UnityPy.config.FALLBACK_UNITY_VERSION = "2022.3.22f1"
    names = json.load(open(AUDIO_NAMES, encoding="utf-8"))
    targets = json.load(open(TARGETS, encoding="utf-8"))
    LF_WAV.mkdir(parents=True, exist_ok=True)
    by_bundle = defaultdict(list)
    missing = []
    for key, t in targets.items():
        clip = t["clip"]
        bs = [b for b in names.get(clip, []) if "zhcn" in b]
        if not bs:
            missing.append(key)
            continue
        if not (LF_WAV / (key + ".wav")).exists():
            by_bundle[bs[0]].append(key)
    total = sum(len(v) for v in by_bundle.values())
    print("待提取", total, "bundle", len(by_bundle), "| 无 zhcn 包", len(missing), flush=True)
    got = 0
    t0 = time.time()
    for bi, (b, need) in enumerate(by_bundle.items(), 1):
        want = {targets[k]["clip"]: k for k in need}
        try:
            env = UnityPy.load(str(HS_WIN / b))
        except Exception as e:
            print("ERR bundle", b, repr(e)[:80], flush=True)
            continue
        for o in env.objects:
            if o.type.name != "AudioClip":
                continue
            try:
                c = o.read()
            except Exception:
                continue
            if c.m_Name in want:
                try:
                    for _, v in c.samples.items():
                        (LF_WAV / (want[c.m_Name] + ".wav")).write_bytes(v)
                        got += 1
                        break
                except Exception as e:
                    print("ERR clip", c.m_Name, repr(e)[:60], flush=True)
        if bi % 20 == 0:
            print(" ...", bi, "/", len(by_bundle), "got", got, "%.0fs" % (time.time() - t0), flush=True)
    print("提取完成", got, "wav 总数", len(list(LF_WAV.glob("*.wav"))), "%.0fs" % (time.time() - t0), flush=True)


def _trim_wav(src, dst, thresh=110, pad=0.12):
    import numpy as np
    w = wave.open(str(src), "rb")
    ch, sw, fr, nf = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
    raw = w.readframes(nf)
    w.close()
    if sw != 2:
        Path(dst).write_bytes(Path(src).read_bytes())
        return
    a = np.frombuffer(raw, dtype="<i2")
    if ch > 1:
        env = np.abs(a.reshape(-1, ch)).max(axis=1)
    else:
        env = np.abs(a)
    idx = np.where(env > thresh)[0]
    if len(idx) == 0:
        s, e = 0, len(env)
    else:
        p = int(pad * fr)
        s = max(0, idx[0] - p)
        e = min(len(env), idx[-1] + p)
    out = raw[s * 2 * ch: e * 2 * ch]
    o = wave.open(str(dst), "wb")
    o.setnchannels(ch)
    o.setsampwidth(sw)
    o.setframerate(fr)
    o.writeframes(out)
    o.close()


def cmd_encode():
    import imageio_ffmpeg
    LF_TRIM.mkdir(parents=True, exist_ok=True)
    LF_MP3.mkdir(parents=True, exist_ok=True)
    targets = json.load(open(TARGETS, encoding="utf-8"))
    clips = [c for c in targets if not (LF_MP3 / (c + ".mp3")).exists()]
    print("待编码", len(clips), flush=True)
    t0 = time.time()
    todo = [c for c in clips if (LF_WAV / (c + ".wav")).exists() and not (LF_TRIM / (c + ".wav")).exists()]
    if todo:
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(lambda c: _trim_wav(LF_WAV / (c + ".wav"), LF_TRIM / (c + ".wav")), todo))
    FF = imageio_ffmpeg.get_ffmpeg_exe()

    def conv(c):
        if not (LF_TRIM / (c + ".wav")).exists():
            return "nowav"
        out = LF_MP3 / (c + ".mp3")
        subprocess.run([FF, "-y", "-loglevel", "error", "-i", str(LF_TRIM / (c + ".wav")), "-ac", "1", "-ar", "22050",
                        "-b:a", "24k", "-map_metadata", "-1", str(out)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "ok" if out.exists() and out.stat().st_size > 300 else "fail"

    st = Counter()
    with ThreadPoolExecutor(max_workers=8) as ex:
        for i, r in enumerate(ex.map(conv, clips)):
            st[r] += 1
            if (i + 1) % 2000 == 0:
                print(" 编码", i + 1, dict(st), "%.0fs" % (time.time() - t0), flush=True)
    tot = sum(p.stat().st_size for p in LF_MP3.glob("*.mp3"))
    print("编码完成", dict(st), "mp3 数", len(list(LF_MP3.glob("*.mp3"))), "合计 %.1f MB" % (tot / 1e6),
          "%.0fs" % (time.time() - t0), flush=True)


def cmd_pack():
    targets = json.load(open(TARGETS, encoding="utf-8"))
    idx = load_idx()
    dst = DOCS / "audio"
    maxpk = max((v[0] for v in idx.values()), default=-1)
    pack_no = maxpk + 1
    LIMIT = 90 * 1024 * 1024
    out = None
    off = LIMIT
    total = 0
    files = []
    added = 0
    missing = 0
    for key in sorted(targets):
        if key in idx:
            continue
        mp3 = LF_MP3 / (key + ".mp3")
        if not mp3.exists():
            missing += 1
            continue
        data = mp3.read_bytes()
        if off + len(data) > LIMIT:
            if out:
                out.close()
            out = open(dst / ("pack-%02d.bin" % pack_no), "wb")
            files.append("pack-%02d.bin" % pack_no)
            off = 0
            pack_no += 1
        out.write(data)
        idx[key] = [pack_no - 1, off, len(data)]
        off += len(data)
        total += len(data)
        added += 1
    if out:
        out.close()
    PACKIDX.write_text("window.HS_AUDIO=" + json.dumps(idx, separators=(",", ":")) + ";\n", encoding="utf-8")
    print("新增包", files, "合计 %.1f MB" % (total / 1e6), "| 新增条目", added, "缺 mp3", missing,
          "| packidx 条目", len(idx), flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "scan"
    if cmd in ("all", "scan"):
        cmd_scan()
    if cmd in ("all", "extract"):
        cmd_extract()
    if cmd in ("all", "encode"):
        cmd_encode()
    if cmd in ("all", "pack"):
        cmd_pack()
