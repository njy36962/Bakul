# About Bakul Bijak and How to Use the App

## What Bakul Bijak is

Bakul Bijak is an independent Malaysian grocery price-comparison web app built on official **PriceCatcher** data published by KPDN and DOSM. It helps shoppers check fresh recorded grocery prices, browse items by category, compare full shopping baskets across stores in a Malaysian district or state, view 7-day and 30-day price history trends, and ask questions in English or Bahasa Melayu. Bakul Bijak is free to use and requires no account, login, or payment details.

## Navigating the app and switching language

The top navigation bar gives access to four main pages:
1. **Browse** (`/`) — search the catalogue, filter by category, and pick a Malaysian state, district, or comparison date.
2. **Basket** (`/basket`) — manage your saved shopping list (cart) and compare complete store totals and nearby stores.
3. **Ask** (`/ask`) — chat with Ask Bakul in English or Bahasa Melayu to look up recorded prices, browse categories, compare areas, or ask about how Bakul Bijak works.
4. **About data** (`/about-data`) — read data sources, freshness rules, coverage notices, and methodology details.

You can switch between **BM** (Bahasa Melayu) and **EN** (English) at any time using the **BM / EN** toggle in the top-right corner of the header. Your chosen language is saved in your browser (`bakul-language`).

## How to browse items and check store prices

On the **Browse** (`/`) page, select your state or district (and optionally an earlier comparison date), then search for an item in English or Bahasa Melayu or filter by category. Tap any item to open its detail page, where you can compare qualifying recorded store prices, inspect the 7-day or 30-day median price history chart, and check the exact source item code and quoted unit.

## How to add items to your basket (cart) and compare stores

Bakul Bijak calls your shopping cart a **Basket**. To add an item to your basket (cart):
1. Find the item on the **Browse** (`/`) page and tap **Add**, or open the item's detail page and tap **Add to basket**.
2. If you are using **Ask Bakul** (`/ask`), tap **Open full item** on a recorded price card to jump to that item's page and tap **Add to basket**.
3. Open the **Basket** (`/basket`) page from the top navigation bar (which shows your current item count badge).

On the **Basket** page you can increase, decrease, or remove items (up to 50 distinct items and up to 100 quoted units per item; `0.01` fractional steps for reviewed `1kg` items and whole counts for pack items like eggs). Choose your state or district and comparison date, optionally turn on **Nearby stores** (3 km, 5 km, or 10 km), and view **Complete store estimates**, **Stores with missing items**, and the **Item-by-item minimum**. Your basket is saved automatically in your browser (`bakul.basket.v1`).

## Using Ask Bakul

On the **Ask** (`/ask`) page, you can type naturally in English or Bahasa Melayu (even with minor typos) to:
- Check the lowest, highest, or median recorded price for a specific item in a district or state.
- List all items in a category (such as vegetables, chicken, or eggs) for a chosen area.
- Compare one item's recorded prices across multiple districts or states.
- Ask how Bakul Bijak works, how to use the Basket or Browse pages, or where the data comes from.

When an item grade, pack size, or location is ambiguous, Ask Bakul shows quick-select chips so you can pick the exact match without retyping.
