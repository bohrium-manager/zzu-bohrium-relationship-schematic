#!/usr/bin/env python3
"""Create explicitly synthetic local test materials, never organizer-case answers."""
from __future__ import annotations

import argparse
from pathlib import Path


def create_template(path: Path) -> None:
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333333333), Inches(7.5)
    prs.core_properties.title = "Synthetic interface template only"
    prs.core_properties.subject = "No research findings or organizer case data"
    prs.core_properties.author = ""
    path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(path))


def create_pdf(path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    plt.rcParams.update({"font.family":"DejaVu Sans", "pdf.fonttype":42})
    figure, axis = plt.subplots(figsize=(8.27, 11.69))
    figure.subplots_adjust(top=.77, bottom=.38, left=.18, right=.85)
    figure.text(.05,.95,"SYNTHETIC INTERFACE SOURCE ONLY", fontsize=20, fontweight="bold")
    figure.text(.05,.91,"This document tests PDF indexing and source-figure cropping; it is not a research paper.", fontsize=10)
    axis.bar(["Control", "Response"], [1.0, 2.0], color=["#3667A7", "#5B9BD5"], yerr=[.1,.2], capsize=5)
    axis.set_ylabel("synthetic units")
    axis.set_title("Literal test values from the synthetic CSV")
    figure.text(.05,.29,"Figure 1. Synthetic interface illustration, not a research result.", fontsize=10)
    figure.text(.05,.25,"Data are supplied only for software interface validation.", fontsize=9)
    path.parent.mkdir(parents=True, exist_ok=True)
    with PdfPages(path) as pdf:
        pdf.savefig(figure)
    plt.close(figure)


def create_workbook(path: Path) -> None:
    from openpyxl import Workbook
    book = Workbook()
    sheet = book.active
    sheet.title = "InterfaceOnly"
    sheet.append(["SYNTHETIC INTERFACE ONLY - not organizer data"])
    sheet.append(["condition", "outcome", "spread", "unit"])
    sheet.append(["A", 3.0, 0.25, "synthetic units"])
    sheet.append(["B", 4.0, 0.50, "synthetic units"])
    sheet["A6"] = "formula without a recalculated cache"
    sheet["B6"] = "=SUM(B3:B4)"
    book.properties.title = "Synthetic interface workbook only"
    book.properties.creator = ""
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    book.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--outdir", required=True)
    args = parser.parse_args()
    root = Path(args.outdir).expanduser().resolve()
    if root.is_symlink():
        parser.exit(2, "error: generator output root must be a real directory")
    create_template(root / "synthetic_template.pptx")
    create_pdf(root / "synthetic_source.pdf")
    create_workbook(root / "interface_workbook.xlsx")
    print("Created explicitly synthetic local template, one-page PDF and worksheet in the requested work directory; no organizer case data was used.")

if __name__ == "__main__":
    main()
