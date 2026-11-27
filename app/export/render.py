import html as html_lib
import logging
import os
import re
import uuid
from datetime import datetime

import markdown as md

log = logging.getLogger("app.export.render")

BRAND = "Dubai Business Setup Research Copilot"
DISCLAIMER = (
    "This report is generated automatically from public official sources and is for research "
    "purposes only. It is not legal, tax or financial advice. Fees and rules change: verify every "
    "figure with the issuing authority before acting."
)

REPORT_CSS = """
@page { size: A4; }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif; color: #1f2933;
       font-size: 10.5pt; line-height: 1.55; margin: 0; }
.title-page { height: 245mm; display: flex; flex-direction: column; justify-content: space-between;
              page-break-after: always; }
.title-page .band { background: #0b3d5c; color: #fff; padding: 28mm 14mm 18mm; border-radius: 4px; }
.title-page .brand { text-transform: uppercase; letter-spacing: .14em; font-size: 9pt; opacity: .85; }
.title-page h1 { font-size: 26pt; line-height: 1.2; margin: 10mm 0 6mm; color: #fff; border: 0; }
.title-page .meta { font-size: 10pt; opacity: .9; }
.title-page .meta span { display: inline-block; margin-right: 8mm; }
.title-page .disclaimer { font-size: 8.5pt; color: #52606d; border-left: 3px solid #c99a2e;
                          padding: 3mm 4mm; background: #faf6ec; }
h1, h2, h3, h4 { color: #0b3d5c; line-height: 1.25; page-break-after: avoid; }
h1 { font-size: 18pt; border-bottom: 2px solid #c99a2e; padding-bottom: 2mm; }
h2 { font-size: 14pt; margin-top: 9mm; border-bottom: 1px solid #d9e2ec; padding-bottom: 1.5mm; }
h3 { font-size: 12pt; margin-top: 6mm; }
p, li { orphans: 3; widows: 3; }
ul, ol { padding-left: 6mm; }
li { margin: 1.2mm 0; }
a { color: #0b6e99; text-decoration: none; }
sup.cite { font-size: 7.5pt; line-height: 0; }
sup.cite a { color: #0b6e99; font-weight: 600; }
table { border-collapse: collapse; width: 100%; margin: 4mm 0; font-size: 9.5pt; page-break-inside: avoid; }
th, td { border: 1px solid #d9e2ec; padding: 2mm 2.5mm; text-align: left; vertical-align: top; }
th { background: #eef3f7; color: #0b3d5c; }
tr:nth-child(even) td { background: #f8fafc; }
blockquote { margin: 4mm 0; padding: 2mm 4mm; border-left: 3px solid #c99a2e; background: #faf6ec; }
code { font-family: Consolas, monospace; font-size: 9pt; background: #f0f4f8; padding: 0 1mm; }
.sources { page-break-before: always; }
.sources ol { font-size: 9pt; padding-left: 8mm; }
.sources li { margin: 2mm 0; word-break: break-word; }
.sources .domain { color: #52606d; }
.sources .status { color: #9aa5b1; font-size: 8pt; }
"""

PAGE_TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
<title>{title}</title><style>{css}</style></head>
<body>
<section class="title-page">
  <div class="band">
    <div class="brand">{brand}</div>
    <h1>{title}</h1>
    <div class="meta"><span>Generated {date}</span><span>{n_sources} sources</span>{extra_meta}</div>
  </div>
  <div class="disclaimer">{disclaimer}</div>
