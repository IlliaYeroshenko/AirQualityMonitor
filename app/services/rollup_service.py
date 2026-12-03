from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.air_quality import AirQualityRecord
from app.models.daily_summary import DailyPollutionSummary
from app.models.threshold import ThresholdStandard

HAZARD_ORDER = {
    "good": 0,
    "moderate": 1,
    "unhealthy": 2,
    "hazardous": 3,
}


def _round_metric(value: Decimal | float | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _escalate(current: str, candidate: str) -> str:
    return candidate if HAZARD_ORDER[candidate] > HAZARD_ORDER[current] else current


def determine_hazard_level(
    peak_values: dict[str, Decimal | None],
    worst_aqi: int | None,
    thresholds: dict[str, tuple[Decimal, Decimal]],
) -> str:
    level = "good"

    for pollutant, (warning_thr, critical_thr) in thresholds.items():
        measured = peak_values.get(pollutant)
        if measured is None:
            continue

        if measured >= critical_thr * Decimal("1.5"):
            level = _escalate(level, "hazardous")
        elif measured >= critical_thr:
            level = _escalate(level, "unhealthy")
        elif measured >= warning_thr:
            level = _escalate(level, "moderate")

    if worst_aqi is not None:
        if worst_aqi >= 100:
            level = _escalate(level, "hazardous")
        elif worst_aqi >= 60:
            level = _escalate(level, "unhealthy")
        elif worst_aqi >= 20:
            level = _escalate(level, "moderate")

    return level


def get_utc_day_bounds(target_date: date) -> tuple[datetime, datetime]:
    start_dt = datetime.combine(target_date, time.min, tzinfo=timezone.utc)
    end_dt = start_dt + timedelta(days=1)
    return start_dt, end_dt


def _load_thresholds(session: Session) -> dict[str, tuple[Decimal, Decimal]]:
    rows = session.scalars(select(ThresholdStandard)).all()
    return {
        row.pollutant: (row.warning_threshold, row.critical_threshold)
        for row in rows
    }


def aggregate_daily_summaries(
    target_date: date | None = None,
    session: Session | None = None,
) -> list[dict]:
    if target_date is None:
        target_date = (datetime.now(timezone.utc) - timedelta(days=1)).date()

    start_dt, end_dt = get_utc_day_bounds(target_date)
    owns_session = session is None
    db = session if session is not None else SessionLocal()

    try:
        thresholds = _load_thresholds(db)

        agg_query = (
            select(
                AirQualityRecord.station_id.label("station_id"),
                func.avg(AirQualityRecord.pm2_5).label("avg_pm2_5"),
                func.max(AirQualityRecord.pm2_5).label("max_pm2_5"),
                func.avg(AirQualityRecord.pm10).label("avg_pm10"),
                func.max(AirQualityRecord.pm10).label("max_pm10"),
                func.max(AirQualityRecord.no2).label("max_no2"),
                func.max(AirQualityRecord.o3).label("max_o3"),
                func.max(AirQualityRecord.aqi).label("worst_aqi"),
            )
            .where(
                AirQualityRecord.recorded_at >= start_dt,
                AirQualityRecord.recorded_at < end_dt,
            )
            .group_by(AirQualityRecord.station_id)
            .order_by(AirQualityRecord.station_id)
        )

        grouped_rows = db.execute(agg_query).mappings().all()
        if not grouped_rows:
            return []

        summaries_to_upsert = []
        for row in grouped_rows:
            max_pm2_5 = _round_metric(row["max_pm2_5"])
            max_pm10 = _round_metric(row["max_pm10"])
            max_no2 = _round_metric(row["max_no2"])
            max_o3 = _round_metric(row["max_o3"])
            worst_aqi = int(row["worst_aqi"]) if row["worst_aqi"] is not None else None

            hazard = determine_hazard_level(
                peak_values={
                    "pm2_5": max_pm2_5,
                    "pm10": max_pm10,
                    "no2": max_no2,
                    "o3": max_o3,
                },
                worst_aqi=worst_aqi,
                thresholds=thresholds,
            )

            summaries_to_upsert.append(
                {
                    "station_id": row["station_id"],
                    "summary_date": target_date,
                    "avg_pm2_5": _round_metric(row["avg_pm2_5"]),
                    "max_pm2_5": max_pm2_5,
                    "avg_pm10": _round_metric(row["avg_pm10"]),
                    "max_pm10": max_pm10,
                    "worst_aqi": worst_aqi,
                    "hazard_level": hazard,
                }
            )

        stmt = insert(DailyPollutionSummary).values(summaries_to_upsert)
        upsert_stmt = stmt.on_conflict_do_update(
            index_elements=["station_id", "summary_date"],
            set_={
                "avg_pm2_5": stmt.excluded.avg_pm2_5,
                "max_pm2_5": stmt.excluded.max_pm2_5,
                "avg_pm10": stmt.excluded.avg_pm10,
                "max_pm10": stmt.excluded.max_pm10,
                "worst_aqi": stmt.excluded.worst_aqi,
                "hazard_level": stmt.excluded.hazard_level,
                "updated_at": func.now(),
            },
        )

        db.execute(upsert_stmt)
        if owns_session:
            db.commit()

        return summaries_to_upsert
    finally:
        if owns_session:
            db.close()


def calculate_retention_cutoff(
    retention_days: int = 60,
    now: datetime | None = None,
) -> datetime:
    if retention_days < 1:
        raise ValueError("retention_days должен быть >= 1")
    current = now if now is not None else datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now должен содержать часовой пояс")
    return current.astimezone(timezone.utc) - timedelta(days=retention_days)


def cleanup_old_records(
    retention_days: int = 60,
    now: datetime | None = None,
    dry_run: bool = False,
    session: Session | None = None,
) -> int:
    cutoff = calculate_retention_cutoff(retention_days=retention_days, now=now)
    owns_session = session is None
    db = session if session is not None else SessionLocal()

    try:
        if dry_run:
            count_stmt = (
                select(func.count())
                .select_from(AirQualityRecord)
                .where(AirQualityRecord.recorded_at < cutoff)
            )
            return int(db.scalar(count_stmt) or 0)

        del_stmt = delete(AirQualityRecord).where(
            AirQualityRecord.recorded_at < cutoff
        )
        result = db.execute(del_stmt)
        if owns_session:
            db.commit()
        return int(result.rowcount or 0)
    finally:
        if owns_session:
            db.close()