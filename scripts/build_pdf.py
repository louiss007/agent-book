#!/usr/bin/env python3
"""
将本书的 Markdown 章节（按 SUMMARY.md 顺序）转换为单文件 PDF。

流水线：
  1. 读取 SUMMARY.md，得到部分/章节顺序
  2. 预处理 Markdown（GitBook hint/tabs → fenced div，内部 .md 链接 → 文内锚点）
  3. pandoc 转 HTML（mermaid 代码块交由 mermaid.lua 输出为原始脚本块）
  4. 组装 HTML（封面 + 目录 + 正文），在 Chromium 中渲染 mermaid 图
  5. Paged.js 分页（页眉、页码、目录页码），Chromium 打印为 PDF

依赖：
  - pandoc
  - Python: playwright（含 Chromium 或本机 Chrome）
  - Node: scripts/ 下已执行 npm install（mermaid, pagedjs）

用法：
  python3 scripts/build_pdf.py
  python3 scripts/build_pdf.py --output dist/book.pdf --keep-html
"""
from __future__ import annotations

import argparse
import html
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent


# ---------------------------------------------------------------------------
# 1. 解析 SUMMARY.md
# ---------------------------------------------------------------------------
def parse_summary(summary_path: Path):
    """返回 [(part_title_or_None, [(chapter_title, rel_path), ...]), ...]"""
    groups: list[tuple[str | None, list[tuple[str, str]]]] = []
    current: tuple[str | None, list[tuple[str, str]]] = (None, [])
    groups.append(current)
    for line in summary_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            current = (m.group(1).strip(), [])
            groups.append(current)
            continue
        m = re.match(r"^\s*[-*]\s+\[(?P<title>.+?)\]\((?P<path>[^)]+)\)\s*$", line)
        if m:
            current[1].append((m.group("title").strip(), m.group("path").strip()))
    return [(p, items) for p, items in groups if p or items]


def chapter_anchor(rel_path: str) -> str:
    stem = rel_path[:-3] if rel_path.endswith(".md") else rel_path
    slug = re.sub(r"[^a-zA-Z0-9一-鿿]+", "-", stem).strip("-").lower()
    return f"ch-{slug}"


# ---------------------------------------------------------------------------
# 2. Markdown 预处理
# ---------------------------------------------------------------------------
HINT_RE = re.compile(r'\{%\s*hint\s+style="([^"]+)"\s*%\}')
TAB_RE = re.compile(r'\{%\s*tab\s+title="([^"]+)"\s*%\}')
MD_LINK_RE = re.compile(r'\]\(([^)\s]+?\.md)(#[^)]*)?\)')


def _convert_gitbook_blocks(md: str) -> str:
    """把 GitBook 的 hint / tabs 标记转换为 pandoc fenced div。

    用栈处理嵌套与省略的结束标签（GitBook 中多个 tab 之间常省略 endtab）。
    """
    out: list[str] = []
    stack: list[str] = []

    def close_one():
        if stack:
            stack.pop()
            out.append("")

    for line in md.splitlines():
        s = line.strip()
        m = HINT_RE.fullmatch(s)
        if m:
            stack.append("hint")
            out.extend(["", f"::: {{.hint .hint-{m.group(1).strip()}}}", ""])
            continue
        if s == "{% endhint %}":
            if stack and stack[-1] == "hint":
                close_one()
            out.append(":::")
            out.append("")
            continue
        if s == "{% tabs %}":
            stack.append("tabs")
            out.extend(["", "::: {.tabs}", ""])
            continue
        if s == "{% endtabs %}":
            while stack and stack[-1] == "tab":
                stack.pop()
                out.extend(["", ":::", ""])
            if stack and stack[-1] == "tabs":
                stack.pop()
                out.extend(["", ":::", ""])
            continue
        m = TAB_RE.fullmatch(s)
        if m:
            # 上一个 tab 若未显式关闭，先关闭
            if stack and stack[-1] == "tab":
                stack.pop()
                out.extend(["", ":::", ""])
            stack.append("tab")
            out.extend([
                "",
                "::: {.tab}",
                "",
                f'<p class="tab-title">{html.escape(m.group(1))}</p>',
                "",
            ])
            continue
        if s == "{% endtab %}":
            if stack and stack[-1] == "tab":
                stack.pop()
                out.extend(["", ":::", ""])
            continue
        out.append(line)

    # 未闭合的块兜底关闭
    while stack:
        stack.pop()
        out.extend(["", ":::", ""])
    return "\n".join(out)