</section>
<main>{body}</main>
<section class="sources"><h2>Sources</h2>{sources_html}</section>
</body></html>"""

FOOTER_TEMPLATE = (
    '<div style="width:100%;font-size:7.5pt;color:#9aa5b1;padding:0 18mm;'
    'display:flex;justify-content:space-between;font-family:Arial,sans-serif;">'
    "<span>{brand} &middot; {date}</span>"
    '<span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span></div>'
)

_SOURCES_HEADING = re.compile(
    r"^#{1,6}\s*(sources|references|bibliography|sources appendix)\b", re.IGNORECASE
)
_CITE = re.compile(r"\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]")


async def render(markdown_text: str, sources: list, out_dir: str) -> str:
    os.makedirs(out_dir, exist_ok=True)
    pdf_path = os.path.join(out_dir, "report.pdf")
    html_doc = render_html(markdown_text, sources)
    try:
        await _chromium_pdf(html_doc, pdf_path, out_dir)
    except Exception as exc:
        log.warning("chromium export failed (%s); using ReportLab fallback", exc)
        _reportlab_pdf(markdown_text, sources, pdf_path)
    return pdf_path


def render_html(markdown_text: str, sources: list, extra_meta: str = "") -> str:
    title, body_md = _split_title(_strip_sources_section(markdown_text or ""))
    body_md = body_md.replace("<", "&lt;")
    n_sources = len(sources)
    body_md = _CITE.sub(lambda m: _cite_html(m, n_sources), body_md)
    body_html = md.markdown(body_md, extensions=["tables", "fenced_code", "sane_lists"])
    return PAGE_TEMPLATE.format(
        title=html_lib.escape(title),
        css=REPORT_CSS,
        brand=BRAND,
        date=_today(),
        n_sources=n_sources,
        extra_meta=extra_meta,
        disclaimer=DISCLAIMER,
        body=body_html,
        sources_html=_sources_html(sources),
    )


def _today() -> str:
    return datetime.now().strftime("%d %B %Y")


def _strip_sources_section(text: str) -> str:
    out, skipping = [], False
    for line in text.splitlines():
        s = line.strip()
        if _SOURCES_HEADING.match(s):
            skipping = True
            continue
        if skipping and re.match(r"^#{1,6}\s", s):
            skipping = False
        if not skipping:
            out.append(line)
    return "\n".join(out).rstrip() + "\n"


def _split_title(text: str) -> tuple[str, str]:
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip():
            if line.startswith("# "):
                return line[2:].strip() or "Research Report", "\n".join(lines[i + 1 :])
            break
    return "Research Report", text


def _cite_html(match: re.Match, n_sources: int) -> str:
    links = []
    for part in re.split(r"\s*,\s*", match.group(1)):
        n = int(part)
        if 1 <= n <= n_sources:
            links.append(f'<a href="#src-{n}">{n}</a>')
        else:
            links.append(str(n))
    return '<sup class="cite">[' + ", ".join(links) + "]</sup>"


def _sources_html(sources: list) -> str:
    if not sources:
        return "<p>No sources were recorded for this run.</p>"
    items = []
    for n, s in enumerate(sources, start=1):
        url = html_lib.escape(getattr(s, "url", "") or "")
        title = html_lib.escape(getattr(s, "title", "") or url)
        domain = html_lib.escape(getattr(s, "domain", "") or "")
        status = getattr(s, "fetch_status", "") or ""
        status_html = (
            f' <span class="status">({html_lib.escape(status)})</span>'
            if status and status != "ok"
            else ""
        )
        items.append(
            f'<li id="src-{n}"><strong>{title}</strong> <span class="domain">- {domain}</span>'
            f'{status_html}<br><a href="{url}">{url}</a></li>'
        )
    return "<ol>" + "".join(items) + "</ol>"


async def _chromium_pdf(html_doc: str, pdf_path: str, out_dir: str):
    from playwright.async_api import async_playwright

    tmp_html = os.path.abspath(
        os.path.join(out_dir, f"_render_{uuid.uuid4().hex[:8]}.html")
    )
    with open(tmp_html, "w", encoding="utf-8") as fh:
        fh.write(html_doc)
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            try:
                context = await browser.new_context(java_script_enabled=False)
                page = await context.new_page()

                async def only_local(route):
                    if route.request.url.startswith("file://"):
                        await route.continue_()
                    else:
                        await route.abort()

                await page.route("**/*", only_local)
                await page.goto("file://" + tmp_html, wait_until="load", timeout=30000)
                await page.emulate_media(media="print")
                await page.pdf(
                    path=pdf_path,
                    format="A4",
                    print_background=True,
                    display_header_footer=True,
                    header_template="<div></div>",
                    footer_template=FOOTER_TEMPLATE.format(brand=BRAND, date=_today()),
                    margin={
                        "top": "18mm",
                        "bottom": "18mm",
                        "left": "17mm",
                        "right": "17mm",
                    },
                )
            finally:
                await browser.close()
    finally:
        try:
            os.remove(tmp_html)
        except OSError:
            pass


def _reportlab_pdf(markdown_text: str, sources: list, pdf_path: str):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    body = ParagraphStyle(
        "Body", fontName="Helvetica", fontSize=10, leading=15, spaceAfter=6
    )
    h1 = ParagraphStyle(
        "H1",
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=20,
        spaceBefore=10,
        spaceAfter=8,
    )
    h2 = ParagraphStyle(
        "H2",
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=17,
        spaceBefore=8,
        spaceAfter=6,
    )

    def inline(line: str) -> str:
        text = html_lib.escape(line)
        text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
        text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", text)
        return text.replace("`", "")

    doc = SimpleDocTemplate(
        pdf_path,
        pagesize=A4,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
    )
    story = []
    for line in _strip_sources_section(markdown_text or "").splitlines():
        line = line.rstrip()
        if not line.strip():
            story.append(Spacer(1, 6))
        elif line.startswith("# "):
            story.append(Paragraph(inline(line[2:]), h1))
        elif line.startswith("## ") or line.startswith("### "):
            story.append(Paragraph(inline(line.lstrip("#").strip()), h2))
        elif line.startswith("- "):
            story.append(Paragraph("&bull; " + inline(line[2:]), body))
        else:
            story.append(Paragraph(inline(line), body))
    story.append(Paragraph("Sources", h2))
    for n, s in enumerate(sources, start=1):
        story.append(Paragraph(inline(f"{n}. {s.title} - {s.url}"), body))
    doc.build(story)
