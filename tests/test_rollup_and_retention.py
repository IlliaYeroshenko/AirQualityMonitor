from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.services.rollup_service import (
    calculate_retention_cutoff,
    determine_hazard_level,
    get_utc_day_bounds,
)
from app.services.scheduler_service import build_scheduler

THRESHOLDS = {
    "pm2_5": (Decimal("25.00"), Decimal("50.00")),
    "pm10": (Decimal("50.00"), Decimal("100.00")),
    "no2": (Decimal("100.00"), Decimal("200.00")),
    "o3": (Decimal("100.00"), Decimal("180.00")),
}


def test_hazard_level_good():
    level = determine_hazard_level(
        peak_values={
            "pm2_5": Decimal("12.00"),
            "pm10": Decimal("20.00"),
            "no2": Decimal("30.00"),
            "o3": Decimal("40.00"),
        },
        worst_aqi=15,
        thresholds=THRESHOLDS,
    )
    assert level == "good"


def test_hazard_level_moderate_by_warning_threshold():
    level = determine_hazard_level(
        peak_values={
            "pm2_5": Decimal("26.50"),
            "pm10": Decimal("30.00"),
            "no2": None,
            "o3": None,
        },
        worst_aqi=18,
        thresholds=THRESHOLDS,
    )
    assert level == "moderate"


def test_hazard_level_unhealthy_by_critical_threshold():
    level = determine_hazard_level(
        peak_values={
            "pm2_5": Decimal("55.00"),
            "pm10": Decimal("40.00"),
            "no2": None,
            "o3": None,
        },
        worst_aqi=45,
        thresholds=THRESHOLDS,
    )
    assert level == "unhealthy"


def test_hazard_level_hazardous_by_extreme_concentration_or_aqi():
    level_by_conc = determine_hazard_level(
        peak_values={"pm2_5": Decimal("80.00")},
        worst_aqi=50,
        thresholds=THRESHOLDS,
    )
    assert level_by_conc == "hazardous"

    level_by_aqi = determine_hazard_level(
        peak_values={"pm2_5": Decimal("10.00")},
        worst_aqi=105,
        thresholds=THRESHOLDS,
    )
    assert level_by_aqi == "hazardous"


def test_utc_day_bounds():
    start_dt, end_dt = get_utc_day_bounds(date(2026, 12, 2))
    assert start_dt == datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc)
    assert end_dt == datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc)


def test_retention_cutoff_and_validation():
    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    cutoff = calculate_retention_cutoff(retention_days=60, now=now)
    assert cutoff == datetime(2026, 10, 4, 12, 0, tzinfo=timezone.utc)

    with pytest.raises(ValueError):
        calculate_retention_cutoff(retention_days=0, now=now)

    with pytest.raises(ValueError):
        calculate_retention_cutoff(retention_days=60, now=now.replace(tzinfo=None))


def test_scheduler_registers_all_three_jobs():
    scheduler = build_scheduler()
    job_ids = {job.id for job in scheduler.get_jobs()}
    assert job_ids == {
        "hourly_air_quality_ingestion",
        "daily_pollution_rollup",
        "daily_retention_cleanup",
    }