# Data Sources, Reference Media, Privacy and Scope

## Official PriceCatcher attribution and independence

Bakul Bijak uses official **PriceCatcher** price observations, item lookup tables, and premise lookup tables published by **KPDN** (Ministry of Domestic Trade and Cost of Living) and **DOSM** (Department of Statistics Malaysia) via `data.gov.my` under the **Creative Commons Attribution 4.0 (CC BY 4.0)** licence. Bakul Bijak is an independent grocery comparison project, not an official government service. Its data processing, interface, and chatbot responses are independent of KPDN and DOSM.

## Not an official inflation index

Bakul Bijak is a practical grocery price-comparison tool. Its item trends, store comparisons, and basket estimates describe recorded observations from participating PriceCatcher premises and should **not** be treated as Malaysia's official inflation rate. DOSM advises using the official Consumer Price Index (CPI) for inflation measurement.

## Reference product photos and retail chain logos

Product photos in Bakul Bijak help shoppers recognise items visually, but exact source descriptions, item codes, and quoted units always remain authoritative. Illustrative photos do not verify product origin, variety, grade, size, or pack count. Reviewed retail-chain logos identify specific recorded store branches under exact premise bindings; they imply no affiliation, sponsorship, or endorsement, and unmapped branches keep a generic storefront icon. Photo and logo credits are disclosed beside their use.

## Privacy and browser storage

Bakul Bijak requires no user accounts, logins, or payment details. Saved shopping baskets (`bakul.basket.v1`) and language preferences (`bakul-language`) stay inside your own browser. Device coordinates for optional nearby filtering stay in tab memory and are never persisted or placed in URLs. Ask Bakul does not retain user chat transcripts in a database; follow-up context stays within the current page session.

## Retirement of price forecasting

Bakul Bijak previously evaluated short-horizon price forecasting models (including a LightGBM candidate compared against a last-observed-value persistence baseline) offline on fixed store panels. Both the November 2026 nationwide validation—where persistence was selected across all 17 areas and item eligibility varied widely—and the prospective shadow trial (where relative MAE improvement did not meet the promotion threshold and persistence won more individual target pairs) did not justify enabling public forecasts. Price forecasting has been **retired** from the app and its recurring offline job stopped, while historical evaluation artifacts remain archived. Bakul Bijak does not provide predicted future grocery prices.

## What Ask Bakul can and cannot answer

Ask Bakul supports two scoped tasks in English and Bahasa Melayu:
1. Explaining how Bakul Bijak works (freshness rules, missing prices, complete versus partial baskets, price history, nearby distances, sources, media credits, and retired forecasting) with verified citations to public Bakul documentation.
2. Looking up the lowest qualifying recorded price for **one exact catalogue item** in a supported Malaysian district or state, asking for clarification when grade, pack size, or location is ambiguous.

Ask Bakul does **not** predict future prices, confirm live store stock or unrecorded promotions, compute full multi-item basket comparisons (use the Basket page instead), or perform general web search.
