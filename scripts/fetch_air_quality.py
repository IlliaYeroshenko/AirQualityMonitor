import argparse
import asyncio
import json
import logging

from app.services.air_quality_client import AirQualityClient


def main() -> int:
    parser = argparse.ArgumentParser(description="Загрузка данных Open-Meteo")
    parser.add_argument("--station-id", type=int, help="ID одной активной станции")
    parser.add_argument("--save", action="store_true", help="Сохранить данные в БД")
    parser.add_argument("--preview", type=int, default=3, help="Число примеров записей")
    args = parser.parse_args()
    if args.preview < 0 or (args.station_id is not None and args.station_id <= 0):
        parser.error("--preview должен быть >= 0; --station-id должен быть > 0")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    # Импорт здесь позволяет показать --help даже без настроенной БД.
    from sqlalchemy.exc import SQLAlchemyError

    try:
        from app.services.station_reader import load_active_stations

        stations = load_active_stations(args.station_id)
        if not stations:
            print("Активные станции не найдены. Проверь сидер и --station-id.")
            return 1

        result = asyncio.run(AirQualityClient().fetch(stations))
        rows = result.to_records()
        saved = 0

        if args.save and rows:
            from app.services.record_writer import save_records

            for start in range(0, len(rows), 500):
                saved += save_records(rows[start:start + 500])

        print(json.dumps({
            "mode": "save" if args.save else "preview",
            "stations_requested": len(stations),
            "records_received": len(rows),
            "records_upserted": saved,
            "empty_stations": result.empty_stations,
            "errors": result.errors,
            "sample": [record.to_json() for record in result.records[:args.preview]],
        }, ensure_ascii=False, indent=2))

        # Успешные станции могут быть сохранены даже при сбое другой станции.
        return 1 if result.errors or result.empty_stations else 0
    except (SQLAlchemyError, RuntimeError, ValueError) as exc:
        logging.error("%s: %s", type(exc).__name__, exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())