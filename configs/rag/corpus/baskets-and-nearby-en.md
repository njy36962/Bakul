# Shopping Baskets and Nearby Stores

## Browser-saved shopping baskets

Bakul Bijak lets shoppers save a shopping list directly in their browser (`bakul.basket.v1`) without creating an account. Only the item code, exact source name, quoted unit, and chosen quantity are saved locally. Prices are never stored in browser storage; fresh recorded prices are fetched from the API each time you run a comparison. If browser storage is blocked or unavailable, you can still build and compare a basket in memory for the current visit.

## Basket quantities and sen rounding

A basket can hold up to **50 distinct items**, with a maximum quantity of **100 quoted units** per item. Reviewed `1kg` fresh items accept fractional quantities in steps of `0.01` (from `0.01` to `100`), whereas whole-pack items such as eggs quoted per `30 biji` allow whole counts only (steps of `1`, from `1` to `100`). Each line total is calculated with exact decimal arithmetic and rounded to the nearest sen (`ROUND_HALF_UP`) before lines are summed into a store total.

## Complete store estimates versus partial subtotals

Only stores that have an eligible fresh price for **every requested item** enter the **Complete store estimates** ranking, ordered by lowest full basket total. Stores missing one or more items are listed separately under **Stores with missing items**, ordered by item coverage count. Partial stores show a clearly labelled **Subtotal** and list their missing items; their subtotals cannot be compared directly with complete basket totals because missing prices remain unknown, never `RM0`.

## Item-by-item theoretical minimum

Below the single-store estimates, Bakul Bijak shows an **Item-by-item minimum** that combines the lowest eligible recorded price for each item across different stores. This figure is a theoretical lower bound only. It excludes travel time, fuel, tolls, delivery charges, unrecorded promotions, and stock availability, and it is not a recommended shopping route.

## Nearby store filtering and straight-line distance

On the Basket page, shoppers can optionally enable **Nearby stores** to filter comparisons within **3 km, 5 km, or 10 km** inside the selected district or state. You can use your device location (kept in browser memory for the current tab only and never saved in your basket or URL) or choose a reviewed starting store. Distances are calculated as unrounded **straight-line (great-circle) estimates**, not driving distance or travel time.

## Verified versus estimated store locations and directions

Store coordinates are maintained separately from price releases and guarded by exact premise code, name, address, and district. Stores with **verified** building or entrance coordinates support explicit Google Maps and Waze handoff links for today's comparison against the active release. Some stores have **estimated** address-derived locations, which are clearly labelled and can affect whether a store falls inside a radius. Stores without usable coordinates are excluded from nearby filtering and counted transparently in the coverage notice. Historical date comparisons keep distances but disable navigation handoff.
