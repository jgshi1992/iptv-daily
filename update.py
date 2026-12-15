#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日直播源自动筛活器
- 抓取多个公开上游 m3u
- 只保留央视 / 卫视 / CGTN
- 并发测活，每个频道最多保留 N 个可用源（按响应速度排序）
- 输出 docs/live.m3u + docs/live.txt
"""
import concurrent.futures as cf
import re
import sys
import time
import urllib.request
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
OUT_DIR = Path(__file__).parent / "docs"
MAX_PER_CHANNEL = 3          # 每个频道保留几个源
TIMEOUT = 6                  # 测活超时（秒）
READ_BYTES = 8192            # 只读前若干字节判断是否能出流

UPSTREAMS = [
    "https://raw.githubusercontent.com/best-fan/iptv-sources/master/cn_all.m3u8",
    "https://live.zbds.top/tv/iptv4.m3u",
    "https://raw.githubusercontent.com/CCSH/IPTV/refs/heads/main/live.m3u",
    "https://raw.githubusercontent.com/zilong7728/Collect-IPTV/refs/heads/main/best_sorted.m3u",
    "https://guovin.github.io/iptv-api/ipv4.m3u",
]

EPG = "https://epg.51zmt.top:8000/easytv.xml"

KEEP = re.compile(r"(CCTV|中央电视|卫视|CGTN)", re.I)
DROP = re.compile(r"(购物|测试|付费|成人|广告|4K试看|预告片|频道列表|^\s*$)", re.I)


def fetch(url, size=None, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    r = urllib.request.urlopen(req, timeout=timeout)
    return r.read(size) if size else r.read()


def normalize(name):
    n = name.strip()
    n = n.replace("中央电视台", "CCTV").replace("中央电视", "CCTV").replace("中央", "CCTV")
    m = re.search(r"CCTV[\s\-_]*(\d{1,2})\s*(\+)?", n, re.I)
    if m:
        return f"CCTV{m.group(1)}{'+' if m.group(2) else ''}"
    if re.search(r"CGTN", n, re.I):
        return "CGTN" + (re.sub(r"^.*CGTN", "", n, flags=re.I).strip() or "")
    n = re.sub(r"[\s\-_]+", "", n)
    return n


def parse_m3u(text):
    out = []
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("#EXTINF"):
            name = ln.rsplit(",", 1)[-1].strip()
            if not name or not KEEP.search(name) or DROP.search(name):
                continue
            for j in range(i + 1, min(i + 5, len(lines))):
                if lines[j].startswith("http"):
                    out.append((name, lines[j].strip()))
                    break
    return out


def probe(url):
    t = time.time()
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            r.read(READ_BYTES)
        return url, round(time.time() - t, 2)
    except Exception:
        return url, None


def main():
    candidates = {}
    for u in UPSTREAMS:
        try:
            txt = fetch(u).decode("utf-8", "ignore")
        except Exception as e:
            print(f"[skip] {u} -> {type(e).__name__}", flush=True)
            continue
        chans = parse_m3u(txt)
        print(f"[ok]   {u} -> {len(chans)} eligible", flush=True)
        for name, url in chans:
            key = normalize(name)
            candidates.setdefault(key, {"raw": name, "urls": []})
            if url not in candidates[key]["urls"]:
                candidates[key]["urls"].append(url)

    print(f"channels before probe: {len(candidates)}", flush=True)

    # 每个频道最多测 6 个候选，避免爆炸
    jobs = []
    for key, info in candidates.items():
        info["urls"] = info["urls"][:6]
        for url in info["urls"]:
            jobs.append((key, url))

    alive = {}
    with cf.ThreadPoolExecutor(max_workers=48) as ex:
        futs = {ex.submit(probe, u): (k, u) for k, u in jobs}
        for fut in cf.as_completed(futs):
            k, u = futs[fut]
            url, cost = fut.result()
            if cost is not None:
                alive.setdefault(k, []).append((cost, url))

    result = []
    for key, items in alive.items():
        items.sort(key=lambda x: x[0])
        for cost, url in items[:MAX_PER_CHANNEL]:
            result.append((key, candidates[key]["raw"], url, cost))

    result.sort(key=lambda x: (0 if "CCTV" in x[0] else 1, x[0]))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    lines = [f'#EXTM3U x-tvg-url="{EPG}"']
    txt_lines = []
    for key, raw, url, cost in result:
        group = "央视" if "CCTV" in key or "CGTN" in key else "卫视"
        lines.append(f'#EXTINF:-1 tvg-name="{key}" group-title="{group}",{key}')
        lines.append(url)
        txt_lines.append(f"{group},{key},{url}")

    (OUT_DIR / "live.m3u").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (OUT_DIR / "live.txt").write_text("\n".join(txt_lines) + "\n", encoding="utf-8")

    print(f"RESULT channels={len(alive)} streams={len(result)}", flush=True)
    if len(result) < 5:
        print("WARN: too few alive streams", flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
