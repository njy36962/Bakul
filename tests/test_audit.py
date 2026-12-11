from datetime import date

import duckdb
import pytest

from pipelines.audit import measure, prepare


@pytest.fixture
def connection():
    connection = duckdb.connect(config={"threads": 1})
    connection.execute("""
        CREATE TABLE pricecatcher (
            date DATE, premise_code BIGINT, item_code BIGINT, price DOUBLE);
        CREATE TABLE lookup_item (
            item_code BIGINT, item VARCHAR, unit VARCHAR,
            item_group VARCHAR, item_category VARCHAR);
        INSERT INTO lookup_item VALUES
            (1, 'Exact item', '1kg', 'Fresh', 'Produce'),
            (2, 'Exact item', '500g', 'Fresh', 'Produce'),
            (-1, NULL, NULL, NULL, NULL);
        CREATE TABLE lookup_premise (
            premise_code BIGINT, premise VARCHAR, address VARCHAR, premise_type VARCHAR,
            state VARCHAR, district VARCHAR);
        INSERT INTO lookup_premise VALUES
            (1, 'A', 'Address A', 'Shop', 'State', 'District'),
            (2, 'B', 'Address B', 'Shop', 'State', 'District');
    """)
    yield connection
    connection.close()


def audit(connection):
    return prepare(connection, date(2026, 10, 1), date(2026, 10, 31))


def test_exact_duplicates_collapse_and_conflicts_quarantine_entire_key(connection):
    connection.execute("""
        INSERT INTO pricecatcher VALUES
            ('2026-10-10',1,1,10), ('2026-10-10',1,1,10),
            ('2026-10-11',1,1,10), ('2026-10-11',1,1,11);
    """)
    quality = audit(connection)
    assert quality["exact_duplicate_excess"] == 1
    assert quality["conflicting_keys"] == 1
    assert quality["conflicting_rows"] == 2
    assert quality["clean_rows"] == 1
    assert connection.execute("SELECT price FROM clean").fetchall() == [(10,)]
    assert connection.execute("SELECT count(*) FROM pricecatcher").fetchone()[0] == 4


@pytest.mark.parametrize("price", [None, 0, -1, float("nan"), float("inf"), -float("inf")])
def test_invalid_prices_are_quarantined(connection, price):
    connection.execute("INSERT INTO pricecatcher VALUES ('2026-10-10',1,1,?)", [price])
    quality = audit(connection)
    assert quality["invalid_price_rows"] == 1
    assert quality["clean_rows"] == 0


def test_valid_and_null_price_conflict_does_not_publish_valid_half(connection):
    connection.execute("""
        INSERT INTO pricecatcher VALUES
            ('2026-10-10',1,1,10), ('2026-10-10',1,1,NULL);
    """)
    quality = audit(connection)
    assert quality["conflicting_rows"] == 2
    assert quality["clean_rows"] == 0


def test_unresolved_identity_and_invalid_date_are_not_fabricated(connection):
    connection.execute("""
        INSERT INTO pricecatcher VALUES
            ('2026-10-10',1,999,10), ('2026-10-10',999,1,10),
            ('2026-10-10',1,-1,10), ('2026-09-30',1,1,10), (NULL,1,1,10);
    """)
    quality = audit(connection)
    assert quality["unresolved_item_rows"] == 2
    assert quality["unresolved_premise_rows"] == 1
    assert quality["invalid_key_rows"] == 1
    assert quality["invalid_date_rows"] == 2
    assert quality["clean_rows"] == 0


def test_missing_calendar_days_and_exact_units_remain_visible(connection):
    connection.execute("""
        INSERT INTO pricecatcher VALUES
            ('2026-10-10',1,1,10), ('2026-10-10',1,2,5),
            ('2026-10-11',1,1,11);
    """)
    quality = audit(connection)
    measure(connection)
    assert quality["clean_items"] == 2
    assert connection.execute("SELECT count(*) FROM calendar").fetchone()[0] == 31
    assert connection.execute("SELECT count(*) FROM source_dates").fetchone()[0] == 2
    first = connection.execute("""
        SELECT calendar_coverage,source_day_coverage FROM series WHERE item_code=1
    """).fetchone()
    assert first == pytest.approx((2 / 31, 1.0))
    assert (
        connection.execute(
            "SELECT count(*) FROM calendar ANTI JOIN source_dates USING(date)"
        ).fetchone()[0]
        == 29
    )


def test_freshness_is_inclusive_seven_days_and_never_counts_store_twice(connection):
    connection.execute("""
        INSERT INTO pricecatcher VALUES
            ('2026-10-10',1,1,10), ('2026-10-11',1,1,11),
            ('2026-10-20',1,1,12);
    """)
    audit(connection)
    measure(connection)
    result = connection.execute("SELECT date, stores FROM fresh_daily ORDER BY date").fetchall()
    assert result == [
        (date(2026, 10, d), 1)
        for d in [10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 21, 22, 23, 24, 25, 26, 27]
    ]
    assert connection.execute("SELECT min(date) FROM fresh_daily").fetchone()[0] == date(
        2026, 10, 10
    )


def test_duplicate_lookup_key_fails_instead_of_multiplying_observations(connection):
    connection.execute("INSERT INTO lookup_item SELECT * FROM lookup_item WHERE item_code=1")
    with pytest.raises(ValueError, match="duplicate lookup keys"):
        audit(connection)


def test_unusual_positive_prices_are_flagged_without_silent_trimming(connection):
    connection.execute("""
        INSERT INTO pricecatcher VALUES
            ('2026-10-10',1,1,10), ('2026-10-11',1,1,10),
            ('2026-10-12',1,1,1000);
    """)
    quality = audit(connection)
    measure(connection)
    assert quality["invalid_price_rows"] == 0
    assert quality["clean_rows"] == 3
    assert connection.execute("""
        SELECT extreme_vs_item_median,large_store_jump FROM positive_flags
        WHERE date='2026-10-12'
    """).fetchone() == (True, True)
