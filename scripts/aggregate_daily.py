import argparse
import json
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.exc import SQLAlchemyError

from app.services.rollup_service import aggregate_daily_summaries


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Неверный формат даты '{value}'. Используй YYYY-MM-DD."
        ) from exc


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Суточная агрегация показателей в daily_pollution_summaries"
    )
    parser.add_argument(
        "--date",
        type=_parse_date,
        help="Дата агрегации в формате YYYY-MM-DD (по умолчанию — вчера UTC)",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    target = (
        args.date
        if args.date is not None
        else (datetime.now(timezone.utc) - timedelta(days=1)).date()
    )

    try:
        summaries = aggregate_daily_summaries(target_date=target)
        serializable = [
            {
                key: str(val) if not isinstance(val, (int, str, type(None))) else val
                for key, val in row.items()
            }
            for row in summaries
        ]
        print(
            json.dumps(
                {
                    "summary_date": target.isoformat(),
                    "stations_aggregated": len(serializable),
                    "summaries": serializable,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    except SQLAlchemyError as exc:
        logging.error("Ошибка БД при агрегации: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())