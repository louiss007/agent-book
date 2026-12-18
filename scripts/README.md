# Markdown → PDF 构建脚本

将本书的 Markdown 章节（按根目录 `SUMMARY.md` 顺序）转换为单个带目录页码、页眉页码、书签的 PDF。

## 依赖

- **pandoc**（≥ 3.x）：`brew install pandoc`
- **Python + playwright**（含 Chromium 或本机 Chrome）：
  `pip install playwright && playwright install chromium`
- **Node 依赖**（mermaid、pagedjs）：在本目录执行 `npm install`

## 使用

```bash
# 在书稿根目录执行
python3 scripts/build_pdf.py

# 自定义输出路径 / 保留调试用 HTML
python3 scripts/build_pdf.py --output dist/book.pdf --keep-html
```

默认输出：根目录 `AI-Agent-从原理到实践.pdf`。

## 文件说明

| 文件 | 作用 |
|---|---|
| `build_pdf.py` | 主构建脚本：解析 SUMMARY.md、预处理 GitBook 语法、调用 pandoc、用 Chromium 渲染 Mermaid 并分页打印 |
| `style.css` | 全书排版样式（封面、目录、提示框、代码、表格、Mermaid 图、页眉页脚） |
| `mermaid.lua` | pandoc Lua filter，把 ` ```mermaid ` 代码块保留给浏览器端 mermaid.js 渲染 |
| `package.json` / `package-lock.json` | Node 依赖锁定（mermaid、pagedjs） |

## 处理的内容特性

- `{% hint style="..." %}` → 彩色提示框；`{% tabs %}` → 纸质书顺序展开的卡片
- `<details><summary>` → 自动展开为“深入了解”信息框
- ` ```mermaid ` 代码块（91 张图）→ 渲染为 SVG 矢量图
- 章节间 `.md` 链接 → 文内锚点跳转
- 目录条目右侧自动生成对应页码与点线
- 封面、部分扉页、章首页分行、页眉书名/章名、页脚页码、PDF 书签大纲
