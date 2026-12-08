"""Unit tests for the pure transform functions."""

from datetime import date

import pytest

import transform


def make_row(**overrides):
    """Return a valid daily row, with overrides for the fields under test."""
    row = {
        "city": "Nairobi",
        "weather_date": date(2026, 1, 1),
        "temp_max": 25.0,
        "temp_min": 15.0,
        "precipitation": 0.0,
        "rain": 0.0,
        "wind_max": 10.0,
    }
    row.update(overrides)
    return row


@pytest.mark.parametrize(
    ("series", "index", "expected"),
    [
        ([1, 2], 0, 1.0),
        (["3.5"], 0, 3.5),
        ([None], 0, None),
        ([], 0, None),
        (None, 0, None),
        (["bad"], 0, None),
        ([1], 5, None),
    ],
)
def test_value_reads_or_rejects(series, index, expected):
    assert transform._value(series, index) == expected


def test_reshape_zips_parallel_lists():
    daily = {
        "time": ["2026-01-01", "2026-01-02"],
        "temperature_2m_max": ["21.3", "22.1"],
        "temperature_2m_min": ["10.1", "11.0"],
        "precipitation_sum": ["0.0", "1.5"],
        "rain_sum": ["0.0", "0.0"],
        "wind_speed_10m_max": ["11.1", "12.0"],
    }

    rows = transform.reshape(daily, "Nairobi")

    assert len(rows) == 2
    assert rows[0] == {
        "city": "Nairobi",
        "weather_date": date(2026, 1, 1),
        "temp_max": 21.3,
        "temp_min": 10.1,
        "precipitation": 0.0,
        "rain": 0.0,
        "wind_max": 11.1,
    }
    assert rows[1]["weather_date"] == date(2026, 1, 2)
    assert rows[1]["precipitation"] == 1.5


def test_reshape_returns_empty_without_time():
    assert transform.reshape(None, "Nairobi") == []
    assert transform.reshape({}, "Nairobi") == []


def test_reshape_missing_measure_becomes_none():
    rows = transform.reshape({"time": ["2026-01-01"]}, "Nairobi")

    assert rows[0]["temp_max"] is None
    assert rows[0]["precipitation"] is None
    assert rows[0]["wind_max"] is None


def test_reshape_short_series_leaves_missing_values_none():
    rows = transform.reshape(
        {"time": ["2026-01-01", "2026-01-02"], "temperature_2m_max": ["21.3"]},
        "Nairobi",
    )

    assert rows[1]["temp_max"] is None


def test_reshape_non_numeric_value_becomes_none():
    rows = transform.reshape(
        {"time": ["2026-01-01"], "temperature_2m_max": ["warm"]},
        "Nairobi",
    )

    assert rows[0]["temp_max"] is None


def test_validate_accepts_clean_rows():
    row = make_row()

    accepted, rejected = transform.validate([row])

    assert accepted == [row]
    assert rejected == []


def test_validate_rejects_missing_required_value():
    accepted, rejected = transform.validate([make_row(temp_max=None)])

    assert accepted == []
    assert rejected[0]["reason"] == transform.MISSING_VALUE


def test_validate_rejects_date_after_cutoff():
    row = make_row(weather_date=date(2026, 1, 2))

    accepted, rejected = transform.validate([row], max_date=date(2026, 1, 1))

    assert accepted == []
    assert rejected[0]["reason"] == transform.FUTURE_DATE


def test_validate_rejects_max_below_min():
    accepted, rejected = transform.validate([make_row(temp_max=10.0, temp_min=20.0)])

    assert accepted == []
    assert rejected[0]["reason"] == transform.MAX_BELOW_MIN


def test_validate_rejects_temperature_out_of_range():
    accepted, rejected = transform.validate([make_row(temp_max=51.0)])

    assert accepted == []
    assert rejected[0]["reason"] == transform.TEMP_OUT_OF_RANGE


