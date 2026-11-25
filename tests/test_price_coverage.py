from datetime import date

import duckdb

from pipelines.price_coverage import reconcile


def test_reconciliation_keeps_source_gaps_separate_from_publication_differences(tmp_path):
    with duckdb.connect() as c:
        c.execute("""
            CREATE TABLE pricecatcher AS
            SELECT DATE '2026-11-24' date, n premise_code, 1 item_code, 10.0 price
            FROM range(1,6) t(n);
            CREATE TABLE official AS
            SELECT date,premise_code,item_code,price+(premise_code=1)::INT price
            FROM pricecatcher WHERE premise_code<>3
            UNION ALL SELECT DATE '2026-11-24', 6, 1, 10.0;
            CREATE TABLE clean AS SELECT * FROM pricecatcher WHERE premise_code<>5;
            CREATE TABLE coverage AS SELECT premise_code,item_code FROM clean
            WHERE premise_code IN (1,2,3);
            CREATE TABLE decisions AS
            SELECT *, 'fractional_sen_price' quarantine_reason FROM clean WHERE premise_code=3;
            CREATE TABLE published_observations AS
            SELECT *, 'test-hash' snapshot_sha256, 'district' district_id
            FROM clean WHERE premise_code IN (1,2);
            CREATE TABLE rejected AS
            SELECT *, true invalid_price, false invalid_key, false invalid_date,
                false unresolved_item, false unresolved_premise, false conflicting_key
            FROM pricecatcher WHERE premise_code=5;
            CREATE TABLE lookup_item AS SELECT 1 item_code,'Exact item' item,'1kg' unit;
            CREATE TABLE lookup_premise AS
            SELECT premise_code,'State' state,'District' district,'Shop' premise,
                'Retail' premise_type
            FROM pricecatcher;
        """)
        c.execute(
            "COPY published_observations TO ? (FORMAT PARQUET)",
            [str(tmp_path / "published_observations.parquet")],
        )
        serving = tmp_path / "serving.csv"
        serving.write_text(
            "date,premise_code,item_code,price,snapshot_sha256\n2026-11-24,1,1,10.00,test-hash\n",
            encoding="utf-8",
        )
        reconcile(c, date(2026, 10, 26), date(2026, 11, 24), tmp_path, serving)
        assert c.execute("""
            SELECT premise_code,disposition,
                pinned_prices IS DISTINCT FROM source_prices,artifact_diff,serving_diff
            FROM ledger ORDER BY premise_code
        """).fetchall() == [
            (1, "served", True, False, False),
            (2, "unexplained_publication_difference", False, False, True),
            (3, "fractional_sen_price", True, False, False),
            (4, "out_of_scope_premise", False, False, False),
            (5, "source_validation:invalid_price", False, False, False),
            (6, "new_source_key", True, False, False),
        ]
