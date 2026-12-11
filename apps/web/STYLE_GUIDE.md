# Bakul Bijak style guide

## Anyam identity

Anyam uses the open weave of a market basket as its symbol. Use the horizontal lockup in app headers, the stacked lockup on square layouts, and the compact mark at favicon size. The logo kit includes SVG masters, one-colour and reversed artwork, browser and app icons, and the usage rules for clear space, minimum sizes, and backgrounds. [Anyam logo kit](static/brand/BRAND.md)

## Colour

| Role | Colour | Example |
| --- | --- | --- |
| Forest green | `#174A36` | Search panel, primary buttons, navigation, Anyam wordmark and weave |
| Market yellow | `#F4CA4E` | Anyam rim, search button on forest, category dividers, recorded quotes and complete totals |
| Ink | `#172E24` | Main content, exact item names and controls |
| Muted text | `#4E6357` | Units, dates and supporting labels on light surfaces |
| Canvas and paper | `#F5F7F1`, `#FFFFFF` | Page background and comparison surfaces |
| Leaf | `#E9F1E7` | Selected controls and information surfaces |
| Form border and focus | `#72877B`, `#1E684B` | Field boundaries and visible keyboard focus |
| Warning | `#6F4A14` on `#FFF3CE` | Stale observations or partial coverage |
| Error | `#922D31` on `#FBECEC` | Failed queries and retry messages |

White text on forest gives 10.15:1 contrast. Forest text on market yellow gives 6.48:1. Use forest or ink for every label on yellow. Use yellow focus on forest and a dark focus ring on light backgrounds. Set normal text to at least 4.5:1, large text to at least 3:1 and meaningful control boundaries, focus indicators and chart marks to at least 3:1. Use a quieter rule for decorative dividers. [WCAG text contrast](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) · [WCAG non-text contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html)

Give statuses and selections an accompanying label or shape. For example, a partial basket uses a subtotal label and lists its missing items. The history chart uses a solid green line, round observations, a text key, gaps for missing dates and a daily records table. Its line and key share `--chart-observed`.

## Typography and layout

Use self-hosted Work Sans Variable with system sans-serif fallbacks. Use 550 for page titles, 600 for section headings and actions, 400 for body copy, and about 650 for prices. Use tabular numerals for amounts and comparison dates. Keep main body and form text at a readable 16 px and supporting text at 12 px or above. [Work Sans licence](static/brand/Work-Sans-OFL.txt)

Build from a 4 px rhythm and reserve larger gaps for changes in task. The mobile header places brand and language above navigation. Start browse with search, location and comparison date. Put each category heading above its square item boxes, and pair boxes where there is room for two. Keep exact names wrapping at every width and group the price with its quoted unit. Single item boxes can align their quote and actions in one row on desktop. Primary controls and navigation need a 44 px touch target. [Shared stylesheet](src/app.css)

On item detail, keep the identity and reference photo together and let the store comparison lead with the actual quote date and store. On the basket page, use dividing rules for the saved list, keep comparison controls next to their results, and give complete estimates and partial subtotals separate sections. Keep the same reading order when the desktop columns stack on a phone.

## Icons and motion

Use SVG interface icons with a 24-unit viewBox and a rounded 1.75-unit stroke. Render them at 16 px alongside text or at 20 px where the control needs a stronger visual cue. Decorative icons are hidden from assistive technology, and icon-only actions get a localized accessible name. For example, the remove button is named for the item in the basket. Use the dedicated Anyam files for the brand and preserve the original retailer artwork and credits.

Give pointer and touch basket actions brief feedback with the shared duration and easing. Reveal the added check using opacity and a small settling movement. Keyboard actions update immediately. Hover effects apply to fine pointers with hover support. Reduced motion keeps the feedback and removes the settling movement. Price history stays still while shoppers read it.
