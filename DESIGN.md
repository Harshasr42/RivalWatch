# RivalWatch — Design system: "Signal Room"

Board: `/design-board` (run the frontend) · screenshots: `screenshots/design-board-{dark,light,mobile-dark}.png`.
Tokens: `frontend/app/globals.css` (CSS variables + Tailwind 4 `@theme inline`). Components: `frontend/components/rw/`.

## 1. Concept
An **intelligence console**, not a SaaS dashboard. The room is quiet graphite. Competitor moves arrive as **signals**: radar pings and
signal-strength bars. Every claim is backed by a **clipping**, an excerpt cut from the source page in mono and highlighted where it was
found, with its URL and timestamp. Two accents, each with one job:
- **Signal (phosphor sage)**: something happened / an action you can take.
- **Evidence (highlighter amber)**: this is the proof.
Nothing glows unless it means something. Colour is never the only cue: change types also carry glyphs (+ − Δ ≈ =).

Why it fits: the product's promise is traceable evidence, so the visual language comes from field dossiers (clippings, field codes,
highlighter) and from instruments (radar, gauges, grids). There are no purple gradients, glass or identical card grids.

## 2. Process (skills)
- **taste-skill** (`design-taste-frontend` 2.5.1), `start.mjs deal --page software --trade ai`. Palette dealt **green-black-bone**
  (#161c1a / #1f2725 / #e3e2da / #9fc7b8). It was taken as printed for the dark theme and extended with evidence amber, change colours
  and a light theme. Pairing dealt **Schibsted Grotesk + JetBrains Mono**, used for display + evidence, with IBM Plex Sans added for dense UI.
- **designlang:extract** on posthog.com, studied ONLY for density (none of its brand, colour, type or copy is used). Takeaways applied:
  a tight minor-second ladder in the dense UI range (11–17px), a 2/4px base unit with a 4·8·12·16·24·32·48·64 rhythm, 16/24-class body
  leading, mono reserved for data/code, and ~24px padding inside dense regions.

## 3. Colour (hex) — dark is primary
| Token | Dark | Light | Use |
|---|---|---|---|
| `--rw-bg` ground | #161C1A | #F3ECDD | page |
| `--rw-surface` | #1F2725 | #FBF7EE | panels, cards |
| `--rw-raised` | #273130 | #EBE2CF | hover, popovers (no faint text on it) |
| `--rw-line` / `-strong` | #2F3A37 / #43504C | #E0D5BF / #C4B597 | hairlines, inputs |
| `--rw-fg` ink | #E3E2DA | #1D1A15 | text |
| `--rw-muted` | #A3ACA7 | #574E41 | secondary text |
| `--rw-faint` | #919B96 | #62594B | meta, codes |
| `--rw-signal` | #9FC7B8 | #2F6650 | primary action, focus ring, added |
| `--rw-evidence` | #E8C26A | #7A4F00 | evidence, high significance |
| `--rw-highlight` | amber 28% | amber 42% | `<mark>` on excerpts |
| added / removed / modified / reworded | #9FC7B8 / #EC9A88 / #E8C26A / #A9BCDC | #2F6650 / #A23A26 / #7F5500 / #3D5378 | change types |

Contrast was checked with a WCAG script: every text token is ≥4.5:1 on ground and surface in both themes. Ink on highlight is 10.2:1 dark
and 12.5:1 light. Signal button text is 9.3:1 dark and 6.3:1 light.
Theme switching: `<html data-theme>`, set before paint from localStorage → OS preference → dark. `dark:`/`light:` Tailwind variants exist.
The shadcn variables are bridged to these tokens, so primitives inherit them.

### Chart palette (dataviz skill, validated by its script)
Categorical order for charts (`--rw-viz-1..5`), separate from UI tokens because the pale UI accents fail the chart lightness/chroma bands:
- dark (surface #1F2725): #59B47D · #C48D25 · #5182C1 · #D36854 · #9E4573. Lightness band, chroma floor, CVD (worst ΔE 8.7) and normal-vision floor (15.4) all PASS. One slot is below 3:1 vs the surface (WARN).
- light (surface #FBF7EE): #006E3B · #C48D25 · #3464A0 · #BF5542 · #87305F. All hard checks PASS. One slot WARN on contrast.
- The WARNs oblige relief, which is applied: every chart has direct value labels and a Table toggle. Single-series charts use slot 1. No dual axes. Text stays in text tokens.

## 4. Type (all SIL OFL 1.1, self-hosted woff2 in `frontend/app/fonts/` via `next/font/local`)
- **Display: Schibsted Grotesk** (variable 400–900). Headings use weight 560 with tracking −0.025em; heroes go to −0.04em. A sturdy, editorial voice.
- **UI: IBM Plex Sans** 400/500/600. Highly readable at 13px in dense tables, with an engineered tone.
- **Evidence/data: JetBrains Mono** (variable). Used for excerpts, hashes, prices, field codes (`label-code` utility: 11px, +0.08em, uppercase).
- Scale (px): 11 · 12 · 13 · 15 (body) · 17 · 22 · 28 · 40 · 56 · 80 · 120. Below 17 it is a minor-second ladder; above, the jumps are wide.
- Tabular numbers (`.tnum`) on every figure that changes.

## 5. Space, radius, elevation
- 4px base: 4–16 inside components, 24/32 between groups, 48–96 between page sections. App content max 1440; reading measure ≤70ch.
- Radius 2/3/4/6px (sheets and modals 10px). Small radii give the instrument/dossier feel.
- Elevation is a hairline border plus one soft shadow (`--rw-shadow`). The instrument grid ground (`ground-grid`, 24px) is used on the landing page and empty states only.

## 6. Motion tone
| Context | Tone | Tokens |
|---|---|---|
| App views | instrument-precise, calm | 120 ms hover; 180–240 ms panels (out faster than in); `--ease-instrument` cubic-bezier(.32,.72,0,1); no bounce |
| Signal arrivals (moves, alerts, diff reveal, live-run steps) | "ping": scale .96→1 + opacity | 40 ms stagger, max 6 items |
| Landing | cinematic | hero intro ≤1.5 s (DecryptedText), packets through the architecture diagram, pinned scroll story; Lenis on landing only |
Only transform and opacity animate. Under `prefers-reduced-motion` everything stops (CSS global rule + `gsap.matchMedia`). Loops (sweep, ticker) pause on hover.

Motion tokens come from **transitions-dev** (`frontend/app/transitions.css`, shared scale: `--duration-*`, `--ease-smooth-out`, `--scale-*`, `--blur-*`).
They were applied with **transitions-polish**: hover → `--duration-quick`; tabs, toggles, state changes and item arrival → `--duration-fast`; drawer → `--duration-slow` in / `--duration-medium` out;
modal → 250 ms in / 150 ms out (`.t-modal`); toast → 350 ms in / 250 ms out (`.t-toast`); diff rows → `.t-acc` (250 ms, symmetric);
confirm/reject → `.t-success-check`; alert arrival → `.t-badge`; stagger 40 ms, capped at 6 items.
GSAP (`components/motion/`, `components/landing/motion.ts`) covers the hero intro (≤1.4 s), the pinned what→why→do story (desktop), packets along the architecture bus,
live-run cell pulses, timeline-scrub travel (x + scaleX, never left/width) and chart entrances. React Bits provides DecryptedText (hero) and CountUp (headline stats). Lenis runs on the landing page only.

## 7. Signature details (unique to RivalWatch)
1. **Radar sweep** in the top bar that pings (amber) when a new move or alert arrives (`Radar`).
2. **Evidence clippings**: a scissor-cut top edge, a mono excerpt with a highlighter `<mark>`, and URL + timestamp as the caption line (`EvidenceClipping`).
3. **Significance as signal strength**: 1–3 bars, with a 4th bar lit while the item is new and unreviewed (`SignalStrength`).
4. **Price-move ticker**: old → new with %, transform-only marquee that pauses on hover (`PriceDelta`, `.rw-ticker`).
5. **Coverage meter**: one bar per external source (ok / empty / unavailable) on Company 360 (`Coverage`).
Plus a glyph on every change tag, a confidence gauge with a low-confidence flag, and keyboard hints (`kbd`) printed on actions.

## 8. Logo
`frontend/public/brand/logo.svg` (lockup), `mark.svg`, `icon.svg` (favicon, simplified for ≤32px: no axes, two rings, a bigger ping);
`components/rw/logo.tsx` (`Logo`, `Mark`, themable via CSS variables). Wordmark: Schibsted Grotesk 600, outlined to paths with opentype.js
(no font dependency). The mark sits on a 32-unit grid; its strokes span 3.9–28.1, so nothing is clipped (checked visually at 16/32/96 px and in the lockup).
OG image: `frontend/app/opengraph-image.png` (1200×630, screenshot of `/design-board/og`).

## 9. Do / don't
- Do: put every claim next to its clipping; show confidence and similarity as numbers; use empty states with a next step; use real names from the active workspace.
- Do: put mono only on data; use one primary (signal) button per view; keep focus rings visible (2px signal, 2px offset).
- Don't: violet or gradient accents, glow, glassmorphism, emoji icons, icon-row features, identical card grids, decorative stats not measured in `/evaluation`.
- Don't: animate layout properties; use motion in the app beyond the tokens above.
