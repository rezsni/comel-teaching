"""Run every lecture notebook, check it and print it (GitHub Actions, notebooks.yml).

Each notebook in a course folder is run from top to bottom on a copy (the notebook in the repository is left as it
is), so its checks against the exact solution (assert) run too. A notebook that finishes is printed to a PDF from
the run copy, outputs included, and listed in out/index.json; one that fails is listed with its error and no PDF.
The course rooms on the lab site read index.json to offer the notebooks that passed, with their PDFs.
"""
import json, os, re, sys, tempfile, traceback
from pathlib import Path

import nbformat
from nbclient import NotebookClient
from nbconvert import HTMLExporter
from playwright.sync_api import sync_playwright

REPO = os.environ.get('GITHUB_REPOSITORY', 'rezsni/comel-teaching')
COURSES = ['solid-mechanics', 'applied-solid-mechanics', 'viscoelasticity', 'plasticity']
RAW = f'https://raw.githubusercontent.com/{REPO}/pdf'
OUT = Path('out')
# KaTeX sets the math offline (npm install katex in the workflow); MathJax would have to come from a CDN at print time
KATEX = Path(os.environ.get('KATEX_DIR', 'node_modules/katex/dist')).resolve()
CSS = """
<style>
  body, .jp-RenderedHTMLCommon, .jp-RenderedMarkdown { font-family: 'Noto Sans CJK KR', 'IBM Plex Sans KR', sans-serif !important; }
  pre, code, .jp-InputArea-editor, .jp-OutputArea-output pre { font-family: 'DejaVu Sans Mono', 'Noto Sans Mono CJK KR', monospace !important; font-size: 9pt !important; line-height: 1.45 !important; }
  pre, code { white-space: pre-wrap !important; word-break: break-word; }
  .jp-InputPrompt, .jp-OutputPrompt { display: none !important; }
  .jp-InputArea-editor { padding: 6px 10px !important; } .highlight pre, .jp-InputArea-editor pre { margin: 0 !important; padding: 0 !important; }
  .jp-Cell { break-inside: avoid-page; }
  img { max-width: 100% !important; }
  @page { size: A4; margin: 16mm 14mm 18mm; }
</style>
"""


def html_of(nb):
    html, _ = HTMLExporter(template_name='lab', embed_images=True).from_notebook_node(nb)
    html = re.sub(r'<script[^>]*mathjax[^>]*>.*?</script>', '', html, flags=re.S | re.I)
    html = re.sub(r'<script type="text/x-mathjax-config">.*?</script>', '', html, flags=re.S)
    k = KATEX.as_uri()
    # the JS strings must read '\\[' and '\\(' (a backslash, then the bracket): a lone '\[' in JS is just '[', which
    # made every bracketed phrase of the notes into math (found with the W12 notebook, 9 Dec 2026)
    return html.replace('</head>', f'''<link rel="stylesheet" href="{k}/katex.min.css">
<script src="{k}/katex.min.js"></script><script src="{k}/contrib/auto-render.min.js"></script>
<script>document.addEventListener('DOMContentLoaded', () => renderMathInElement(document.body, {{delimiters: [
  {{left: '$$', right: '$$', display: true}}, {{left: '$', right: '$', display: false}},
  {{left: '\\\\[', right: '\\\\]', display: true}}, {{left: '\\\\(', right: '\\\\)', display: false}}], throwOnError: false}}));</script>
{CSS}</head>''', 1)


def print_pdf(browser, nb, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        page = Path(td) / 'nb.html'
        page.write_text(html_of(nb), encoding='utf-8')
        pg = browser.new_page()
        pg.goto(page.as_uri(), wait_until='networkidle')
        pg.evaluate('document.fonts.ready')
        pg.wait_for_timeout(800)  # let the math settle
        pg.pdf(path=str(target), format='A4', print_background=True, prefer_css_page_size=True,
               display_header_footer=True, header_template='<span></span>',
               footer_template='<div style="width:100%;font:8pt sans-serif;color:#777;text-align:center"><span class="pageNumber"></span> / <span class="totalPages"></span></div>')
        pg.close()


def title_of(nb):
    for c in nb.cells:
        if c.cell_type == 'markdown':
            for line in c.source.splitlines():
                if line.startswith('#'):
                    return line.lstrip('#').strip()
    return None


def main():
    (OUT / 'pdf').mkdir(parents=True, exist_ok=True)
    items, failed = [], []
    pw = sync_playwright().start()
    browser = pw.chromium.launch()
    for course in COURSES:
        for path in sorted(Path(course).glob('*.ipynb')):
            nb = nbformat.read(path, as_version=4)
            item = {'nb': path.as_posix(), 'title': title_of(nb) or path.stem}
            try:
                NotebookClient(nb, timeout=1200, kernel_name='python3', resources={'metadata': {'path': str(path.parent)}}).execute()
                print_pdf(browser, nb, OUT / 'pdf' / course / f'{path.stem}.pdf')
                item.update(ok=True, pdf=f'{RAW}/pdf/{course}/{path.stem}.pdf')
                print('ok    ', path)
            except Exception as e:  # the run or a check failed: listed, no PDF
                # a failed cell carries the exception's name and message (AssertionError: ...)
                msg = f"{e.ename}: {e.evalue}" if getattr(e, 'ename', None) else (str(e).splitlines() or [type(e).__name__])[0]
                item.update(ok=False, error=msg[:300])
                failed.append(path.as_posix())
                print('FAILED', path)
                traceback.print_exc()
            items.append(item)
    browser.close()
    pw.stop()
    (OUT / 'index.json').write_text(json.dumps({'notebooks': items}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (OUT / 'failed.txt').write_text('\n'.join(failed), encoding='utf-8')
    print(f'{len(items)} notebooks, {len(failed)} failed')


if __name__ == '__main__':
    main()
