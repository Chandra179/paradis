"""Generate a four-page smoke test PDF, independent of reader material."""

import sys

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

pdf = Canvas(sys.argv[1], pagesize=(480, 360), invariant=True)
pdf.setFont("Helvetica", 16)
pdf.drawString(30, 290, "Revenue increased by 20 percent.")
pdf.drawString(30, 200, "E = mc")
pdf.setFont("Helvetica", 10)
pdf.drawString(82, 207, "2")
pdf.showPage()
for x in (30, 170, 310, 450):
    pdf.line(x, 140, x, 290)
for y in (140, 190, 240, 290):
    pdf.line(30, y, 450, y)
rows = [
    ("Year", "Revenue", "Income"),
    ("2022", "$120M", "$15M"),
    ("2023", "$135M", "($8M)"),
]
for i, row in enumerate(rows):
    for j, cell in enumerate(row):
        pdf.drawString(45 + j * 140, 260 - i * 50, cell)
pdf.showPage()
im = Image.new("RGB", (800, 100), "white")
ImageDraw.Draw(im).text(
    (20, 20),
    "Inventory rose in March.",
    font=ImageFont.load_default(size=42),
    fill="black",
)
pdf.drawImage(ImageReader(im), 30, 180, width=400, height=50)
pdf.showPage()
pdf.drawString(80, 305, "Revenue by year (USD millions)")
for x, height, year in [(120, 120, "2022"), (260, 135, "2023")]:
    pdf.rect(x, 70, 80, height, fill=1)
    pdf.drawString(x + 20, 50, year)
    pdf.drawString(x + 20, 80 + height, str(height))
pdf.showPage()
pdf.save()
