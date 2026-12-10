# Articog Creative Intelligence — Design System

## Brand source
Inspected `articog-website-v2-main/app/globals.css` and `app/layout.tsx` from the supplied website ZIP. The source uses Sora via `next/font/google`, a black canvas (`#000000`), white foreground/accent, subtle white-alpha borders/surfaces, uppercase tracked labels, responsive clamp-based type sizing, and rounded component radii. This starter carries those decisions into a dense product workspace rather than copying the marketing-site layout.

## Foundations
- Typeface: **Sora**, weights 400/500/600/700.
- Canvas: `#050505`; primary panel: `#0D0D0E`; elevated panel: `#141416`.
- Text: `#F5F5F5`; secondary: `#929297`; tertiary: `#68686D`.
- Borders: `rgba(255,255,255,.10)`; subdued surface: `rgba(255,255,255,.018–.045)`.
- Accent: white for primary actions; semantic colours only for review status (green ready, amber fix).

## Shape and edges
- Small control: 8px.
- Input/button: 10–12px.
- Standard card: 16–22px.
- Hero/large container: 22–28px.
- Pills: 999px.
- Borders: 1px neutral, never heavy outlines by default.
- Focus: visible neutral border plus soft 3px ring.

## Typography
- Page title: clamp(30px, 4vw, 46px), 600 weight, tight negative tracking.
- Section heading: 17–22px, 600.
- Body: 12–14px, line-height 1.6–1.7.
- Labels: 10–11px, uppercase, 0.12–0.16em tracking.
- Numeric metrics use tabular alignment where added.

## Layout
- Desktop: 248px navigation rail + fluid content canvas, max width 1600px.
- Content padding: 34px / responsive 22px.
- Card grid gap: 16px.
- Mobile breakpoint: 900px collapses navigation; 560px collapses form/card grids.
- Keep forms to two columns on desktop and one on mobile.

## Component rules
- Buttons: 10px radius, 11–16px horizontal padding, primary white / secondary charcoal.
- Cards: subtle border, 20px padding, restrained shadow.
- Inputs: dark fill, 1px border, 10px radius, clear focus state.
- Status pills: fully rounded, small text; semantic colour only when status requires it.
- Tables: small uppercase headers, quiet dividers, no vertical gridlines.
- Upload zone: dashed border, 18px radius, generous whitespace.

## UX principles
- Keep one primary action per screen.
- Show the four-step review sequence and preserve user inputs while navigating.
- Clearly distinguish verified findings from estimates, subjective creative notes and hypotheses.
- Never show sample findings as actual AI output.
- Human approval is mandatory; the tool must not autonomously approve a video.
- Provide keyboard focus, labels and mobile-safe touch targets.

## Do not drift
Do not introduce gradients as a dominant brand treatment, bright coloured cards, random corner radii, multiple accent colours, oversized marketing-style hero blocks inside the working tool, or decorative 3D brain/virality visualizations in v1.
