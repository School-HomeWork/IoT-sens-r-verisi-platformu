#!/usr/bin/env python3
"""README.md raporunu PDF'e çevirir (LMS'e yüklenecek dosya).

    pip install markdown pymdown-extensions
    python3 scripts/build_report_pdf.py            # -> docs/rapor.pdf

README önce HTML'e çevrilir, sonra Google Chrome'un başsız (headless) kipiyle
PDF olarak yazdırılır. Mermaid diyagramı Chrome içinde çizildiği için internet
bağlantısı gerekir.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

import markdown
from pymdownx import superfences

ROOT = Path(__file__).resolve().parent.parent

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome",
    "chromium",
    "chromium-browser",
]

CSS = """
@page { size: A4; margin: 13mm 13mm 13mm 13mm; }
* { box-sizing: border-box; }
body { font-family: -apple-system, "Helvetica Neue", Arial, sans-serif; font-size: 8.9pt; line-height: 1.32; color: #111; }
h1 { font-size: 19pt; margin: 0 0 6pt; }
h2 { font-size: 13pt; margin: 12pt 0 4pt; padding-bottom: 2pt; border-bottom: 1px solid #bbb; break-after: avoid; }
h3 { font-size: 11pt; margin: 11pt 0 4pt; break-after: avoid; }
p, ul, ol { margin: 3pt 0 5pt; }
li { margin: 1.5pt 0; }
a { color: #0b4f9c; text-decoration: none; }
table { border-collapse: collapse; width: 100%; margin: 5pt 0 7pt; font-size: 8.2pt; break-inside: auto; }
th, td { border: 1px solid #c4c4c4; padding: 2.2pt 4.5pt; text-align: left; vertical-align: top; }
th { background: #eef1f5; }
tr { break-inside: avoid; }
code { font-family: Menlo, Consolas, monospace; font-size: 8.4pt; background: #f1f3f5; padding: 0 2pt; border-radius: 2pt; }
pre { background: #f6f8fa; border: 1px solid #dde1e6; border-radius: 3pt; padding: 5pt 7pt; white-space: pre-wrap; word-break: break-word; break-inside: avoid; }
pre code { background: none; padding: 0; font-size: 8pt; }
blockquote { margin: 6pt 0; padding: 2pt 9pt; border-left: 3px solid #9aa5b1; color: #333; background: #f8f9fb; }
img { max-width: 100%; display: block; margin: 5pt auto; break-inside: avoid; }
img[src*="screenshots/"] { max-width: 66%; }
img[src$=".svg"] { max-width: 88%; }
.mermaid { text-align: center; margin: 6pt 0; break-inside: avoid; }
.mermaid svg { max-width: 76%; height: auto; }
hr { border: none; border-top: 1px solid #ccc; margin: 10pt 0; }
"""

HTML = """<!DOCTYPE html>
<html lang="tr"><head><meta charset="utf-8"><title>{title}</title>
<style>{css}</style></head><body>
{body}
<script type="module">
import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";
mermaid.initialize({{ startOnLoad: true, theme: "neutral", sequence: {{ useMaxWidth: true }} }});
</script>
</body></html>
"""


def github_slug(value: str, separator: str = "-") -> str:
    """GitHub'ın başlık bağlantılarıyla aynı kimlikleri üretir (İçindekiler çalışsın diye)."""
    value = unicodedata.normalize("NFC", value).strip().lower()
    value = re.sub(r"[^\w\- ]", "", value)
    return value.replace(" ", separator)


def find_chrome() -> str:
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
        found = shutil.which(candidate)
        if found:
            return found
    sys.exit("Google Chrome bulunamadı. Alternatif: GitHub'daki README sayfasını tarayıcıdan PDF olarak yazdırın.")


def build_html(source: Path) -> str:
    text = source.read_text(encoding="utf-8")
    body = markdown.markdown(
        text,
        extensions=["tables", "toc", "sane_lists", "pymdownx.superfences"],
        extension_configs={
            "toc": {"slugify": github_slug},
            "pymdownx.superfences": {
                "custom_fences": [{"name": "mermaid", "class": "mermaid", "format": superfences.fence_div_format}]
            },
        },
    )
    title = re.search(r"^# (.+)$", text, re.M)
    return HTML.format(title=title.group(1) if title else "Rapor", css=CSS, body=body)


def main() -> None:
    parser = argparse.ArgumentParser(description="README.md -> PDF")
    parser.add_argument("--source", default=str(ROOT / "README.md"))
    parser.add_argument("--output", default=str(ROOT / "docs" / "rapor.pdf"))
    args = parser.parse_args()

    source, output = Path(args.source).resolve(), Path(args.output).resolve()
    # HTML, README ile aynı klasöre yazılır ki göreli resim yolları çalışsın.
    with tempfile.NamedTemporaryFile("w", suffix=".html", dir=source.parent, delete=False, encoding="utf-8") as handle:
        handle.write(build_html(source))
        html_path = Path(handle.name)
    try:
        subprocess.run(
            [
                find_chrome(),
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                "--virtual-time-budget=20000",
                f"--print-to-pdf={output}",
                html_path.as_uri(),
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
    finally:
        html_path.unlink(missing_ok=True)
    print(f"PDF yazıldı: {output}")


if __name__ == "__main__":
    main()
