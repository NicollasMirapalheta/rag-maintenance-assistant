"""Generate the synthetic manual used by extraction tests.

Committed alongside its output so the fixture is reproducible rather than a binary
that appeared from nowhere. Regenerate with:

    uv run python tests/fixtures/make_fixture_pdf.py

This is SYNTHETIC TEST DATA, not a real equipment manual and not the demo corpus.
Content is written to exercise specific extraction behaviour:

- numbered section headings, for heading detection
- a heading on page 2 whose section continues onto page 3, for title carry-forward
- a page with no extractable text, for the OCR decision branch
- distinctive values (45 N.m, E-041, 4000 hours) that tests assert on exactly
"""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas

OUTPUT = Path(__file__).parent / "synthetic_manual.pdf"

PAGES: list[list[str]] = [
    [
        "SYNTHETIC TEST FIXTURE - NOT A REAL EQUIPMENT MANUAL",
        "Generated for automated tests of the extraction pipeline.",
        "",
        "1 Introduction",
        "",
        "This document describes the installation and maintenance of the",
        "fictional Model TF-100 centrifugal pump. All values are invented.",
        "",
        "Read all safety instructions before commencing any work.",
    ],
    [
        "6.3 Coupling assembly",
        "",
        "Align the coupling halves to within 0.05 mm before tightening.",
        "Apply a torque of 45 N.m to the coupling bolts following a cross",
        "pattern. Recheck the alignment after tightening.",
        "",
        "Do not reuse bolts that show any sign of thread damage.",
        "Replacement bolts must be property class 8.8 or higher.",
    ],
    [
        "Continued from the previous page. Where the shaft is misaligned by",
        "more than 0.10 mm, dismantle the coupling and repeat the procedure",
        "from the beginning.",
        "",
        "A misaligned coupling is the most common cause of premature",
        "bearing failure on this equipment.",
    ],
    [
        "7.1 Lubrication",
        "",
        "Under continuous duty, replace the bearing grease every 4000",
        "operating hours. Use a lithium-complex grease of NLGI grade 2.",
        "",
        "Under intermittent duty, the interval extends to 6000 hours.",
        "",
        "Do not mix grease types. Purge the housing completely when",
        "changing to a different grease specification.",
    ],
    [
        "9.2 Fault codes",
        "",
        "E-041  Bearing temperature above threshold.",
        "       Stop the pump and inspect the lubrication system.",
        "",
        "E-052  Suction pressure below minimum.",
        "       Check for a blocked strainer or a closed inlet valve.",
        "",
        "E-118  Motor overcurrent.",
        "       Verify the impeller turns freely by hand.",
    ],
    [],  # Intentionally blank: exercises the no-extractable-text branch.
]


def build(path: Path = OUTPUT) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=A4)
    _, height = A4

    for lines in PAGES:
        text = pdf.beginText(2.5 * cm, height - 2.5 * cm)
        text.setFont("Helvetica", 11)
        for line in lines:
            text.textLine(line)
        pdf.drawText(text)
        pdf.showPage()

    pdf.save()
    return path


if __name__ == "__main__":
    written = build()
    print(f"wrote {written} ({written.stat().st_size} bytes, {len(PAGES)} pages)")
