"""PDF резюме: markdown подогнанного резюме → HTML → PDF через Chromium из Playwright."""
import html
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

PDF_CSS = """
body { font-family: -apple-system, "Helvetica Neue", Arial, sans-serif; font-size: 10.5pt; line-height: 1.45;
       color: #1a1a1a; margin: 0; }
h1 { font-size: 20pt; margin: 0 0 4pt; }
h2 { font-size: 12.5pt; margin: 16pt 0 6pt; padding-bottom: 3pt; border-bottom: 1px solid #ccc; }
h3 { font-size: 11pt; margin: 10pt 0 4pt; }
p { margin: 0 0 5pt; }
ul { margin: 0 0 6pt; padding-left: 16pt; }
li { margin: 0 0 3pt; }
"""


def _inline(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html.escape(text))


def markdown_to_html(markdown: str, title: str = "Резюме") -> str:
    """Разметка, которую выдаёт render_markdown (и которую правит пользователь): заголовки, жирный, списки, абзацы."""
    out, in_list = [], False
    for raw in (markdown or "").splitlines():
        line = raw.strip()
        is_item = line.startswith(("- ", "* "))
        if in_list and not is_item:
            out.append("</ul>")
            in_list = False
        if not line:
            continue
        if m := re.match(r"^(#{1,3})\s+(.*)$", line):
            level = len(m.group(1))
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
        elif is_item:
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(line[2:])}</li>")
        else:
            out.append(f"<p>{_inline(line)}</p>")
    if in_list:
        out.append("</ul>")
    return (f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
            f"<style>{PDF_CSS}</style></head><body>{''.join(out)}</body></html>")


def render_pdf(markdown: str, path: Path, title: str = "Резюме") -> Path:
    """Сохраняет PDF. Сначала установленный Chrome (как у основного браузера приложения), затем встроенный Chromium."""
    page_html = markdown_to_html(markdown, title)
    with sync_playwright() as p:
        last_error = None
        for channel in ("chrome", None):
            try:
                browser = p.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
                break
            except Exception as e:
                last_error = e
        else:
            raise RuntimeError(f"Не удалось запустить Chromium для PDF: {last_error}")
        try:
            page = browser.new_page()
            page.set_content(page_html, wait_until="load")
            page.pdf(path=str(path), format="A4", print_background=True,
                     margin={"top": "16mm", "bottom": "16mm", "left": "16mm", "right": "16mm"})
        finally:
            browser.close()
    return path
