# TGSell — the TG Sell operator console

These are the console's own React components, compiled from the app's `src/components/`.
The look is a green ledger sheet: dense tables, figures in a monospace, one blue ink for
anything you can press, and colour reserved for what a state means. Build screens from these
components and don't restyle them.

## Setup

Wrap every screen once, in the order the app does:

```jsx
const { ThemeProvider, ToastProvider } = window.TGSell;
<ThemeProvider><ToastProvider>{screen}</ToastProvider></ThemeProvider>
```

`useToast()` needs `ToastProvider` and `useTheme()` needs `ThemeProvider`. For dark mode, call
`useTheme().setTheme("dark")`. The provider manages `data-theme` on `<html>` and resets it if
you set it by hand.

The stylesheet sets `html`, `body` and `#root` to `height: 100%; overflow: hidden`, so the
window never scrolls; regions inside it do. A full screen is a root with a height, then `Page`
containing `PageHeader`, `PageFill` (or `PageBody`) and an optional `Footer`:

```jsx
const { Page, PageHeader, PageFill, Grid, Stat, Panel, Row, Button, Icon, ICON } = window.TGSell;
<div style={{ height: "100vh" }}>
  <Page>
    <PageHeader title="Inventory" actions={
      <Button size="sm" variant="primary"><Icon.Sell size={12} {...ICON} />Sell selected</Button>} />
    <PageFill>
      <Grid cols={4}>
        <Stat label="Ready to sell" value="5" tone="good" />
        <Stat label="2FA waiting" value="24" tone="warn" />
      </Grid>
      <Panel title="Why the rest are blocked" className="mt-3">
        <Row label="No buyer wants the country">3</Row>
      </Panel>
    </PageFill>
  </Page>
</div>
```

## Styling

The styling is Tailwind utility classes, compiled into `styles.css`. Only the compiled classes
exist, so stick to the families below. For a one-off size use `style={{ height: 240 }}`, not
`h-[240px]`.

| Role | Classes |
|---|---|
| Ground and surfaces | `bg-app` for the page ground, `bg-surface` for panels, `bg-raised` for popovers, `bg-sunken` for wells and footers |
| Lines | `border-line`, `border-line-strong` |
| Ink | `text-ink` for body text, `text-muted` for secondary text, `text-faint` for meta |
| Interactive (the one accent) | `bg-accent text-accent-ink`, `bg-accent-soft text-accent`, `border-accent-line` |
| State (ink on its soft tint) | `good` means sellable, alive or verified; `warn` means waiting, held or stale; `bad` means failed, dead or destructive; `info` means sold or closed; `neutral` means unverified or unknown. Use them as `text-good bg-good-soft` and so on |
| Rail (the dark binding) | `bg-rail`, `text-rail-ink`, `text-rail-muted` |
| Type (a named scale, px) | `text-2xs` 10 for stamps, `text-xs` 11 for meta, `text-sm` 12 for labels and small controls, `text-base` 13 for body and titles, `text-md` 14 for dialog titles, `text-lg` 16, `text-xl` 18, `text-2xl` 22, `text-3xl` 26 for stat figures; never a size by hand. `font-mono tabular-nums` for phone numbers, money and counts |
| Radius | `rounded-[6px]` for controls, `rounded-[7px]` for callouts, `rounded-[10px]` for panels |
| Spacing | `p-3` for the page gutter, `gap-3` between panels, `px-3` inside panels |

The component classes are `panel`, `pop`, `float`, `stamp`, `kbd` and `scroll-area`. The
colours are CSS variables, such as `var(--c-accent)` and `var(--c-good-soft)`; use them in `style`
and as chart colours. There are no gradients and no translucency.

## What the components assume

- Money is integer cents: `money(140)` gives `$1.40`.
- Icons are semantic members, drawn with the app's stroke: `<Icon.Refresh size={14} {...ICON} />`.
- Form controls are plain elements inside `Field`, styled with the exported strings:
  `<input className={inputClass} />`, `selectClass` and `textareaClass`.
- A state is a `Pill`, given the stored value. `<Pill value="locked_2fa" />` reads "2FA".
- Destructive actions use `Button variant="danger"`. Irreversible ones go through a
  `ConfirmDialog` with a `phrase` the user must type.
- Detail opens in a `Drawer` over the list. Use a `Modal` only for a choice that is
  irreversible or blocking.
- A `DataTable` fills its parent: put it in `<Panel fill bodyClassName="p-0">` inside an element
  with a height.

## Where the truth lives

- `styles.css` imports the fonts and `_ds_bundle.css`, which holds the tokens (`:root` and
  `:root[data-theme="dark"]`), the component classes and every utility.
- For a component, read `components/<group>/<Name>/<Name>.prompt.md` for usage and examples,
  and `<Name>.d.ts` for its props.
