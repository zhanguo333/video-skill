# 安装短视频拆解技能

把 ZIP 交给运行在本机的 Codex、Claude Code 或支持 SKILL.md 的编程助手，可以直接发下面这句话。

> 请解压这个 ZIP，按 INSTALL.md 把 short-video-breakdown 安装到你能读取的个人技能目录。检查 Python、FFmpeg、ffprobe、yt-dlp 是否可用，并告诉我如何用视频链接调用。

## 安装

完整解压，在含有 SKILL.md 的 short-video-breakdown 文件夹中打开终端。Windows 可使用 python，macOS 或 Linux 可将下列命令中的 python 换成 python3。

| 本机工具 | 命令 | 个人安装位置 |
|---|---|---|
| Codex | `python install.py --agent codex` | 默认 `~/.agents/skills/short-video-breakdown/`。已有同名旧版安装时检查现有位置。 |
| Claude Code | `python install.py --agent claude` | `~/.claude/skills/short-video-breakdown/` |
| 其他支持 Agent Skills 的助手 | `python install.py --skills-dir "<技能父目录>"` | 在指定父目录里创建 `short-video-breakdown/`。 |

也可将解压所得的整个 short-video-breakdown 文件夹直接放入助手的技能父目录。最终层级应为 `技能父目录/short-video-breakdown/SKILL.md`。已有相同版本时，重复运行安装器会确认安装位置；遇到内容不同的现有安装会提示核对。[Codex 技能目录](https://developers.openai.com/codex/skills/) · [Claude Code 技能目录](https://code.claude.com/docs/en/skills)

## 运行依赖与试用

- 推荐 Python 3.11 或 3.12。使用本机包管理器安装 FFmpeg，确保 `ffmpeg -version` 和 `ffprobe -version` 都能运行；抽帧需要提供 scdet、drawtext、xstack 的构建，视频转码使用 libx264。
- 解析公开视频链接需要 yt-dlp。在可用的 Python 环境中运行 `python -m pip install -U yt-dlp`，再运行 `yt-dlp --version`。若可执行文件位于独立环境中，可在 prepare.py 的 `--yt-dlp` 参数中给出路径。
- 对缺少原语言字幕的口播视频，使用 faster-whisper 做本地转写。在用于运行 prepare.py 的 Python 环境中安装 `python -m pip install faster-whisper huggingface-hub`，然后运行 `python -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-small')"` 下载模型一次。已有本地模型可直接用 `--model` 指定目录。独立的语音环境可用 `--asr-python` 指定解释器。
- 打开新聊天，粘贴一条 TikTok、Instagram Reels 或 YouTube Shorts 链接，或说「用 short-video-breakdown 拆解这条视频」。助手需要能运行本机命令并查看图片。完成后，对话中会出现四段反馈，并附可播放的 HTML 报告。无需 CreatOK 账号。
