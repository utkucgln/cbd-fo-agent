---
name: azure-architecture-doc
description: 'Create a polished single-page HTML architecture document (and optional PDF) with official Azure architecture icons: layered target-architecture diagram, sequence / call-flow diagram, audio and text request/response types, Azure services list, guardrails, data residency and follow-up actions. Use when asked to turn a PDF, design notes, meeting feedback or an existing solution into an architecture page; draw Azure architecture or call-flow diagrams with official Azure icons; update an architecture diagram from review feedback; or export the architecture HTML to PDF preserving the design.'
argument-hint: 'Source (PDF, notes, meeting feedback or repo path) and output folder'
---

# Azure Architecture Document

Produces a self-contained HTML architecture document in a fixed, reviewed format: Microsoft-style hero, sticky section menu, card sections, inline SVG diagrams with official Azure icons, and colour-coded tables. Optionally exports an A4 PDF that keeps the on-screen design.

## When to use

- "Check this PDF / these notes and create an HTML page with official Azure icons"
- "Update the architecture and flow based on this feedback"
- "Add request and response types", "remove section N", "rename X to Y" on such a document
- "Convert this HTML to PDF preserving the design"

## Outputs

| File | Notes |
|---|---|
| `<out>/<name>.html` | Single file: inline CSS and SVG; built from [template](./assets/template.html) |
| `<out>/azure-icons/*.svg` | Official Azure icons, unmodified, copied by [script](./scripts/get-azure-icons.ps1) |
| `<out>/<name>.pdf` | Optional, from [html-to-pdf.js](./scripts/html-to-pdf.js) |

## Procedure

### 1. Read the source

- PDF: extract text and page images, then view the page images to understand any figures:
  ```powershell
  python -c "import pymupdf,os; d=pymupdf.open(r'<file.pdf>'); o=os.path.join(os.environ['TEMP'],'src_pages'); os.makedirs(o,exist_ok=True); open(os.path.join(o,'text.txt'),'w',encoding='utf-8').write('\n'.join(f'=== PAGE {i+1} ===\n'+p.get_text() for i,p in enumerate(d))); [p.get_pixmap(dpi=110).save(os.path.join(o,f'page_{i+1}.png')) for i,p in enumerate(d)]"
  ```
  Install `pymupdf` into the active venv if it is missing.
- Meeting notes or feedback: list every point and map each one to a section or diagram element, so nothing is dropped.
- Existing repo: read only the files needed to identify components, hosting and flows.

### 2. Plan the content

Default sections (keep numbering contiguous; drop any the user does not want):

1. **Target architecture**: summary paragraph, Figure 1, "Request and response types" table, "Azure services in this design" grid.
2. **Call flows**: Figure 2 (sequence), flow table with a Request → response column.
3. **Configuration / personalisation** (optional): settings table and constraint callout.
4. **Guardrails**: principle callout, 4.1 platform facts, 4.2 guardrail configuration, 4.3 layered guard model cards (①..⑦).
5. **Data residency**: what stays in region and what is processed elsewhere.
6. **Follow-up actions**: owner pills only for named owners, otherwise `TBD`; status Open/Done.

Optional extras if the source has them: purpose plus "at a glance" cards, requirements table, key design decisions, resilience and DR tiers (`tier t0..t3`), sources.

Content rules:
- Do not invent facts, owners, figures or hosting choices. Mark unknowns `TBD` and use `bx-tbd` boxes.
- Ask the user (one short question with options) only when the answer changes the diagram, for example an undecided hosting service or whether to keep a component.
- Mark new and existing components (`bx-new` / `bx-existing`) and distinguish channels (solid voice / dashed text).
- Label payload types (audio, text) on every hop and message.

### 3. Get icons

```powershell
# Short names come from assets/icon-map.json
& "<skill>/scripts/get-azure-icons.ps1" -Destination "<out>/azure-icons" -Names mobile,aks,cosmos-db,api-management,ai-gateway,foundry,ai-search,managed-identities,key-vault,defender-for-cloud,application-insights,sentinel
# Unknown service: search, then copy with short=path
& "<skill>/scripts/get-azure-icons.ps1" -Find 'Container-App'
& "<skill>/scripts/get-azure-icons.ps1" -Destination "<out>/azure-icons" -Names 'container-apps=other/02884-icon-service-Worker-Container-App.svg'
```

The script caches the official zip (V24 by default) in `%TEMP%`. Check [the Azure icons page](https://learn.microsoft.com/azure/architecture/icons/) for a newer version and pass `-Version`. Azure icons are only for Azure services; use neutral badges for everything else.

### 4. Build the HTML

1. Copy [template.html](./assets/template.html) to `<out>/<name>.html`, replace every `{{PLACEHOLDER}}`, and delete unused sections and nav links.
2. Lay out Figure 1 and Figure 2 following [diagram patterns](./references/diagram-patterns.md): coordinates, text-width budget, arrows, sequence messages, icons and neutral badges.
3. Keep each SVG `<desc>`, the legend note and the tables consistent with the diagrams.
4. When the user edits the file between turns, re-read it before changing anything. Existing files cannot be recreated with a create tool; edit them in chunks, using the exact old text.

### 5. Verify in a browser

- Open the file in the integrated browser with a new page (`forceNew`). Earlier pages that are not visible return stale screenshots.
- Set the viewport to 1280 × 1150 and scroll with `window.scrollTo({top, behavior: 'instant'})`, because the page uses smooth scrolling. Screenshot each figure.
- Check for broken icons: `document.images` with `naturalWidth === 0` must be empty.
- Check overlaps, clipped labels, arrow ends and legend accuracy; fix them and re-check.
- After renames or removals, search for the old terms, `section N` references and `href="#..."` anchors.

### 6. Export the PDF (when asked)

```powershell
node "<skill>/scripts/html-to-pdf.js" "<out>/<name>.html" "<out>/<name>.pdf" --playwright "<folder with node_modules/playwright>"
python "<skill>/scripts/check-pdf.py" "<out>/<name>.pdf"
```

- The script renders screen styles with backgrounds on A4 at scale 0.75. It narrows figures to 88% so a figure fits under the intro, and avoids page breaks inside figures, cards, table rows and the residency block.
- It uses installed Microsoft Edge (`channel: 'msedge'`), so no browser download is needed. If Playwright is not installed, run `npm i playwright` in a temp folder and pass that folder with `--playwright`.
- View the rasterized pages (`%TEMP%/pdfcheck/page-N.png`). If a block splits or leaves a large gap, adjust `--scale`, `--figure-width` or the break rules, then re-run. The HTML file is never modified for the PDF.

### 7. Report

Summarise briefly: the files created, the sections, any assumptions or TBDs, and anything the user should confirm, such as conflicting statements in the source.