def preprocess_markdown(md: str, rel_path: str, anchors: dict[str, str]) -> str:
    md = _convert_gitbook_blocks(md)

    # 内部 .md 链接 → 当前合并文档中的锚点
    base_dir = (ROOT / rel_path).parent

    def fix_link(m: re.Match) -> str:
        target = m.group(1)
        for cand in (target, str((base_dir / target).resolve().relative_to(ROOT))):
            norm = cand.lstrip("./")
            if norm in anchors:
                return f"](#{anchors[norm]})"
        print(f"  [warn] 未找到链接目标 {target}（来自 {rel_path}）", file=sys.stderr)
        return m.group(0)

    md = MD_LINK_RE.sub(fix_link, md)
    return md


# ---------------------------------------------------------------------------
# 3. 组装 HTML
# ---------------------------------------------------------------------------
def build_html(body_html: str, toc_html: str, title: str, subtitle: str, desc: str) -> str:
    e = html.escape
    css = (SCRIPT_DIR / "style.css").read_text(encoding="utf-8")
    mermaid_js = (SCRIPT_DIR / "node_modules/mermaid/dist/mermaid.min.js").as_uri()
    paged_js = (SCRIPT_DIR / "node_modules/pagedjs/dist/paged.polyfill.js").as_uri()

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{e(title)}</title>
<style>
{css}
</style>
</head>
<body>
<section class="cover">
  <div class="cover-kicker">AI Agent · 原理 · 工程 · 实践</div>
  <h1>{e(title)}</h1>
  <div class="cover-subtitle">{e(subtitle)}</div>
  <div class="cover-rule"></div>
  <div class="cover-desc">{e(desc)}</div>
  <div class="cover-footer">Agent = 模型 + 工具 + 上下文 + 循环</div>
</section>

<section class="toc-page">
  <h1>目录</h1>
  <ul class="toc-list">
{toc_html}
  </ul>
</section>

<main id="book-content">
{body_html}
</main>

