#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日直播源自动筛活器（含 4K 专版）
- 抓取多个公开上游 m3u
- 主列表：只保留央视 / 卫视 / CGTN，测活后输出
- 4K 列表：用 ffprobe 实测分辨率，只保留真正的 3840 宽以上流
"""
import concurrent.futures as cf
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
OUT_DIR = Path(__file__).parent / "docs"

MAX_PER_CHANNEL = 3          # 主列表每个频道保留几个源
MAX_4K_PER_CHANNEL = 2       # 4K 列表每个频道保留几个源
TIMEOUT = 6                  # 测活超时（秒）
READ_BYTES = 8192
UHD_MIN_WIDTH = 2160         # 判为 4K 的最小宽度
WORKERS = 48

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

# 公网上真正有 4K 信号的频道（用于定向查找，避免全量探测太慢）
KNOWN_4K = {
    "CCTV4K", "CCTV8K", "CCTV16", "CCTV1", "CCTV5", "CCTV6",
    "北京卫视", "东方卫视", "江苏卫视", "浙江卫视", "湖南卫视",
    "广东卫视", "深圳卫视", "大湾区卫视", "上海东方卫视", "苏州4K",
    "河北4K", "四川卫视", "山东卫视", "安徽卫视", "湖北卫视",
}
UHD_NAME = re.compile(r"(4K|8K|UHD|2160)", re.I)


def fetch(url, size=None, timeout=25):
    """带镜像回退的抓取：直连失败时依次尝试国内可达的加速前缀"""
    mirrors = [
        "",  # 直连
        "https://ghfast.top/",
        "https://gh-proxy.com/",
    ]
    last = None
    for m in mirrors:
        target = url if not m else m + url
        try:
            req = urllib.request.Request(target, headers=UA)
            r = urllib.request.urlopen(req, timeout=timeout)
            return r.read(size) if size else r.read()
        except Exception as e:
            last = e
    raise last


def normalize(name):
    n = name.strip()
    n = n.replace("中央电视台", "CCTV").replace("中央电视", "CCTV").replace("中央", "CCTV")

    # CCTV-4K / CCTV-8K 是独立频道，必须优先识别，否则会被误判成 CCTV4 / CCTV8
    m = re.search(r"CCTV[\s\-_]*(4K|8K)", n, re.I)
    if m:
        return "CCTV" + m.group(1).upper()

    m = re.search(r"CCTV[\s\-_]*(\d{1,2})\s*(\+)?", n, re.I)
    if m:
        base = f"CCTV{m.group(1)}{'+' if m.group(2) else ''}"
        # 保留 CCTV16 4K 这类后缀
        if re.search(r"(4K|8K|UHD)", n, re.I):
            base += " 4K"
        return base

    if re.search(r"CGTN", n, re.I):
        return "CGTN" + (re.sub(r"^.*CGTN", "", n, flags=re.I).strip() or "")

    n = re.sub(r"[\s\-_]+", "", n)
    n = re.sub(r"([48])k", r"\1K", n, flags=re.I)   # 苏州4k / 苏州4K 合并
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


def probe_alive(url):
    t = time.time()
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            r.read(READ_BYTES)
        return url, round(time.time() - t, 2)
    except Exception:
        return url, None


def has_ffprobe():
    return shutil.which("ffprobe") is not None


def probe_resolution(url, retry=True):
    """返回 (width, height)，失败返回 (0, 0)"""
    for attempt in range(2 if retry else 1):
        try:
            r = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=width,height", "-of", "json",
                 "-rw_timeout", "15000000", url],
                capture_output=True, text=True, timeout=22,
            )
            d = json.loads(r.stdout) if r.stdout.strip() else {}
            st = (d.get("streams") or [{}])[0]
            w, h = int(st.get("width") or 0), int(st.get("height") or 0)
            if w:
                return w, h
        except Exception:
            pass
    return 0, 0


def is_unreliable(url):
    """过滤掉只在原主人网络内有效的代理流"""
    return "/rtp/" in url or "udpxy" in url.lower()


def write_m3u(path, entries):
    """entries: [(group, tvg_name, display_name, url)]"""
    lines = [f'#EXTM3U x-tvg-url="{EPG}"']
    txt = []
    for group, tvg, display, url in entries:
        lines.append(f'#EXTINF:-1 tvg-name="{tvg}" group-title="{group}",{display}')
        lines.append(url)
        txt.append(f"{group},{tvg},{url}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.with_suffix(".txt").write_text("\n".join(txt) + "\n", encoding="utf-8")


def main():
    candidates = {}
    for u in UPSTREAMS:
        try:
            txt = fetch(u).decode("utf-8", "ignore")
        except Exception as e:
            print(f"[skip] {u.split('/')[-1]} {type(e).__name__}", flush=True)
            continue
        chans = parse_m3u(txt)
        print(f"[ok]   {u.split('/')[-1]} -> {len(chans)}", flush=True)
        for name, url in chans:
            key = normalize(name)
            candidates.setdefault(key, {"raw": name, "urls": []})
            if url not in candidates[key]["urls"]:
                candidates[key]["urls"].append(url)

    print(f"channels before probe: {len(candidates)}", flush=True)

    # ---------- 主列表：测活 ----------
    jobs = [(k, u) for k, info in candidates.items() for u in info["urls"][:6]]
    alive = {}
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(probe_alive, u): (k, u) for k, u in jobs}
        for fut in cf.as_completed(futs):
            k, _ = futs[fut]
            url, cost = fut.result()
            if cost is not None:
                alive.setdefault(k, []).append((cost, url))

    main_entries = []
    res_map = {}

    # ---------- 分辨率探测：给每个频道的候选流测清晰度 ----------
    if has_ffprobe():
        res_pool = []
        taken = set()
        for key, items in alive.items():
            for cost, u in sorted(items)[:3]:
                if not is_unreliable(u) and u not in taken:
                    taken.add(u)
                    res_pool.append((key, u))

        # 4K 相关频道不设"测活"门槛：ffprobe 本身就能验证，避免漏掉真 4K
        for key, info in candidates.items():
            if UHD_NAME.search(info["raw"]) or UHD_NAME.search(key) or key in KNOWN_4K:
                for u in info["urls"][:12]:
                    if not is_unreliable(u) and u not in taken:
                        taken.add(u)
                        res_pool.append((key, u))
        print(f"resolution probe pool: {len(res_pool)}", flush=True)

        with cf.ThreadPoolExecutor(max_workers=24) as ex:
            futs = {ex.submit(probe_resolution, u): (k, u) for k, u in res_pool}
            for fut in cf.as_completed(futs):
                k, u = futs[fut]
                w, h = fut.result()
                if w:
                    res_map.setdefault(k, []).append((h, w, u))

        for k in res_map:
            res_map[k].sort(reverse=True)

    # ---------- 4K 专区：只收实测宽度 >= 2160 的流，单独成组放最前 ----------
    uhd_entries, uhd_keys = [], set()
    if res_map:
        for key in sorted(res_map, key=lambda x: (0 if "CCTV" in x else 1, x)):
            uhd = [(h, w, u) for h, w, u in res_map[key] if w >= UHD_MIN_WIDTH]
            if not uhd:
                continue
            uhd_keys.add(key)
            for h, w, u in uhd[:MAX_4K_PER_CHANNEL]:
                label = key if ("4K" in key or "8K" in key) else f"{key} 4K"
                uhd_entries.append(("4K专区", key, f"{label} [2160P]", u))

    # ---------- 主列表：优先用清晰度最高的源（4K 频道不再重复进央视/卫视组） ----------
    body = []
    for key in sorted(set(alive) | set(res_map), key=lambda x: (0 if "CCTV" in x else 1, x)):
        if key in uhd_keys:
            continue
        picked = []
        if key in res_map:
            seen_h = set()
            for h, w, u in res_map[key][:MAX_PER_CHANNEL]:
                picked.append((h, w, u))
                seen_h.add(u)
            # 不足则用未测出分辨率的补
            for cost, u in sorted(alive.get(key, [])):
                if len(picked) >= MAX_PER_CHANNEL:
                    break
                if u not in seen_h and not is_unreliable(u):
                    picked.append((0, 0, u))
        else:
            for cost, u in sorted(alive.get(key, []))[:MAX_PER_CHANNEL]:
                if not is_unreliable(u):
                    picked.append((0, 0, u))

        for h, w, u in picked:
            tag = f" [{h}P]" if h >= 720 else ""
            group = "央视" if ("CCTV" in key or "CGTN" in key) else "卫视"
            body.append((group, key, f"{key}{tag}", u))

    # 当天一条真 4K 都没探到：把"名字带 4K 但未验证"的源放候选组，不冒充 4K
    if has_ffprobe() and not uhd_entries:
        print("fallback: 补入未验证的 4K 标注源（候选分组）", flush=True)
        used = set()
        for key, info in candidates.items():
            if not (UHD_NAME.search(info["raw"]) or UHD_NAME.search(key)):
                continue
            for cost, u in sorted(alive.get(key, []))[:2]:
                if u in used or is_unreliable(u):
                    continue
                used.add(u)
                body.append(("4K候选(未验证)", key, f"{key}[未验证]", u))

    main_entries = uhd_entries + body
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    write_m3u(OUT_DIR / "live.m3u", main_entries)
    print(f"main: channels={len(alive)} streams={len(main_entries)}", flush=True)
    print(f"4k: channels={len(uhd_keys)} streams={len(uhd_entries)}", flush=True)

    if len(main_entries) < 5:
        print("WARN: too few alive streams", flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
#（注：内容由AI生成）