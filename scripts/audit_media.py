#!/usr/bin/env python3
"""Inspect downloaded MP4s, flag likely reposts, and import reviewed files."""

import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

FIELDS = ("decision", "filename", "source_url", "title", "uploader", "duration_seconds",
          "resolution", "size_mb", "sha256", "similar_to", "rights_status", "notes", "local_path")


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(part)
    return digest.hexdigest()


def probe(path):
    result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                             "stream=width,height:format=duration", "-of", "json", str(path)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise ValueError(f"ffprobe 无法读取 {path}: {result.stderr.strip()}")
    data = json.loads(result.stdout)
    video = data["streams"][0]
    return float(data["format"]["duration"]), f"{video['width']}x{video['height']}"


def frame_hash(path, second):
    result = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(second), "-i", str(path),
                             "-frames:v", "1", "-vf", "scale=9:8,format=gray", "-f", "rawvideo", "-"],
                            capture_output=True, timeout=20)
    data = result.stdout
    if result.returncode or len(data) != 72:
        return None
    value = 0
    for y in range(8):
        for x in range(8):
            value = (value << 1) | (data[y * 9 + x] > data[y * 9 + x + 1])
    return value


def fingerprints(path, duration):
    return frame_hash(path, max(0.1, duration * 0.25)), frame_hash(path, max(0.2, duration * 0.75))


def source_info(path):
    info_path = path.with_suffix(".info.json")
    if info_path.is_file():
        data = json.loads(info_path.read_text(encoding="utf-8"))
        return data.get("webpage_url") or data.get("original_url") or "", data.get("title") or "", data.get("uploader") or ""
    match = re.search(r"(x[a-z0-9]+)$", path.stem, re.I)
    return (f"https://www.dailymotion.com/video/{match.group(1)}" if match else "", "", "")


def inspect(path):
    duration, resolution = probe(path)
    first, second = fingerprints(path, duration)
    return {"path": path, "duration": duration, "resolution": resolution,
            "sha256": sha256(path), "fingerprints": (first, second)}


def similar(a, b):
    if a["sha256"] == b["sha256"]:
        return True
    if abs(a["duration"] - b["duration"]) > max(3, min(a["duration"], b["duration"]) * 0.1):
        return False
    a1, a2 = a["fingerprints"]
    b1, b2 = b["fingerprints"]
    return None not in (a1, a2, b1, b2) and (a1 ^ b1).bit_count() <= 7 and (a2 ^ b2).bit_count() <= 7


def scan(args):
    staged = sorted(args.staging.glob("*.mp4"))
    if not staged:
        raise ValueError(f"暂存目录没有 MP4：{args.staging}")
    existing = sorted(args.library.glob("*.mp4")) if args.library else []
    records = [inspect(path) for path in existing + staged]
    rows = []
    report = []
    for index, record in enumerate(records[len(existing):], start=len(existing)):
        matches = [prior["path"].name for prior in records[:index] if similar(record, prior)]
        source_url, title, uploader = source_info(record["path"])
        row = {"decision": "", "filename": record["path"].name, "source_url": source_url,
               "title": title, "uploader": uploader, "duration_seconds": round(record["duration"], 2),
               "resolution": record["resolution"], "size_mb": round(record["path"].stat().st_size / 1048576, 2),
               "sha256": record["sha256"], "similar_to": "; ".join(matches),
               "rights_status": "未核实", "notes": "需确认失败动作、竖屏裁切和使用条件", "local_path": str(record["path"].resolve())}
        rows.append(row)
        if matches:
            report.append({"file": row["filename"], "similar_to": matches})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    args.duplicate_report.parent.mkdir(parents=True, exist_ok=True)
    args.duplicate_report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"检查 {len(staged)} 条；相近重复 {len(report)} 条；审核表：{args.out}；重复报告：{args.duplicate_report}")
    return 0


def import_reviewed(args):
    with args.review_csv.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    selected = [row for row in rows if row.get("decision", "").strip() in ("导入", "导入-确认非重复")]
    if not selected:
        raise ValueError("审核表里没有 decision=导入 的行")
    if args.manifest.is_file():
        with args.manifest.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames and set(reader.fieldnames) != set(FIELDS):
                raise ValueError(f"累计清单列名与本脚本不一致：{args.manifest}")
            old = list(reader)
    else:
        old = []
    known_urls = {row.get("source_url") for row in old if row.get("source_url")}
    planned = []
    seen_names = set()
    for row in selected:
        path = Path(row["local_path"]).resolve()
        if not path.is_file() or not path.is_relative_to(args.staging.resolve()) or path.name != row["filename"]:
            raise ValueError(f"文件不在暂存目录：{path}")
        if row.get("similar_to", "").strip() and row.get("decision", "").strip() != "导入-确认非重复":
            raise ValueError(f"疑似重复素材需先人工排查：{path.name}；确认是不同事件才填 导入-确认非重复")
        if sha256(path) != row["sha256"]:
            raise ValueError(f"文件内容已变化：{path.name}")
        if path.name in seen_names or (args.library / path.name).exists():
            raise ValueError(f"目标文件名已存在：{path.name}")
        if row.get("source_url") and row["source_url"] in known_urls:
            raise ValueError(f"来源链接已入库：{row['source_url']}")
        seen_names.add(path.name)
        planned.append((path, args.library / path.name, row))
    if args.dry_run:
        print(f"计划导入 {len(planned)} 条到 {args.library}")
        return 0
    args.library.mkdir(parents=True, exist_ok=True)
    copied = []
    try:
        for source, target, row in planned:
            shutil.copy2(source, target)
            copied.append(target)
            if sha256(target) != row["sha256"]:
                raise ValueError(f"复制校验失败：{target}")
            row["local_path"] = str(target.resolve())
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.manifest.with_name(args.manifest.name + ".tmp")
        with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(old + [row for _, _, row in planned])
        temporary.replace(args.manifest)
    except (OSError, ValueError):
        for target in copied:
            target.unlink(missing_ok=True)
        raise
    print(f"已导入 {len(planned)} 条到 {args.library}；累计清单：{args.manifest}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    scan_parser = sub.add_parser("scan")
    scan_parser.add_argument("--staging", type=Path, required=True)
    scan_parser.add_argument("--library", type=Path, help="已有 Pixcall 视频文件夹；用于跨批去重")
    scan_parser.add_argument("--out", type=Path, required=True)
    scan_parser.add_argument("--duplicate-report", type=Path, required=True)
    scan_parser.set_defaults(func=scan)
    import_parser = sub.add_parser("import")
    import_parser.add_argument("--review-csv", type=Path, required=True)
    import_parser.add_argument("--staging", type=Path, required=True)
    import_parser.add_argument("--library", type=Path, required=True)
    import_parser.add_argument("--manifest", type=Path, required=True)
    import_parser.add_argument("--dry-run", action="store_true")
    import_parser.set_defaults(func=import_reviewed)
    args = parser.parse_args()
    try:
        return args.func(args)
    except (OSError, ValueError, KeyError, IndexError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
