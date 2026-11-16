"""Rasterize PDF pages to PNGs so page breaks and figures can be checked visually.

Usage: python check-pdf.py <file.pdf> [output-folder] [dpi]
"""
import os
import sys
import tempfile

import pymupdf

pdf = sys.argv[1]
folder = sys.argv[2] if len(sys.argv) > 2 else os.path.join(tempfile.gettempdir(), "pdfcheck")
dpi = int(sys.argv[3]) if len(sys.argv) > 3 else 70
os.makedirs(folder, exist_ok=True)
for name in os.listdir(folder):
    if name.startswith("page-") and name.endswith(".png"):
        os.remove(os.path.join(folder, name))
document = pymupdf.open(pdf)
for index, page in enumerate(document, start=1):
    page.get_pixmap(dpi=dpi).save(os.path.join(folder, f"page-{index}.png"))
print(f"{len(document)} pages, {round(os.path.getsize(pdf) / 1024)} KB -> {folder}")
