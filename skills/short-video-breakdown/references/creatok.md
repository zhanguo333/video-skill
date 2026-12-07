# CreatOK 输入与输出对照

对照依据为用户提供的工作台截图、CreatOK 发布的网页客户端和官方 CLI 技能文档。以下记录用于解释格式来源，日常拆解直接读取原视频。

## 可见的原版提示

网页点「分析」后交给 Agent 的中文消息如下，两行之间有一个空行。客户端还标记来源 `tiktok-transcript` 和分析技能。字幕与视觉请求自身的可见请求体没有 prompt 字段。服务端模型指令未公开；本技能的中文分析提示见 [拆解提示词](analysis.md)。[公开页面](https://www.creatok.ai/zh/tiktok-transcript-generator) · [前端分析入口和渲染组件](https://www.creatok.ai/_next/static/immutable/chunks/37t0400clvpi6.js)

```text
请分析这个视频。

{视频分享链接}
```

| 环节 | 路径与输入 | 可见输出 |
|---|---|---|
| 公开页解析分享链接 | POST `/api/public/tiktok-transcript-generator/resolve`，提交 `tiktok_url` | `data.video_id`；纯数字 ID 可跳过解析 |
| 公开页创建字幕任务 | POST `/api/public/tiktok-transcript-generator/tasks`，提交 `video_id, request_id, locale` | `data.text` 完整字幕、`data.data[].{time,content}` 字幕行，可附 `source, video, task_uid, visualAttempt` |
| 工作台生成视觉分析 | POST `/app/api/ai-tasks/tiktok-transcript/video-analysis`，提交 `task_uid, locale` | 视觉任务状态，完成后读取 `visual.result` |
| 读取视觉结果 | GET `/api/public/tiktok-transcript-generator/video-analysis` 或工作台同名路径，传 `locale` 和按来源适用的 `task_uid, video_id, asset_uid` | 可处理 `processing/completed/failed`，结果含 `locale, scenes, decomposition` |

公开页的字幕创建请求有代码佐证；登录工作台的字幕创建请求未核实。以上字段反映核对时前端所用数据。[公开页提交实现](https://www.creatok.ai/_next/static/immutable/chunks/2-vm_nrs6q4ek.js) · [共享视觉组件](https://www.creatok.ai/_next/static/immutable/chunks/37t0400clvpi6.js)

## 结果对应

- **脚本文案** 取自平台字幕或语音识别，行内用开始时间和原文。分镜内音频另存。本技能另支持用户要求的屏幕叙事文案，并标明来源。
- **分镜** 含 `sequence, section, start, end, title, shot_type, camera_type, camera_angle, camera_motion, visual_desc, sound_desc, scripts`。`scripts[]` 有 `start, end, content, type, speaker`。四个摄影标签按景别、设备／机位类型、角度、运动排序。声音描述留在数据中，台词在卡片底部。
- **内容结构** 的 `decomposition` 带 `source, revision, baseRevision, toc, breakdown`；每章含 `section, reference, analysis`。本地报告只使用呈现所需的 `toc, breakdown`。章节引用回指本章原声；没有台词时为 null。
- **Codex 对话** 生成四段反馈。在 CreatOK 官方通用 CLI 中，`content analyze` 的视频分支返回 `data.result.visual.result`，其中的镜内台词不能证明存在独立字幕轨。[官方技能仓库](https://github.com/EchoSell/creatok-skills)

同款护肤片的公开页显示 01:36 和 14 段字幕，其历史文本示例与截图中的视觉版七章有区别。截图用作版式和字段参照，章节数量与命名由每条原片决定。
