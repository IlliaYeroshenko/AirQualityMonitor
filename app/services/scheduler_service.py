import asyncio
import logging

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from app.services.air_quality_client import AirQualityClient
from app.services.record_writer import save_records
from app.services.rollup_service import (
    aggregate_daily_summaries,
    cleanup_old_records,
)
from app.services.station_reader import load_active_stations

logger = logging.getLogger(__name__)


def run_hourly_ingestion() -> dict:
    """(от бывшей Роли 3)"""
    stations = load_active_stations()
    if not stations:
        logger.warning("Планировщик: активные станции не найдены.")
        return {"stations": 0, "upserted": 0, "errors": {}}

    result = asyncio.run(AirQualityClient().fetch(stations))
    rows = result.to_records()
    upserted = 0
    for start in range(0, len(rows), 500):
        upserted += save_records(rows[start : start + 500])

    logger.info(
        "Ежечасный сбор завершён: станций=%s, сохранено=%s, ошибок=%s",
        len(stations),
        upserted,
        len(result.errors),
    )
    return {
        "stations": len(stations),
        "upserted": upserted,
        "errors": result.errors,
    }


def run_daily_rollup() -> int:
    summaries = aggregate_daily_summaries()
    logger.info("Суточная агрегация завершена: обработано станций=%s", len(summaries))
    return len(summaries)


def run_daily_retention(retention_days: int = 60) -> int:
    deleted = cleanup_old_records(retention_days=retention_days)
    logger.info(
        "Очистка устаревших данных (>%s дн.) завершена: удалено строк=%s",
        retention_days,
        deleted,
    )
    return deleted


def build_scheduler() -> BlockingScheduler:
    scheduler = BlockingScheduler(timezone="UTC")

    scheduler.add_job(
        run_hourly_ingestion,
        trigger=CronTrigger(minute=5, timezone="UTC"),
        id="hourly_air_quality_ingestion",
        name="Ежечасный сбор показателей Open-Meteo",
        replace_existing=True,
        max_instances=1,
    )

    scheduler.add_job(
        run_daily_rollup,
        trigger=CronTrigger(hour=0, minute=15, timezone="UTC"),
        id="daily_pollution_rollup",
        name="Ежедневная агрегация в daily_pollution_summaries",
        replace_existing=True,
        max_instances=1,
    )

    scheduler.add_job(
        run_daily_retention,
        trigger=CronTrigger(hour=0, minute=30, timezone="UTC"),
        id="daily_retention_cleanup",
        name="Очистка air_quality_records старше 60 дней",
        replace_existing=True,
        max_instances=1,
    )

    return scheduler