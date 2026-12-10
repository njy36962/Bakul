# Price Comparisons and History

## Exact item codes and quoted units

Every product in Bakul Bijak is identified by its official PriceCatcher item code, source description, and quoted unit (such as `1kg`, `30 biji`, or `1 biji`). Bakul Bijak never silently substitutes one brand, grade, variety, or pack size for another. For example, standard chicken (`1kg`), super-grade chicken (`1kg`), Grade B eggs (`10 biji`), and Grade B eggs (`30 biji`) are tracked and compared separately.

## Three-day freshness rule and Malaysian comparison date

Current price comparisons use the actual Malaysian calendar date (`Asia/Kuala_Lumpur`). Only validated store observations recorded on or before the selected comparison date and within **three calendar days** inclusive enter fresh comparisons and store rankings. Observations older than three calendar days are treated as stale and excluded from current comparisons. A successful data refresh job does not guarantee newer observations exist; the recorded observation date always governs freshness.

## Missing prices and stale observations

If a store has no eligible observation within the three-day freshness window for an item, its price remains **unknown**. Bakul Bijak never replaces a missing or invalid price with `RM0`. When an entire area or release has observations older than three days, Bakul Bijak displays a stale-data notice and shows `"No recent price"` while keeping items discoverable so shoppers can inspect earlier price history.

## Recorded observations versus live shelf prices

All amounts shown in Bakul Bijak are **dated PriceCatcher observations**, not live retailer feeds. Store shelf prices, stock availability, and unrecorded in-store promotions can differ from the recorded observation date. Bakul Bijak does not confirm whether an item is currently in stock or whether a store is open at the moment you shop.

## District and whole-state comparisons

Shoppers can compare recorded prices within a single district (such as Johor Bahru or Kinta) or across an entire Malaysian state or federal territory (`All of [state]`). Whole-state comparisons include every represented district in that state within the pinned data release. District and state statistics summarise observed premises in the release, not every retailer in the area or a population-weighted market average.

## Price history medians and missing-day gaps

Each item page includes a 7-day or 30-day observed price history chart and an accessible daily records table. Each plotted point is the daily median price across whichever eligible stores were recorded that day in the selected district or state, along with the contributing store count. Days with zero observations remain visible **gaps** in the chart and are never interpolated or filled with zero. Because store coverage can vary from day to day, a daily median shift can reflect both price changes and changes in which stores reported.

## Data releases and quarantined records

Bakul Bijak publishes validated PriceCatcher snapshots as versioned, immutable data releases. Each comparison pins one `release_id` so store prices, catalogue totals, and history stay consistent. During ingestion, records with invalid or non-positive prices, unresolved item or premise identities, future observation dates, or conflicting keys are quarantined and excluded from serving results.
