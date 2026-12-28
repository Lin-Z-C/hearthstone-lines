# -*- coding: utf-8 -*-
"""把 .tmp/audio_raw/*.ogg 转成 docs/audio/<safe>.mp3（单声道 22.05kHz 24kbps）。"""
import os, re, sys, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import imageio_ffmpeg

from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent.parent
BASE = str(ROOT / ".tmp")
SRC = os.path.join(BASE, "audio_raw")
DST = str(ROOT / "docs" / "audio")
os.makedirs(DST, exist_ok=True)
FF = imageio_ffmpeg.get_ffmpeg_exe()

def safe(stem):
    return re.sub(r"[^A-Za-z0-9_\-]", "_", stem)

def conv(fn):
    stem = fn[:-4]
    out = os.path.join(DST, safe(stem) + ".mp3")
    if os.path.exists(out) and os.path.getsize(out) > 500:
        return "skip"
    src = os.path.join(SRC, fn)
    if os.path.getsize(src) < 500:
        return "skip"
    import subprocess
    subprocess.run([FF, "-y", "-loglevel", "error", "-i", src, "-ac", "1", "-ar", "22050", "-b:a", "24k", "-map_metadata", "-1", out],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.path.exists(out) and os.path.getsize(out) > 500:
        return "ok"
    return "fail"

def main():
    files = sorted(f for f in os.listdir(SRC) if f.endswith(".ogg"))
    t0 = time.time(); stats = {"ok": 0, "skip": 0, "fail": 0}; fails = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for i, (fn, res) in enumerate(zip(files, ex.map(conv, files))):
            stats[res] += 1
            if res == "fail": fails.append(fn)
            if (i + 1) % 2000 == 0:
                print(f"{i+1}/{len(files)} {stats} {time.time()-t0:.0f}s", flush=True)
    total = sum(os.path.getsize(os.path.join(DST, f)) for f in os.listdir(DST))
    print("DONE", stats, "| mp3 files:", len(os.listdir(DST)), "| total %.1f MB" % (total / 1e6), "| fails:", fails[:5], flush=True)
    if fails: open(os.path.join(BASE, "encode_fails.txt"), "w").write("\n".join(fails))

if __name__ == "__main__":
    main()
