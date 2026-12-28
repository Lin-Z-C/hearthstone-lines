# -*- coding: utf-8 -*-
"""从维基批量下载音频 ogg 到 .tmp/audio_raw/（断点续传）。

前置：
  1. data_src/wiki_voice.json（由 tools/parse_wiki.py 生成）
  2. docs/data.js（现有台词库，用来找出本地 TAG 需要补的音频）
  3. .tmp/wiki_cookie.txt（Anubis 会话 cookie，来自 tools/wiki/get_cookie.js；过期会自动重取）

用法：D:/python/python.exe tools/wiki/download_audio.py
依赖：requests；Node + puppeteer-core（仅在 cookie 过期刷新时用到）
"""
import hashlib, json, os, re, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent.parent
BASE = ROOT / ".tmp"
RAW = ROOT / "data_src" / "wiki_raw.jsonl"
VOICE = ROOT / "data_src" / "wiki_voice.json"
DATA_JS = ROOT / "docs" / "data.js"
OUT = BASE / "audio_raw"
COOKIE = BASE / "wiki_cookie.txt"
IDS_FILE = BASE / "audio_ids.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def need_ids():
    """维基语音的音频 id ∪ 本地台词 TAG 中能在维基找到的音频 id"""
    if IDS_FILE.exists():
        return json.load(open(IDS_FILE))
    OUT.mkdir(parents=True, exist_ok=True)
    wiki = json.load(open(VOICE, encoding="utf-8"))
    wiki_ids = set(x["a"] for x in wiki)
    wiki_all = set(wiki_ids)
    for line in open(RAW, encoding="utf-8"):
        if not line.strip():
            continue
        c = json.loads(line).get("content", "")
        if "|合集=CREDITS" in c or "|代码=CRED_" in c:
            continue
        for m in re.finditer(r"\{\{\s*VoiceItem\s*\|([^\n}]*?)\}\}", c):
            p = m.group(1).split("|")
            if len(p) > 2 and p[2].strip():
                wiki_all.add(p[2].strip())
    s = open(DATA_JS, encoding="utf-8").read().strip()
    data = json.loads(s[len("window.HS_DATA="):].rstrip(";"))
    local_tags = set(x[3] for x in data["lines"])
    ids = sorted(wiki_ids | (local_tags & wiki_all))
    json.dump(ids, open(IDS_FILE, "w"))
    return ids


lock = threading.Lock()
cookie_box = {"ck": COOKIE.read_text(encoding="utf-8").strip() if COOKIE.exists() else ""}


def refresh_cookie():
    with lock:
        subprocess.run(["node", str(ROOT / "tools" / "wiki" / "get_cookie.js")], cwd=str(BASE), capture_output=True, timeout=120)
        cookie_box["ck"] = COOKIE.read_text(encoding="utf-8").strip()


def fetch(aid):
    fn = aid + ".ogg"
    path = OUT / fn
    if path.exists() and path.stat().st_size > 500:
        return "skip"
    h = hashlib.md5(fn.encode()).hexdigest()
    url = f"https://wiki.ifindhs.com/images/{h[0]}/{h[:2]}/{fn}"
    for attempt in range(5):
        try:
            r = requests.get(url, headers={"Cookie": cookie_box["ck"], "User-Agent": UA}, timeout=30)
        except Exception:
            time.sleep(1 + attempt)
            continue
        if r.status_code == 200 and len(r.content) > 500 and "html" not in r.headers.get("content-type", ""):
            path.write_bytes(r.content)
            return "ok"
        if r.status_code == 404:
            return "missing"
        if r.status_code in (403, 429):
            time.sleep(1.5 + attempt)
            refresh_cookie()
            continue
        time.sleep(1 + attempt)
    return "fail"


def main():
    ids = need_ids()
    OUT.mkdir(parents=True, exist_ok=True)
    todo = [i for i in ids if not ((OUT / (i + ".ogg")).exists() and (OUT / (i + ".ogg")).stat().st_size > 500)]
    print("total", len(ids), "todo", len(todo), flush=True)
    stats = {"ok": 0, "skip": 0, "missing": 0, "fail": 0}
    missing, t0 = [], time.time()
    with ThreadPoolExecutor(max_workers=12) as ex:
        for i, (aid, res) in enumerate(zip(todo, ex.map(fetch, todo))):
            stats[res] += 1
            if res == "missing":
                missing.append(aid)
            if (i + 1) % 1000 == 0:
                print(f"{i+1}/{len(todo)} {stats} {time.time()-t0:.0f}s", flush=True)
    json.dump(missing, open(BASE / "audio_missing.json", "w"))
    print("DONE", stats, f"{time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
