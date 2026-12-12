# 清单与执行方式

视觉模型负责看图选字并定位。渲染器按传入的框做几何避让，不会自行识别人脸。先按 EXIF 转正，再在整张图上量取坐标。每个框用 `[左, 上, 右, 下]` 表示，横坐标除以图宽，纵坐标除以图高，左上为原点，范围 0～1。坐标不能照搬示例。

## 清单示例

将一批照片写入一个 UTF-8 JSON 数组。路径相对清单文件，或用本次会话中原图的绝对路径。

```json
[
  {
    "input": "portrait.jpg",
    "character": "静",
    "faces": [[0.36, 0.10, 0.61, 0.38]],
    "avoid": [[0.61, 0.43, 0.72, 0.57]],
    "subjects": [[0.25, 0.38, 0.68, 0.97]]
  },
  {
    "input": "friends.jpg",
    "character": "聚。",
    "faces": [[0.12, 0.19, 0.31, 0.46], [0.65, 0.21, 0.85, 0.48]]
  },
  {"input": "night.jpg", "character": "夜", "faces": [], "strength": 0.45}
]
```

- 必填 `input`、`character` 和 `faces`。每个脸框四周再留短边的 4.5%。可选 `avoid` 的保护余量为 2%。可选 `subjects` 会降低对应区域的选中概率。
- `color` 默认 `auto`。仅在用户指定时填十六进制色值或下列色名。可选 `prefer` 是自动抽样时的色名偏好。
- 荧光色板包括 red、orange、amber、yellow、chartreuse、lime、green、mint、turquoise、cyan、azure、blue、indigo、violet、purple、magenta、pink、rose。
- `strength` 为 0～1.35，默认 1，设为 0 可保留照片原色。`size` 为 0.06～0.50 的短边比例，通常省略，按构图自动取值。文字外框与画幅边缘至少留短边的 6.5%。
- 以整批调用保留位置及颜色历史。手机端若分批提供照片，复查前一张结果，必要时指定新的可读荧光色并将重复落点加入 `avoid`。

## 离线运行

在 Skill 根目录运行，清单和结果应放在本次任务的工作目录。

```bash
python scripts/render.py jobs.json --output-dir rendered
```

需要 Python 3.9+、Pillow 9.1+（含 ImageCms）及中文黑体。优先使用已有的常规字重字体，可用 `--font` 传入文件、`--font-index` 选择字体集合成员。只有复现测试才传 `--seed` 整数。无需网络或外部服务。

输出按序号命名，如 `01-静.png`。日志的 `xy` 是文字外框左上角像素，`wh` 是宽高。已有同名文件不会被覆盖。某项失败会继续处理后续图片并返回非零状态。修正后向新目录重跑受影响的原图。若输入格式无法读取，请先用宿主转成保留方向和尺寸的静态 PNG。
