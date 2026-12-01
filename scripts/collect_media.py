#!/usr/bin/env python3
"""Discover Dailymotion candidates and download reviewed public URLs."""

import argparse
import csv
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.dailymotion.com/videos"
FIELDS = "id,title,duration,owner.screenname,width,height"
FOOD = re.compile(r"cook|bake|cake|food|kitchen|pancake|pizza|egg|bread|chocolate|blender|mixer|pan|pot|dough|dessert", re.I)
FAIL = re.compile(r"fail|fall|drop|spill|explode|break|burn|disaster|accident|oops|mess|collapse|burst", re.I)
DM_ID = re.compile(r"x[a-z0-9]+", re.I)


def source_id(value):
    match = re.search(r"/video/(x[a-z0-9]+)", value, re.I)
    return (match.group(1) if match else value).lower()


def known_ids(manifest, existing_dir):
    used = set()
    if manifest:
        with manifest.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                url = row.get("来源链接") or row.get("source_url") or ""
                if url:
                    used.add(source_id(url))
    if existing_dir:
        for path in existing_dir.glob("*.mp4"):
            match = re.search(r"(x[a-z0-9]+)", path.stem, re.I)
            if match:
                used.add(match.group(1).lower())
    return used


def fetch_page(term, page, limit, owner):
    params = {"search": term, "page": page, "limit": limit, "fields": FIELDS}
    if owner:
        params["owners"] = owner
    request = urllib.request.Request(API + "?" + urllib.parse.urlencode(params), headers={"User-Agent": "seeat-video-skill/1.0"})
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.load(response)


def score(item):
    title = item.get("title") or ""
    duration = float(item.get("duration") or 0)
    points = 3 * bool(FOOD.search(title)) + 3 * bool(FAIL.search(title))
    points += 1 if 6 <= duration <= 90 else 0
    points += 1 if (item.get("height") or 0) > (item.get("width") or 0) else 0
    return points


def search(args):
    terms = [line.strip() for line in args.terms.read_text(encoding="utf-8-sig").splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not terms:
        raise ValueError("关键词文件为空")
    used = known_ids(args.manifest, args.existing_dir)
    candidates = {}
    errors = []
    for term in terms:
        for page in range(1, args.pages + 1):
            try:
                data = fetch_page(term, page, args.limit, args.owner)
            except (OSError, ValueError) as exc:
                errors.append(f"{term} page {page}: {exc}")
                break
            for item in data.get("list", []):
                video_id = str(item.get("id") or "").lower()
                duration = float(item.get("duration") or 0)
                if not DM_ID.fullmatch(video_id) or video_id in used or not args.min_seconds <= duration <= args.max_seconds:
                    continue
                if video_id not in candidates:
                    candidates[video_id] = {
                        "id": video_id, "url": f"https://www.dailymotion.com/video/{video_id}",
                        "title": item.get("title") or "", "uploader": item.get("owner.screenname") or "",
                        "duration_seconds": duration, "width": item.get("width"), "height": item.get("height"),
                        "matched_terms": [], "score": score(item),
                    }
                if term not in candidates[video_id]["matched_terms"]:
                    candidates[video_id]["matched_terms"].append(term)
            if not data.get("has_more"):
                break
    rows = sorted(candidates.values(), key=lambda x: (-x["score"], x["duration_seconds"], x["id"]))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"候选 {len(rows)} 条；已排除现有 ID {len(used)} 个；结果：{args.out}")
    for error in errors:
        print(f"检索失败：{error}", file=sys.stderr)
    return 1 if errors and not rows else 0


def selection_urls(path):
    urls = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        if DM_ID.fullmatch(value):
            value = f"https://www.dailymotion.com/video/{value}"
        parsed = urllib.parse.urlparse(value)
        if parsed.scheme not in ("https", "http") or not parsed.netloc:
            raise ValueError(f"无效视频链接或 Dailymotion ID：{value}")
        if value not in urls:
            urls.append(value)
    return urls


def download(args):
    urls = selection_urls(args.selection)
    if not urls:
        raise ValueError("待下载清单为空")
    if len(urls) > args.max_items:
        raise ValueError(f"本批 {len(urls)} 条超过 --max-items {args.max_items}；请分批或明确提高上限")
    used = known_ids(args.manifest, args.existing_dir)
    args.staging.mkdir(parents=True, exist_ok=True)
    archive = args.staging / "download-archive.txt"
    failures = []
    for url in urls:
        video_id = source_id(url)
        if video_id in used:
            print(f"跳过已收录：{url}")
            continue
        command = [args.yt_dlp, "--no-playlist", "--no-overwrites", "--write-info-json",
                   "--download-archive", str(archive), "--merge-output-format", "mp4",
                   "--remux-video", "mp4", "-o", str(args.staging / "%(extractor)s-%(id)s.%(ext)s"), url]
        if args.dry_run:
            print(f"计划下载：{url}")
            continue
        result = subprocess.run(command, check=False)
        if result.returncode:
            failures.append(url)
        else:
            print(f"已处理：{url}")
    if failures:
        print(f"失败 {len(failures)} 条：" + ", ".join(failures), file=sys.stderr)
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    search_parser = sub.add_parser("search", help="按关键词检索公开 Dailymotion 元数据")
    search_parser.add_argument("--terms", type=Path, required=True)
    search_parser.add_argument("--out", type=Path, required=True)
    search_parser.add_argument("--owner", help="可选：Dailymotion 上传账号 ID")
    search_parser.add_argument("--pages", type=int, default=2)
    search_parser.add_argument("--limit", type=int, default=100)
    search_parser.add_argument("--min-seconds", type=float, default=6)
    search_parser.add_argument("--max-seconds", type=float, default=900)
    search_parser.add_argument("--manifest", type=Path)
    search_parser.add_argument("--existing-dir", type=Path)
    search_parser.set_defaults(func=search)
    download_parser = sub.add_parser("download", help="下载人工选中的公开链接")
    download_parser.add_argument("--selection", type=Path, required=True, help="每行一个网页链接或 Dailymotion ID")
    download_parser.add_argument("--staging", type=Path, required=True)
    download_parser.add_argument("--yt-dlp", default="yt-dlp")
    download_parser.add_argument("--max-items", type=int, default=25)
    download_parser.add_argument("--manifest", type=Path)
    download_parser.add_argument("--existing-dir", type=Path)
    download_parser.add_argument("--dry-run", action="store_true")
    download_parser.set_defaults(func=download)
    args = parser.parse_args()
    if args.command == "search" and (args.pages < 1 or not 1 <= args.limit <= 100 or args.min_seconds < 0 or args.max_seconds < args.min_seconds):
        parser.error("检索页数、每页数量或时长范围无效")
    if args.command == "download" and args.max_items < 1:
        parser.error("--max-items 必须大于 0")
    try:
        return args.func(args)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
