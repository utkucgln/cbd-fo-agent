# Diagram patterns

All diagrams are inline SVG inside `<figure><div class="canvas">…</div></figure>`, styled by the classes in [template.html](../assets/template.html). Never use raster images for diagrams.

## Text width budget (Segoe UI)

Estimate before placing text; every label must fit its box or gap.

| Class | Size | ≈ px per character |
|---|---|---|
| `t-sub`, `flow-label`, `gw-sub`, `note-aside` | 12.5 px | 6.4 |
| `msg-label` | 13 px | 6.8 |
| `t-title-sm`, `seq-head-text`, `chip-text` | 13.5 px bold | 7.6 |
| `t-title`, `zone-title` | 15 px bold | 8.3 |
| `gw-title` | 16 px bold | 8.8 |

Use `text-anchor="middle"` for centred labels and `text-anchor="end"` when a label must end before an arrow. Split long labels into two lines (≈17–18 px apart). `msg-label` and `note-aside` have a white halo, so they may cross lifelines.

## Architecture figure (Figure 1)

- `viewBox="0 0 1110 H"`. Lane labels (`<g class="lane">`) in x 0–108; content in x 125–1090.
- Rows top to bottom: Channel (client device, outside Azure) → Edge → Azure boundary (`azure-boundary` + title) containing Compute (`zone`) → Gateways (`gw-bar`, `gw-bar-2`) → Backends → Cross-cutting (`bx-grey`, five 183-px slots at x = 125, 321, 516, 712, 907).
- To shift a block down, wrap it in `<g transform="translate(0,dy)">` and keep inner coordinates.
- Box classes:
  - `bx` Azure service, with its official icon.
  - `bx-new` new component, with a `tag-new` "NEW" text at top-right.
  - `bx-existing` existing component, with a `tag-existing` "EXISTING" text.
  - `bx-tbd` undecided component, with a `t-tbd` note such as "hosting service TBD".
- Chips (`chip` + `chip-text-sm`) list capabilities inside a component; use circled numbers ①–⑦ for guard layers and keep them identical across both figures and the guard cards.
- Dark gateway bars: put icons on a white `icon-plate` (46×46) with the 32×32 icon centred inside.

## Arrows and request/response types

- Markers: `f1-arrow` (blue) and `f1-arrow-text` (purple), both `orient="auto-start-reverse"` so one marker id serves both ends.
- Request/response pairs: use one line with `marker-start` + `marker-end`, or two parallel arrows (request above, response below) when labels differ.
- Primary channel (for example voice / WebSocket): `flow` + `flow-label-voice`. Secondary channel (for example text / HTTPS): `flow-text` (dashed purple) + `flow-label-text`.
- Always label payload types: `request: audio · response: audio + text / A2A`, `request: text · response: text`. Add a "Request and response types" table under the figure (one row per hop: hop, transport, request, response with `pill-type audio|text`).
- Direct service calls that bypass a gateway: draw the arrow straight past the gateway row and label it "direct call".
- Leave ≥ 12 px between an arrow and any label; arrowheads end 1–2 px before the target box edge.

## Sequence diagram (Figure 2)

- Columns: box width 140, step 155, centres `80 + 155·k`, headers y 10–110. Width = last centre + 80.
- Header classes: `seq-head` (Azure service, with icon), `seq-head-vg` (the new/central component, white text `seq-head-text-w`), `seq-head-ext` (existing non-Azure component, neutral badge).
- `stripe` rects on alternate columns; `lifeline` dashed lines to the bottom.
- Messages every 45 px:
  - `msg` solid blue = request / call, marker `f2-solid`
  - `msg-ret` dashed grey = response, marker `f2-dash`
  - `msg-block` dashed red = blocked / error, marker `f2-red`
  - `pass` circles (r 4.5) where a message passes through an intermediate lifeline (gateway, edge)
  - `step` badge (circle r 9 at label start, y − 13) numbered 1..n
  - label `msg-label` at y − 8, starting with `<tspan class="type-audio">AUDIO</tspan>` and/or `<tspan class="type-text">TEXT</tspan>`
- Notes: `note` rect + `note-text note-sm`; side remarks with `note-aside`.
- Alternative path: `alt-frame` + `alt-tab` + `alt-tab-text`; optional `quote-box` with `quote-text` for fixed user-facing messages.
- Add a flow table under the figure: Flow | Request → response | Steps.

## Icons

- Use [icon-map.json](../assets/icon-map.json) short names; copy with `scripts/get-azure-icons.ps1`. Reference as `<image href="azure-icons/<name>.svg" …><title>Official name</title></image>` in SVG and `<img src="azure-icons/<name>.svg" alt="">` in HTML. Do not inline icon SVG markup (gradient ids collide).
- Microsoft icon terms: use only for Azure services, unmodified (no crop, recolor, rotate), with the product name nearby. Customer or third-party components (API gateways like Kong, agents, MCP servers, apps) get a neutral badge:
  - text monogram: `<g class="nbadge" transform="translate(x,y)"><rect width="36" height="36" rx="8"/><text x="18" y="22">MCP</text></g>`
  - agent glyph: the three-node path used in the template.
- There is no plain "Entra ID" icon in V24; use `managed-identities` for Entra ID / managed identity / Agent ID.

## Accessibility and consistency

- Every SVG has `role="img"`, `<title>` and a `<desc>` describing all boxes and arrows; update the `<desc>` whenever the figure changes.
- Figure captions (`figcaption`) and a `legend-note` explaining line styles, box styles, badges and numbering.
- After any rename, search the whole file (diagrams, desc, tables, legend, nav) for the old term.
