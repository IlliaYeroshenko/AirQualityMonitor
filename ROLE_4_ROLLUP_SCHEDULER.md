# Роль 4: Агрегация суточных данных, очистка и планировщик

Модуль выполняет три задачи:
1. Ежечасный автоматический сбор и сохранение замеров Open-Meteo (обязанность бывшей Роли 3).
2. Ежедневную агрегацию почасовых данных из `air_quality_records` в `daily_pollution_summaries`.
3. Очистку почасовых записей старше 60 дней (Retention Policy).

## Команды запуска

Из корня проекта при активном `.venv`:

```bash
# 1. Запустить автотесты Роли 4
python -m pytest -q tests/test_rollup_and_retention.py

# 2. Ручной запуск суточной агрегации (по умолчанию — за вчерашние сутки UTC)
python -m scripts.aggregate_daily
python -m scripts.aggregate_daily --date 2026-12-02

# 3. Ручной запуск очистки данных старше 60 дней
python -m scripts.cleanup_old_records --dry-run
python -m scripts.cleanup_old_records --days 60

# 4. Запуск фонового планировщика (с немедленным тестовым прогоном или без)
python -m scripts.run_scheduler --run-now
python -m scripts.run_scheduler