-- 把 ```mermaid 代码块转换为 <script type="text/plain" class="mermaid-src">
-- 由浏览器端 mermaid.js 渲染为 SVG（避免在 Markdown 阶段转义破坏图定义）

function CodeBlock(el)
  if el.classes:includes("mermaid") then
    local code = el.text:gsub("</script", "<\\/script")
    return pandoc.RawBlock(
      "html",
      '<script type="text/plain" class="mermaid-src">\n' .. code .. "\n</script>"
    )
  end
end
