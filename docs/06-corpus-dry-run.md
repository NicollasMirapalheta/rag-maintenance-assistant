# Corpus dry run — findings before the first ingestion

Nine manuals, 845 pages, extracted and chunked without embedding or writing to the
database. The point of running this first is that embeddings are cheap but an eval
set built on corrupted chunks is not: every recall number measured afterwards would
be measuring the extraction bug rather than the retrieval.

Token counts below are approximate (the sandbox could not reach tiktoken's
encoding file, so they use a 4-characters-per-token estimate). Everything else —
page counts, text-layer coverage, section titles, chunk contents — is exact.

| Document | Pages | No text layer | Chunks | Tok/page | Titled | Table-like |
|---|---:|---:|---:|---:|---:|---:|
| UPS3 circulator (Grundfos) | 22 | 1 | 28 | 526 | 96 % | 29 % |
| Atlas Copco CR piston | 53 | 15 | 59 | 305 | 98 % | 3 % |
| Grundfos CR/CRI/CRN/CRT | 28 | 2 | 40 | 616 | 98 % | 15 % |
| Flygt 2250 | 42 | 3 | 43 | 399 | 91 % | 12 % |
| ABB low voltage motors | 16 | 0 | 26 | 687 | 81 % | 12 % |
| Delaware tender appendix F | 92 | 13 | 109 | 449 | 100 % | 17 % |
| SKF Bearing Maintenance Handbook | 454 | 29 | 517 | 417 | 99 % | 17 % |
| WEG W22Xdb flameproof | 68 | 3 | 96 | 658 | 99 % | 6 % |
| Atlas Copco SF stationary | 70 | 2 | 80 | 392 | 100 % | 4 % |
| **Total** | **845** | **68** | **998** | **445** | | |

About 376k tokens to embed — **$0.0075**, once. The HNSW index over 998 vectors is
roughly 6 MB. Cost is not a consideration at this size; re-ingesting after every fix
is free in practice.

Two corrections to earlier estimates: the ABB manual is 16 pages, not 88, and the
SKF handbook is 454, not 438. Those earlier figures came from a page-fetching tool
guessing at length, not from opening the file.

---

## 1. OCR is genuinely needed — 68 pages, 8 % of the corpus

This is the good surprise. The worry was that every document had a clean text layer
and `ingestion/ocr.py` would ship untested with an OCR-coverage metric of 0 %. It
does not: 68 pages fall below the 100-character threshold and take the OCR path.

The distribution is informative:

- **Atlas Copco CR piston — 15 of 53**, including an unbroken run from page 23 to 35.
  A contiguous block that size is a parts-diagram or exploded-view section, not a scan.
- **SKF handbook — 29 of 454**, scattered singly. Almost certainly full-page figures.
- **Delaware appendix — 13 of 92**, in pairs (39–41, 70–71, 78–79). Pairs suggest
  inserted scanned datasheets, which is the most interesting case of the three.

Worth knowing before celebrating: a page that is *entirely a diagram* will OCR into
axis labels and callout numbers, which is noise, not content. The honest metric to
publish is not "68 pages OCR'd" but how many of those produced usable text. Running
the ingestion with Tesseract on and inspecting a sample of the resulting chunks is
the way to find out.

## 2. Two-column pages are being read straight across — the serious bug

`page.extract_text()` returns words in reading order for a single column. On a
two-column page it interleaves them line by line, producing sentences that are
grammatical fragments of two unrelated paragraphs. From the Grundfos CR manual,
page 15, exactly as it would be stored and embedded:

> "Gradually open the isolating valve in the suction line until a **9.3 Pump
> cycling** steady stream of airless water runs out of the priming hole."

The ABB manual does the same thing:

> "Dismantling and assembly of machines must be carried **3.1.1 Operating
> conditions** out by qualified personnel..."

This is worse than it looks. The chunk is not merely ugly — its meaning is
destroyed, its embedding is an average of two unrelated topics, and if it is ever
cited the `cited_text` shown to the user is nonsense. On a corpus where most
manuals are two-column, this affects the majority of chunks.

**It is fixable, and cheaply.** Cropping the page at the midpoint and extracting
each half separately recovers both columns cleanly — verified on the same page:

