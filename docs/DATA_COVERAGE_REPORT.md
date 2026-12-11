# Data methodology

Bakul Bijak uses [PriceCatcher](https://data.gov.my/data-catalogue/pricecatcher) price
observations and the associated item and premise catalogues. Every displayed
price retains its source item code, quoted unit and observation date.

- **Current comparison** uses the latest observation on or before the selected
  Malaysian calendar date. The default freshness limit is seven calendar days.
- **Price history** shows the daily median across observed stores and the
  supporting count. A day with no observations remains a gap.
- **Basket comparison** ranks complete baskets by their recorded estimate.
  Partial estimates identify missing items and are shown separately.
- **Store coverage** reflects locations represented in the selected release.
  Nearby results depend on available coordinates and use straight-line distance.
- **Forecasting** was evaluated offline on fixed item and store panels and
  retired from the application after validation did not meet the promotion
  threshold. Recorded price history and comparisons remain available.

Observations with invalid prices, unresolved identities or conflicting keys are
quarantined during ingestion. The API’s data status reports the active release,
latest observation date and available coverage.
