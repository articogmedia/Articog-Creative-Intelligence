# Design system

The interface uses a dark, low-distraction visual style with Sora typography.
Use these shared tokens and components for new UI and when updating existing
screens. Keep status text visible, preserve warnings, and never present an
automated score as a human decision.

## Tokens

Tokens are defined in `app/globals.css`.

### Surfaces and borders

| Token | Value | Use |
| --- | --- | --- |
| `--surface-canvas` | `#050505` | Page background |
| `--surface-panel` | `#0b0b0b` | Cards and form surfaces |
| `--surface-overlay` | `#101012` | Menus and overlays |
| `--surface-hover` | `#171719` | Hovered controls |
| `--surface-selected` | `#131315` | Selected controls |
| `--border-subtle` | `#333` | Card and divider borders |
| `--border-default` | `#666` | Control borders |
| `--border-strong` | `#888` | Emphasized borders |

### Text and status

| Token | Value | Use |
| --- | --- | --- |
| `--text-primary` | `#f5f5f5` | Headings and primary content |
| `--text-secondary` | `#d3d3d3` | Supporting content |
| `--text-tertiary` | `#b7b7b7` | Muted labels and help text |

Text tokens are chosen for WCAG AA contrast on the dark surfaces above. Status
tones use both a visible label and distinct text, surface, and border colors:

| Tone | Tokens |
| --- | --- |
| Must fix | `--status-must-fix-text`, `--status-must-fix-surface`, `--status-must-fix-border` |
| Should fix | `--status-should-fix-text`, `--status-should-fix-surface`, `--status-should-fix-border` |
| Can accept | `--status-can-accept-text`, `--status-can-accept-surface`, `--status-can-accept-border` |
| Incomplete | `--status-incomplete-text`, `--status-incomplete-surface`, `--status-incomplete-border` |

Use the neutral tone for statuses that are not one of those finding categories,
including readiness for human review.

### Type, spacing, shape, and motion

| Scale | Tokens |
| --- | --- |
| Type | `--font-size-12` (12px), `--font-size-14` (14px), `--font-size-16` (16px), `--font-size-20` (20px), `--font-size-28` (28px) |
| Spacing | `--space-4` (4px), `--space-8` (8px), `--space-12` (12px), `--space-16` (16px), `--space-20` (20px), `--space-24` (24px), `--space-32` (32px) |
| Radius | `--radius-sm` (4px), `--radius-md` (8px), `--radius-lg` (12px) |
| Motion | `--motion-fast` (150ms), `--motion-standard` (200ms), `--motion-slow` (250ms), `--motion-easing` |

Use `--card-padding` for shared card padding, `--button-height` for controls,
and `--page-width` to constrain page content. The legacy `--bg`, `--panel`,
`--line`, `--text`, `--muted`, `--soft`, and `--radius` variables alias the
current semantic tokens.

## Components

Shared components live in `app/components/ui/` and are exported from `index.ts`.

| Component | Use |
| --- | --- |
| `Button` | Actions. Choose `primary` for the main action, `secondary` for a supporting action, or `quiet` for a low-emphasis action. Set `loading` and `loadingLabel` for an in-progress action; disabled and focus-visible styles are included. |
| `StatusBadge` | Show a status with its text label and a `must-fix`, `should-fix`, `can-accept`, `incomplete`, or `neutral` tone. It is intentionally not interactive. |
| `Card` | Provide the shared panel surface, border, radius, and padding. Use `as` when the content needs section, article, or div semantics. |
| `FormField` | Associate a visible label and optional description or error with an input. Use the supplied control props on the field. |
| `Tabs` | Switch between related panels. Provide stable IDs, a selected ID, and change handler; arrow keys and Home/End move focus between enabled tabs. Set `renderPanels={false}` only when the screen already owns its panels and matching ARIA IDs. |
| `EmptyState` | Explain an empty result and the next step. Add an action only when one is available. |

## Screen guidance

- Keep page titles, instructions, content, and primary actions aligned to the
  shared page width and spacing scale.
- Use cards for related content, not as a substitute for headings or status
  labels.
- Keep incomplete, failed, and unverified checks visible; describe the next
  available action in loading, error, and empty states.
- Keep the score distinct from approval. A person makes the final decision.
- Use responsive layouts that stack at narrow widths, preserve keyboard access,
  and respect `prefers-reduced-motion`.
