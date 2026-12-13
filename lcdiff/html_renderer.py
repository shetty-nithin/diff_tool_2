"""Side-by-side HTML diff of two files (all log text is HTML-escaped)."""

from html import escape

_TEMPLATE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Diff: {fa} vs {fb}</title>
<style>
  body {{ font-family: 'Segoe UI', sans-serif; margin: 30px; background: #f0f2f5; color: #333; }}
  .header-card {{ background: #eef2f6; padding: 10px 20px; border-radius: 10px;
                 box-shadow: 0 4px 6px rgba(0,0,0,0.1); margin-bottom: 30px;
                 position: sticky; top: 0; z-index: 100; }}
  .diff-table {{ display: grid; grid-template-columns: 1fr 1fr; gap: 1px; background: #ccc; border: 1px solid #bbb; }}
  .cell {{ padding: 6px 12px; white-space: pre-wrap; font-family: 'Consolas', monospace;
          font-size: 13px; background: white; min-height: 1.5em; }}
  .added   {{ background-color: #e6ffec; border-left: 4px solid #2da44e; }}
  .deleted {{ background-color: #ffebe9; border-left: 4px solid #cf222e; }}
  .empty   {{ background-color: #fafafa; }}
  .moved   {{ background-color: #fff9c4; }}
  .moved_line {{ background-color: #fff9c4; border-left: 4px solid #e6b800; }}
  .title-bar {{ font-weight: bold; background: #f6f8fa; padding: 12px; border-bottom: 2px solid #ddd; }}
</style></head>
<body>
  <div class="header-card">
    <h1>Diff Analysis: Patience Algorithm</h1>
    <p><b>Original:</b> {fa} | <b>New:</b> {fb}</p>
    <p>Deleted: <span style="color:#cf222e">{n_del}</span> | Inserted: <span style="color:#2da44e">{n_ins}</span> |
       Moved: <span style="color:#b38f00">{n_mov}</span> | Distance (NED): {dist:.4f}</p>
  </div>
  <div class="diff-table">
    <div class="title-bar">{fa}</div><div class="title-bar">{fb}</div>
    {rows}
  </div>
</body></html>"""

_CLASS = {"UNCHANGED": ("cell", "cell"), "DELETED": ("cell deleted", "cell empty"),
          "INSERTED": ("cell empty", "cell added"), "MOVED": ("cell moved", "cell moved"),
          "MOVED_LINE": ("cell moved_line", "cell moved_line")}


def render_diff_to_html(rows, file_a, file_b, output_path, stats):
    parts = []
    for tag, left, right in rows:
        ca, cb = _CLASS[tag]
        if tag in ("MOVED", "MOVED_LINE"):
            ca = ca if left else "cell empty"
            cb = cb if right else "cell empty"
        parts.append(f'<div class="{ca}">{escape(left)}</div><div class="{cb}">{escape(right)}</div>')
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(_TEMPLATE.format(fa=escape(file_a), fb=escape(file_b), n_del=stats["deleted"],
                                 n_ins=stats["inserted"], n_mov=stats["moved"],
                                 dist=stats["distance"], rows="\n    ".join(parts)))