<script>window.PagedConfig = {{ auto: false }};</script>
<script src="{mermaid_js}"></script>
<script src="{paged_js}"></script>
<script>
(async function () {{
  const sleep = () => new Promise(r => setTimeout(r, 0));
  try {{
    if (!window.mermaid) throw new Error("mermaid 未加载");
    mermaid.initialize({{
      startOnLoad: false,
      securityLevel: "loose",
      theme: "base",
      fontFamily: '"Hiragino Sans GB", "Heiti SC", "Noto Sans CJK SC", sans-serif',
      themeVariables: {{
        fontFamily: '"Hiragino Sans GB", "Heiti SC", "Noto Sans CJK SC", sans-serif',
        fontSize: "15px",
        primaryColor: "#eef4fb",
        primaryBorderColor: "#4a7ab0",
        primaryTextColor: "#1a2b3c",
        lineColor: "#5b7288",
        secondaryColor: "#f3f7fb",
        tertiaryColor: "#fafbfd",
        clusterBkg: "#f6f9fc",
        clusterBorder: "#c5d3e2",
        edgeLabelBackground: "#ffffff"
      }},
      flowchart: {{ htmlLabels: true, useMaxWidth: true, curve: "basis" }},
      sequence: {{ useMaxWidth: true }},
      gantt: {{ useMaxWidth: true }},
      class: {{ useMaxWidth: true }},
      state: {{ useMaxWidth: true }},
      er: {{ useMaxWidth: true }}
    }});

    // 展开 <details>，纸质书中直接呈现“深入了解”内容
    document.querySelectorAll("details").forEach(d => {{ d.open = true; }});

    // Pandoc 把每个代码行输出为内联 <span id="cbN-M">，Paged.js 跨页拆分时会丢掉换行。
    // 预先拆成逐行块元素，保证代码换行、缩进与跨页拆分都正确。
    document.querySelectorAll("pre > code").forEach(code => {{
      const lineSpans = Array.from(code.children).filter(
        el => el.tagName === "SPAN" && /^cb\\d+-\\d+$/.test(el.id)
      );
      const frag = document.createDocumentFragment();
      if (lineSpans.length) {{
        for (const sp of lineSpans) {{
          const line = document.createElement("div");
          line.className = "cl";
          sp.querySelectorAll(":scope > a").forEach(a => a.remove());
          while (sp.firstChild) line.appendChild(sp.firstChild);
          frag.appendChild(line);
        }}
      }} else {{
        const text = code.textContent.replace(/\\n$/, "");
        for (const l of text.split("\\n")) {{
          const line = document.createElement("div");
          line.className = "cl";
          line.textContent = l.length ? l : "\\u00a0";
          frag.appendChild(line);
        }}
      }}
      code.replaceChildren(frag);
      code.classList.add("code-lines");
    }});

    // 渲染所有 Mermaid 图
    const scripts = Array.from(document.querySelectorAll("script.mermaid-src"));
    let idx = 0;
    for (const s of scripts) {{
      const src = s.textContent.trim();
      const fig = document.createElement("div");
      fig.className = "mermaid-figure";
      const id = "mmd-" + (++idx);
      try {{
        const {{ svg }} = await mermaid.render(id, src);
        // 转成 data-URI <img>：既是原子元素（利于分页），也避免 Paged.js 进入 SVG 内部布局
        const vb = svg.match(/viewBox="([^"]+)"/);
        let w = 640, h = 400;
        if (vb) {{
          const p = vb[1].trim().split(/[\\s,]+/).map(Number);
          if (p.length === 4 && p[2] > 0 && p[3] > 0) {{ w = Math.ceil(p[2]); h = Math.ceil(p[3]); }}
        }}
        const img = document.createElement("img");
        img.alt = "Mermaid 图 " + idx;
        img.width = w;
        img.height = h;
        img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
        fig.appendChild(img);
      }} catch (err) {{
        console.warn("[mermaid] 图 " + idx + " 渲染失败:", err && err.message || err);
        fig.classList.add("mermaid-error");
        const pre = document.createElement("pre");
        pre.textContent = src;
        fig.appendChild(pre);
      }}
      s.parentNode.replaceChild(fig, s);
      if (idx % 10 === 0) {{
        console.log("[mermaid] 已渲染 " + idx + "/" + scripts.length);
      }}
    }}
    console.log("[mermaid] 渲染完成，共 " + scripts.length + " 张");

    // Paged.js 分页
    if (!window.Paged) throw new Error("Paged.js 未加载");
    const previewer = new Paged.Previewer();
    await previewer.preview();
    console.log("[pagedjs] 分页完成");
    window.__bookReady = true;
  }} catch (err) {{
    console.error("[build] 失败:", err && err.stack || err);
    window.__bookError = String(err && err.stack || err);
  }}
}})();
</script>
</body>
</html>
"""


def build_toc(groups) -> str:
    parts: list[str] = []
    for part_title, items in groups:
        if part_title:
            part_slug = re.sub(r"[^a-zA-Z0-9一-鿿]+", "-", part_title).strip("-")
            parts.append(
                f'    <li class="toc-part"><a href="#part-{part_slug}">{html.escape(part_title)}</a></li>'
            )
        for ch_title, rel_path in items:
            anchor = chapter_anchor(rel_path)
            cls = "toc-entry toc-front" if part_title is None else "toc-entry"
            parts.append(
                f'    <li class="{cls}"><a href="#{anchor}">'
                f'<span class="toc-title">{html.escape(ch_title)}</span>'
                f'<span class="toc-dots"></span></a></li>'
            )
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 4. 构建
# ---------------------------------------------------------------------------
def build(args) -> Path:
    root = Path(args.root).resolve()
    summary = parse_summary(root / "SUMMARY.md")

    # 锚点表
    anchors: dict[str, str] = {}
    for _, items in summary:
        for _, rel_path in items:
            anchors[rel_path] = chapter_anchor(rel_path)

    # 封面文案：取 README 的 H1
    readme_text = (root / "README.md").read_text(encoding="utf-8")
    h1 = re.search(r"^#\s+(.+)$", readme_text, re.M)
    book_title_full = h1.group(1).strip() if h1 else "AI Agent 从原理到实践"
    if "：" in book_title_full:
        title, subtitle = book_title_full.split("：", 1)
    elif ":" in book_title_full:
        title, subtitle = book_title_full.split(":", 1)
    else:
        title, subtitle = book_title_full, ""
    cover_desc = (
        "Agent = 模型 + 工具 + 上下文 + 循环。"
        "本书从原理、核心能力、构建与评测、生产与产品到前沿，"
        "系统讲解如何构建能自主完成任务的智能体。"
    )

    # 组装合并 Markdown
    md_chunks: list[str] = []
    for part_idx, (part_title, items) in enumerate(summary, start=1):
        if part_title:
            part_slug = re.sub(r"[^a-zA-Z0-9一-鿿]+", "-", part_title).strip("-")
            if part_title.startswith("第"):
                part_label = f"PART {part_idx - 1:02d}"
            elif "附录" in part_title:
                part_label = "APPENDIX"
            else:
                part_label = "PROJECT"
            md_chunks.append(
                f'::: {{#part-{part_slug} .part-page}}\n\n'
                f'<p class="part-label">{part_label}</p>\n\n'
                f'<h1 class="part-heading">{html.escape(part_title)}</h1>\n\n'
                f'<div class="part-rule"></div>\n\n'
                f":::\n"
            )
        for ch_title, rel_path in items:
            src = (root / rel_path).read_text(encoding="utf-8")
            body = preprocess_markdown(src, rel_path, anchors)
            anchor = anchors[rel_path]
            front = " .front-matter" if part_title is None else ""
            md_chunks.append(
                f"::: {{#{anchor} .chapter{front}}}\n\n{body}\n\n:::\n"
            )

    with tempfile.TemporaryDirectory(prefix="book-build-") as tmp:
        tmpdir = Path(tmp)
        combined = tmpdir / "book.md"
        combined.write_text("\n\n".join(md_chunks), encoding="utf-8")
        body_html_path = tmpdir / "body.html"

        if not shutil.which("pandoc"):
            sys.exit("错误：未找到 pandoc，请先安装（brew install pandoc）")

        cmd = [
            "pandoc",
            str(combined),
            "-f", "markdown+fenced_divs+raw_html+pipe_tables+backtick_code_blocks"
                  "+tex_math_dollars+task_lists+fancy_lists",
            "-t", "html5",
            "--math-method=mathml",
            "--wrap=none",
            "--lua-filter", str(SCRIPT_DIR / "mermaid.lua"),
            "-o", str(body_html_path),
        ]
        print("[1/3] pandoc 转换 Markdown → HTML ...")
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            sys.stderr.write(res.stderr)
            sys.exit("pandoc 转换失败")
        if res.stderr.strip():
            print(res.stderr.strip()[:2000])

        body_html = body_html_path.read_text(encoding="utf-8")
        toc_html = build_toc(summary)
        full_html = build_html(body_html, toc_html, title, subtitle, cover_desc)

        html_path = tmpdir / "book.html"
        html_path.write_text(full_html, encoding="utf-8")
        if args.keep_html:
            out_html = Path(args.html_out or (root / "dist" / "book.html"))
            out_html.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(html_path, out_html)
            print(f"    HTML 已保留：{out_html}")

        print("[2/3] Chromium 渲染 Mermaid 图 + Paged.js 分页（耗时较长，请稍候）...")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            sys.exit("错误：缺少 playwright，请执行 pip install playwright && playwright install chromium")

        out_pdf = Path(args.output)
        if not out_pdf.is_absolute():
            out_pdf = root / out_pdf
        out_pdf.parent.mkdir(parents=True, exist_ok=True)

        with sync_playwright() as p:
            launch_kwargs = {"args": ["--allow-file-access-from-files", "--font-render-hinting=none"]}
            try:
                browser = p.chromium.launch(**launch_kwargs)
            except Exception:
                browser = p.chromium.launch(channel="chrome", **launch_kwargs)
            page = browser.new_page(viewport={"width": 1200, "height": 1600})
            page.set_default_timeout(600_000)
            page.on("console", lambda msg: print("   ", msg.text) if msg.type in ("error", "warning") or msg.text.startswith("[") else None)
            page.on("pageerror", lambda err: print("    [pageerror]", err))

            page.goto(html_path.as_uri(), wait_until="load", timeout=600_000)
            page.wait_for_function("window.__bookReady === true || !!window.__bookError", timeout=600_000)
            err = page.evaluate("window.__bookError || null")
            if err:
                browser.close()
                sys.exit(f"页面渲染失败：\n{err}")

            n_pages = page.evaluate("document.querySelectorAll('.pagedjs_page').length")
            print(f"    分页完成，共 {n_pages} 页")

            print("[3/3] 生成 PDF ...")
            page.pdf(
                path=str(out_pdf),
                format="A4",
                margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
                prefer_css_page_size=False,
                print_background=True,
                outline=True,
                tagged=True,
            )
            browser.close()

    print(f"完成：{out_pdf}  ({out_pdf.stat().st_size / 1024 / 1024:.2f} MB)")
    return out_pdf


def main():
    parser = argparse.ArgumentParser(description="将 Markdown 书籍构建为 PDF")
    parser.add_argument("--root", default=str(ROOT), help="书稿根目录（含 SUMMARY.md）")
    parser.add_argument("--output", default="AI-Agent-从原理到实践.pdf", help="输出 PDF 路径")
    parser.add_argument("--keep-html", action="store_true", help="同时保留调试用 HTML")
    parser.add_argument("--html-out", default=None, help="保留 HTML 的输出路径")
    args = parser.parse_args()
    build(args)


if __name__ == "__main__":
    main()