> LEFT: "Gradually open the isolating valve in the suction line until a steady
> stream of airless water runs out of the priming hole. Close the plug and tighten
> securely..."
>
> RIGHT: "9.3 Pump cycling — Pump cycling should be checked to ensure the pump is
> not starting more often than the following max. starts per hour..."

A fixed midpoint split is too naive for the whole corpus, because single-column
pages and full-width tables would be cut in half. The robust version detects a
**gutter** — a vertical band spanning most of the page height that contains no
words — and only splits when one exists. Pages without a gutter are extracted as
they are today.

## 3. `detect_heading` is matching things that are not headings

`section_title` appears in every citation, so a wrong one is a visible defect. The
regex `^\d+(\.\d+){0,3}\.?\s+(.{0,58})$` matches four kinds of non-heading:

| What was captured as a section title | What it actually is |
|---|---|
| `26 2022 2096 26` | An Atlas Copco document part number |
| `1. Switch off the power supply.` | Step 1 of a numbered procedure |
| `18 Flygt 2250 Installation, Operation, and Maintenance Manual` | A page footer |
| `29 Liquid contaminants reduce the lubricant viscosity` | A row code in a troubleshooting table |

The "titled" column in the table above reads 96–100 %, which looked like a success
and is actually the symptom: near-total coverage means it is matching almost
anything. Candidate tightenings, in rough order of value: require the numbering to
have a dot (`6.3`, not a bare `26`) or be at the start of a line that is
typographically distinct; reject lines ending in a full stop, which excludes
procedure steps; reject lines that are mostly digits; and reject a line that
repeats on many pages, which excludes footers.

Point 5 below gives a stronger option that would replace most of this.

## 4. Rotated sidebar text arrives reversed

Grundfos pages carry a vertical spine label. It extracts as:

    15 )SU( hsilgnE          ← "English (US) 15", rotated 90° and read backwards

Small, but it lands inside chunk text and one of these became a `section_title`.
pdfplumber exposes `upright` on every character, so filtering non-upright
characters removes this class of noise in one line.

## 5. Numeric tables lose their headers

Roughly 17 % of chunks look like the Delaware appendix, page 45:

    1000 1500 2000 2500 3000 3500 4000 4500 5000
    10 0.97 0.92 0.88
    15 0.98 0.94 0.90 0.86
    20 1.00 0.95 0.91 0.87 0.83

That is an altitude/temperature derating table. Stripped of its caption and axis
labels it is unembeddable — nothing about that text is close in vector space to
"what is the derating factor at 2000 m and 40 °C?".

pdfplumber has `extract_tables()`, which returns tables as cell grids. Rendering
each detected table as markdown, with the caption line above it kept as context,
would make these chunks retrievable and would incidentally solve much of the
heading problem too, since table regions could then be excluded from the prose
extraction path.

This is the largest of the four fixes and the one most reasonable to defer — but it
is also the one a reviewer is most likely to probe, because "what does your system
do with tables?" is *the* question about RAG over technical documentation.

## 6. Running headers repeat into every chunk

`Instruction book` appears on 39 of 70 Atlas Copco pages; `www.weg.net` heads most
WEG pages. Detecting lines that recur on more than half a document's pages and
stripping them is a dozen lines of code and measurably improves what gets embedded.

---

## Suggested order

1. **Gutter-aware column extraction** (§2) — largest correctness gain, contained change.
2. **Heading detection** (§3) and **non-upright filtering** (§4) — small, and they
   clean up what the user sees in citations.
3. **Running header stripping** (§6) — small.
4. **Table extraction** (§5) — largest, most visible, most deferrable.

Then ingest, and build the eval set against chunks that are actually correct.

## The counter-argument for ingesting first

Everything above can also be fixed *after* a first ingestion. Ingestion is
idempotent and `--force` re-runs cost under a cent, so nothing is lost materially
by indexing the corpus as-is, asking it real questions, and letting the failures
argue for which fix matters most. That has the advantage of grounding the work in
observed retrieval failures rather than in inspection — which is precisely how the
four bugs on day one of Phase 1 were found.

The argument against is only that a calibrated `SCORE_FLOOR` or a recall number
measured on the current chunks would have to be thrown away and re-measured.