@pytest.mark.parametrize("field", ["precipitation", "rain"])
def test_validate_rejects_negative_measures(field):
    accepted, rejected = transform.validate([make_row(**{field: -0.1})])

    assert accepted == []
    assert rejected[0]["reason"] == transform.NEGATIVE_PRECIPITATION


def test_validate_rejects_duplicate_town_date():
    first = make_row()
    second = make_row(temp_max=26.0)

    accepted, rejected = transform.validate([first, second])

    assert accepted == [first]
    assert rejected == [
        {
            "city": "Nairobi",
            "weather_date": date(2026, 1, 1),
            "reason": transform.DUPLICATE,
        }
    ]


def test_validate_allows_a_duplicate_after_a_rejected_row():
    rejected_first = make_row(temp_max=None)
    valid_second = make_row(temp_max=26.0)

    accepted, rejected = transform.validate([rejected_first, valid_second])

    assert accepted == [valid_second]
    assert [row["reason"] for row in rejected] == [transform.MISSING_VALUE]


def test_validate_honours_a_seen_set():
    row = make_row()

    accepted, rejected = transform.validate(
        [row],
        seen={("Nairobi", date(2026, 1, 1))},
    )

    assert accepted == []
    assert rejected[0]["reason"] == transform.DUPLICATE


def test_validate_checks_missing_values_before_the_date():
    row = make_row(weather_date=date(2026, 1, 2), temp_max=None)

    _, rejected = transform.validate([row], max_date=date(2026, 1, 1))

    assert rejected[0]["reason"] == transform.MISSING_VALUE


def test_derive_rounds_measures_and_adds_derived_fields():
    row = make_row(
        temp_max=21.26,
        temp_min=10.14,
        precipitation=0.96,
        rain=0.04,
        wind_max=11.111,
    )

    result = transform.derive(row)

    assert result["temp_max"] == 21.3
    assert result["temp_min"] == 10.1
    assert result["precipitation"] == 1.0
    assert result["rain"] == 0.0
    assert result["wind_max"] == 11.1
    assert result["temp_avg"] == 15.7
    assert result["is_rainy_day"] is True


def test_derive_uses_rounded_values_for_the_average():
    result = transform.derive(make_row(temp_max=21.24, temp_min=10.14))

    # The unrounded average would be 15.7. The rounded inputs give 15.6.
    assert result["temp_avg"] == 15.6


def test_derive_sets_rainy_day_only_at_or_above_threshold():
    assert transform.derive(make_row(precipitation=1.0))["is_rainy_day"] is True
    assert transform.derive(make_row(precipitation=0.9))["is_rainy_day"] is False


def test_derive_does_not_mutate_the_input():
    row = make_row(temp_max=21.26)

    transform.derive(row)

    assert row["temp_max"] == 21.26
    assert "temp_avg" not in row


def test_build_dim_date_sorts_and_deduplicates_days():
    rows = transform.build_dim_date(
        [date(2026, 1, 3), date(2026, 1, 1), date(2026, 1, 3)]
    )

    assert [row["weather_date"] for row in rows] == [date(2026, 1, 1), date(2026, 1, 3)]
    assert rows[0]["day_of_week"] == "Thursday"
    assert rows[0]["is_weekend"] is False
    assert rows[0]["month_name"] == "January"
    assert rows[0]["season"] == "Dry"
    assert rows[1]["day_of_week"] == "Saturday"
    assert rows[1]["is_weekend"] is True


def test_build_dim_date_maps_seasons():
    rows = transform.build_dim_date(
        [date(2026, 4, 15), date(2026, 11, 15), date(2026, 1, 15)]
    )
    seasons = {row["weather_date"]: row["season"] for row in rows}

    assert seasons[date(2026, 4, 15)] == "Long rains"
    assert seasons[date(2026, 11, 15)] == "Short rains"
    assert seasons[date(2026, 1, 15)] == "Dry"


def test_build_dim_date_returns_empty_for_no_days():
    assert transform.build_dim_date([]) == []