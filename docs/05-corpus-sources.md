# Corpus sources

Provenance for everything in `data/raw/`. Every entry is a manual published by the
manufacturer (or an authorised distributor) and served publicly without a login.
They are used here to demonstrate retrieval over real technical documentation; the
PDFs themselves are **not committed** — `data/raw/` is gitignored, and this file is
how someone cloning the repository rebuilds the same corpus.

Each candidate below was fetched and checked before being listed. "Text layer"
means the PDF carries selectable text, so pdfplumber extracts it directly and no
OCR is needed. That is not cosmetic: a manual without a text layer takes the OCR
path, and mixing both is what makes the `extraction` column on `chunks` worth
having.

---

## Verified — English, text layer confirmed

| # | Document | Equipment | Pages | Why it earns a place |
|---|---|---|---:|---|
| 1 | [WEG W22Xdb Flameproof Motors — IOM](https://static.weg.net/medias/downloadcenter/haa/h3e/WEG-w22xd-flameproof-motors-installation-operation-and-maintenance-manual-13564560-manual-english-web.pdf) | Induction motor | 64 | A real torque table in **N·m** (M10 → 10, M12 → 14, M16 → 25, M20 → 36, M24 → 50) and alarm/trip thresholds (winding 140 °C / 155 °C). Exact-value lookup, the core use case |
| 2 | [ABB Low Voltage Motors — manual](https://library.e.abb.com/public/1b61e21714f3a721c1257b1a005a8182/LVStdMotorManual_GB_12_2004.pdf) | Induction motor | 88 | Greasing intervals **in operating hours**, varying by frame size and pole count (10000 / 7000 / 4000 / 3500 h). A table where the right answer depends on qualifying the question |
| 3 | [Grundfos CR, CRI, CRN, CRT — installation and operating instructions](https://www.stevenbrownassociates.com/pdf/jockey_pumps/grundfos/Grundfos_CR_O_M.pdf) | Centrifugal pump | 26 | Torques in **ft-lbs**, not N·m — see the unit trap below. Also a proper troubleshooting table |
| 4 | [Atlas Copco stationary air compressors — instruction book](https://2210pc.chem.uic.edu/nmr/downloads/copco_manual.pdf) | Screw/scroll compressor | 68 | Service plan at 2500 / 5000 / 10000 / 20000 running hours; dense specification tables across many model variants |
| 5 | [Atlas Copco CR range piston compressors — instruction book](https://www.compressorworld.com/assets/CRSeriesInstructionBook.pdf) | Piston compressor | 50 | Maintenance keyed to both calendar and hours (100 h, 500 h, 1000 h, 2000 h) — two schedules for one machine |
| 6 | [SKF Bearing Maintenance Handbook](https://web.mit.edu/2.70/Reading%20Materials/SKF-bearing-maintenance-handbook.pdf) | Bearings (cross-cutting) | ~438 | Fits and tolerances (IT6 shaft, IT7 housing), mounting procedure, relubrication theory. Large enough to test that retrieval still finds one paragraph in a book |
| 7 | [WEG motor operation and maintenance manual (Delaware DOT project appendix)](https://bidcondocs.delaware.gov/NAT/NAT26306-SANDBYPAS-appF.pdf) | Motor / pump station | 100+ | Arrived as an appendix inside a public tender — exactly the messy provenance real corpora have. Text layer holds up (~95 % selectable) |

## Unverified — same publishers, worth a look if you want more breadth

| Document | Equipment | Note |
|---|---|---|
| [Flygt 2250 — IOM](https://hekes.ee/wp-content/uploads/2020/01/Installation-Operation-and-Maintenance-2250.pdf) | Submersible pump | Not fetched; Xylem-published |
| [Flygt 3060 — IOM](https://hekes.ee/wp-content/uploads/2020/01/Installation-Operation-and-Maintenance-3060.pdf) | Submersible pump | Not fetched; Xylem-published |
| [Grundfos UPS3 — installation and operating instructions](https://api.grundfos.com/literature/Grundfosliterature-6014815.pdf) | Circulator pump | Short; useful as a small-document case |

Seven verified documents is roughly **850 pages ≈ 500k tokens**, so indexing the whole
corpus costs about **$0.01** in embeddings. Re-ingesting it twenty times during
development still rounds to nothing. There is no reason to be economical here.

---

## Two things this corpus buys the evaluation set

**A unit trap.** WEG specifies torque in N·m; Grundfos specifies it in ft-lbs. The
system prompt already says *"Quote exact values, units and tolerances as written.
Never round or convert them."* That is currently an untested claim. A question like
*"what torque for the coupling screws on a CR pump?"* must come back as `46 ft-lb`,
not silently converted to 62 N·m. Worth an eval entry of its own.

**A genuinely ambiguous question.** ABB's greasing interval depends on frame size,
pole count and speed. Asking *"how often should I grease the bearings?"* against
that manual has no single right answer — which makes it the interesting case for
judging whether retrieval surfaces the qualifying table rather than one arbitrary row.

---

## Still missing: a scanned document

Every candidate above has a text layer, so nothing here exercises `ingestion/ocr.py`
or produces a single chunk with `extraction = 'ocr'`. The OCR coverage metric would
read 0 %, and the module would ship untested against real input.

Two ways to close that, in order of preference:

1. **Find one.** Older manuals — pre-2000 scans on distributor sites, or equipment
   documentation attached to public tenders — are frequently image-only. One is
   enough.
2. **Manufacture one honestly.** Rasterise a few pages of a manual already in the
   corpus with pypdfium2 and write them back as an image-only PDF. This is a fair
   test of the OCR path — the pixels are a real page — but it must be labelled as
   synthetic in the README, because a clean 300 DPI render is a much easier scan
   than anything a technician actually photographs.

---

## How to rebuild the corpus

```
# download the PDFs above into data/raw/, then:
uv run python -m ingestion.cli data/raw/

# safe to repeat — idempotent on the file's sha256
uv run python -m ingestion.cli data/raw/
```

Filenames are used verbatim in citations, so rename on download to something a
reader can interpret: `weg-w22xdb-motor-iom.pdf`, not `13564560-manual-english-web.pdf`.
