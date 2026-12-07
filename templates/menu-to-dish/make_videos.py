#!/usr/bin/env python3
"""Render SeEat GTA-style menu-to-dish videos from a portable JSON manifest."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

KINDS = {1: "一道菜", 2: "两道菜", 3: "三道菜"}


def run(command: list[str]) -> None:
    subprocess.run(command, check=True)


def probe(path: Path) -> dict:
    raw = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration:stream=codec_type,width,height", "-of", "json", str(path)]
    )
    return json.loads(raw)


def source_path(root: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


def render(
    root: Path, config: dict, series: str, group: list[dict], output_dir: Path,
    overwrite: bool,
) -> Path:
    count = len(group)
    if count not in KINDS:
        raise ValueError(f"Group size {count} is unsupported")
    video_seconds = float(config["video_seconds"])
    image_seconds = float(config["image_seconds"])
    tail_seconds = float(config["tail_seconds"])
    duration = count * (video_seconds + image_seconds) + tail_seconds
    first, last = int(group[0]["number"]), int(group[-1]["number"])
    label = f"{first:02d}-{last:02d}" if first != last else f"{first:02d}"
    series_name = "GTA" if series == "gta" else "Lucia"
    target = output_dir / f"SeEat_{series_name}_{KINDS[count]}_转场_{label}.mp4"
    if target.exists() and not overwrite:
        raise FileExistsError(f"{target} exists; use --overwrite to replace it")
    staged = output_dir / (target.stem + ".tmp.mp4")

    command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for item in group:
        command += ["-i", str(source_path(root, item["video"]))]
    for item in group:
        command += [
            "-loop", "1", "-framerate", "30", "-t", str(image_seconds),
            "-i", str(source_path(root, item["image"])),
        ]
    command += [
        "-loop", "1", "-framerate", "30", "-t", str(tail_seconds),
        "-i", str(source_path(root, config["end_card"])),
        "-stream_loop", "-1", "-i", str(source_path(root, config["music"])),
    ]
    filters = []
    segments = []
    for index, item in enumerate(group):
        start = float(item.get("start", 0))
        filters.append(
            f"[{index}:v]trim=start={start}:duration={video_seconds},"
            "setpts=PTS-STARTPTS,fps=30,"
            "scale=720:1280:force_original_aspect_ratio=increase,"
            f"crop=720:1280,setsar=1,format=yuv420p[v{index}]"
        )
        filters.append(
            f"[{count + index}:v]scale=720:1280,"
            "zoompan=z='min(zoom+0.00065,1.03)':d=45:s=720x1280:fps=30,"
            f"trim=duration={image_seconds},setpts=PTS-STARTPTS,"
            "drawbox=c=white@0.18:t=fill:enable='lt(t,0.067)',"
            f"format=yuv420p[p{index}]"
        )
        segments += [f"[v{index}]", f"[p{index}]"]
    filters.append(
        f"[{2 * count}:v]scale=720:1280,fps=30,"
        f"trim=duration={tail_seconds},setpts=PTS-STARTPTS,"
        "format=yuv420p[tail]"
    )
    filters.append("".join(segments) + f"[tail]concat=n={2 * count + 1}:v=1:a=0[v]")
    filters.append(
        f"[{2 * count + 1}:a]atrim=duration={duration},"
        f"asetpts=PTS-STARTPTS,afade=t=out:st={duration - 0.28}:d=0.28[a]"
    )
    command += [
        "-filter_complex", ";".join(filters), "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-r", "30", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", "-t", str(duration), str(staged),
    ]
    try:
        run(command)
        result = probe(staged)
        actual = float(result["format"]["duration"])
        video = next(s for s in result["streams"] if s["codec_type"] == "video")
        if abs(actual - duration) > 0.05 or (video["width"], video["height"]) != (720, 1280):
            raise RuntimeError(f"Output validation failed: {staged}")
        if not any(s["codec_type"] == "audio" for s in result["streams"]):
            raise RuntimeError(f"Output has no audio: {staged}")
        os.replace(staged, target)
    finally:
        if staged.exists():
            staged.unlink()
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.json", help="JSON config path, relative to script")
    parser.add_argument("--series", choices=["all", "gta", "lucia"], default="all")
    parser.add_argument("--output-dir", help="Output folder; default is ./output")
    parser.add_argument("--limit", type=int, help="Render only the first N groups of each series")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print the render plan")
    parser.add_argument("--overwrite", action="store_true", help="Replace files with the same name")
    args = parser.parse_args()

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        parser.error("ffmpeg and ffprobe must be available on PATH")
    root = Path(__file__).resolve().parent
    config_path = source_path(root, args.config)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if int(config["group_size"]) != 3:
        parser.error("This template supports group_size=3")
    if float(config["image_seconds"]) != 1.5:
        parser.error("This template supports image_seconds=1.5")
    required = [config["end_card"], config["music"]]
    for series_items in config["series"].values():
        for item in series_items:
            required += [item["video"], item["image"]]
    missing = sorted({str(source_path(root, path)) for path in required
                      if not source_path(root, path).is_file()})
    if missing:
        parser.error("Missing media:\n" + "\n".join(missing))

    output_dir = Path(args.output_dir).resolve() if args.output_dir else root / "output"
    selected = ["gta", "lucia"] if args.series == "all" else [args.series]
    planned = []
    for series in selected:
        items = sorted(config["series"][series], key=lambda item: int(item["number"]))
        numbers = [int(item["number"]) for item in items]
        if len(numbers) != len(set(numbers)):
            parser.error(f"Duplicate numbers in {series}")
        groups = [items[i:i + 3] for i in range(0, len(items), 3)]
        if args.limit is not None:
            groups = groups[:args.limit]
        planned.extend((series, group) for group in groups)
    for series, group in planned:
        print(f"{series}: {', '.join(str(item['number']) for item in group)}")
    if args.dry_run:
        print(f"{len(planned)} videos planned")
        return 0
    output_dir.mkdir(parents=True, exist_ok=True)
    for series, group in planned:
        result = render(root, config, series, group, output_dir, args.overwrite)
        print(f"CREATED {result}")
    print(f"Done: {len(planned)} videos")
    return 0


if __name__ == "__main__":
    sys.exit(main())

