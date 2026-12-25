from collections import defaultdict
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from .models import SensorData

RAW_RETENTION = timedelta(hours=24)
TOTAL_RETENTION = timedelta(days=30)
AGGREGATION_INTERVAL = timedelta(hours=12)


@transaction.atomic
def cleanup_sensor_data(now=None):
    now = now or timezone.now()
    aggregation_cutoff = now - RAW_RETENTION
    retention_cutoff = now - TOTAL_RETENTION

    expired_count, _ = SensorData.objects.filter(
        created_at__lt=retention_cutoff,
    ).delete()
    eligible_readings = list(
        SensorData.objects.filter(
            created_at__gte=retention_cutoff,
            created_at__lt=aggregation_cutoff,
        ).order_by("created_at", "pk")
    )

    interval_seconds = AGGREGATION_INTERVAL.total_seconds()
    buckets = defaultdict(list)
    for reading in eligible_readings:
        bucket = int(reading.created_at.timestamp() // interval_seconds)
        buckets[bucket].append(reading)

    rows_to_update = []
    ids_to_delete = []
    for readings in buckets.values():
        if len(readings) < 2:
            continue

        sample_count = sum(reading.sample_count for reading in readings)
        timestamp = sum(
            reading.created_at.timestamp() * reading.sample_count
            for reading in readings
        ) / sample_count
        keeper = readings[0]
        keeper.created_at = datetime.fromtimestamp(
            timestamp,
            tz=keeper.created_at.tzinfo,
        )
        keeper.temperature = sum(
            reading.temperature * reading.sample_count for reading in readings
        ) / sample_count
        keeper.humidity = sum(
            reading.humidity * reading.sample_count for reading in readings
        ) / sample_count
        keeper.sample_count = sample_count
        rows_to_update.append(keeper)
        ids_to_delete.extend(reading.pk for reading in readings[1:])

    if rows_to_update:
        SensorData.objects.bulk_update(
            rows_to_update,
            ("created_at", "temperature", "humidity", "sample_count"),
        )
    if ids_to_delete:
        SensorData.objects.filter(pk__in=ids_to_delete).delete()

    return {
        "expired": expired_count,
        "compacted": len(ids_to_delete),
        "buckets": len(rows_to_update),
    }
