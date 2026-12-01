#!/usr/bin/env python3
"""Show three frames from each staged MP4 for a quick first-pass review."""

import argparse
import io
import json
import math
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staging", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    files = sorted(args.staging.glob("*.mp4"))
    if not files:
        parser.error("暂存目录没有 MP4")
    width, height, columns = 160, 285, 6
    sheet = Image.new("RGB", (columns * width, math.ceil(len(files) * 3 / columns) * (height + 30)), "white")
    draw = ImageDraw.Draw(sheet)
    for index, path in enumerate(files):
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
        if probe.returncode:
            print(f"跳过无法读取的视频：{path.name}")
            continue
        duration = float(json.loads(probe.stdout)["format"]["duration"])
        for part, ratio in enumerate((0.2, 0.5, 0.8)):
            result = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(max(0.1, duration * ratio)),
                                     "-i", str(path), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                                    capture_output=True)
            if not result.stdout:
                continue
            with Image.open(io.BytesIO(result.stdout)) as frame:
                frame.thumbnail((width, height))
                tile = index * 3 + part
                x, y = tile % columns * width, tile // columns * (height + 30)
                sheet.paste(frame, (x + (width - frame.width) // 2, y))
                draw.text((x + 3, y + height + 2), f"{path.stem[:18]} {ratio:.0%}", fill="black")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(args.out, quality=85)
    print(f"预览：{args.out}；视频数：{len(files)}")


if __name__ == "__main__":
    main()
