import json
import math
from datetime import datetime, timedelta

from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .models import SensorData

DATA_SAVE_INTERVAL = timedelta(minutes=5)
LATEST_SENSOR_DATA_CACHE_KEY = "sensors:latest_data"


@csrf_exempt
def receive_data(request):
    if request.method != "POST":
        return JsonResponse(
            {"error": "POST required"},
            status=405,
            headers={"Allow": "POST"},
        )

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    if not isinstance(data, dict):
        return JsonResponse({"error": "JSON object required"}, status=400)

    try:
        temperature = float(data["temperature"])
        humidity = float(data["humidity"])
    except (KeyError, TypeError, ValueError):
        return JsonResponse(
            {"error": "temperature and humidity must be numbers"},
            status=400,
        )

    if not math.isfinite(temperature) or not math.isfinite(humidity):
        return JsonResponse(
            {"error": "temperature and humidity must be finite numbers"},
            status=400,
        )

    received_at = timezone.now()
    cache.set(
        LATEST_SENSOR_DATA_CACHE_KEY,
        {
            "temperature": temperature,
            "humidity": humidity,
            "created_at": received_at,
        },
        timeout=None,
    )

    latest_data = SensorData.objects.order_by("-created_at").first()
    if (
        latest_data is None
        or received_at - latest_data.created_at >= DATA_SAVE_INTERVAL
    ):
        SensorData.objects.create(
            temperature=temperature,
            humidity=humidity,
        )

    return JsonResponse({"status": "success"})


def average_readings(points):
    if not points:
        return None

    reading_count = len(points)
    return {
        "temperature": sum(point["temperature"] for point in points) / reading_count,
        "humidity": sum(point["humidity"] for point in points) / reading_count,
    }


def bucket_readings(points, interval):
    interval_seconds = interval.total_seconds()
    buckets = {}
    for point in points:
        bucket = int(point["created_at"].timestamp() // interval_seconds)
        buckets.setdefault(bucket, []).append(point)

    aggregated_points = []
    for bucket in sorted(buckets):
        readings = buckets[bucket]
        reading_count = len(readings)
        timestamp = sum(
            point["created_at"].timestamp() for point in readings
        ) / reading_count
        aggregated_points.append(
            {
                "created_at": datetime.fromtimestamp(
                    timestamp,
                    tz=readings[0]["created_at"].tzinfo,
                ),
                "temperature": sum(
                    point["temperature"] for point in readings
                ) / reading_count,
                "humidity": sum(
                    point["humidity"] for point in readings
                ) / reading_count,
            }
        )

    return aggregated_points


def dashboard(request):
    data = SensorData.objects.order_by("-created_at")[:20]
    latest_data = cache.get(LATEST_SENSOR_DATA_CACHE_KEY)
    if latest_data is None:
        latest_data = SensorData.objects.order_by("-created_at").first()

    now = timezone.now()
    cutoffs = {
        "1h": now - timedelta(hours=1),
        "24h": now - timedelta(hours=24),
        "30d": now - timedelta(days=30),
    }
    intervals = {
        "1h": timedelta(minutes=5),
        "24h": timedelta(minutes=30),
        "30d": timedelta(hours=12),
    }
    readings = list(
        SensorData.objects.filter(
            created_at__gte=cutoffs["30d"],
        ).order_by("created_at")
    )
    points = [
        {
            "created_at": reading.created_at,
            "temperature": reading.temperature,
            "humidity": reading.humidity,
        }
        for reading in readings
    ]

    if isinstance(latest_data, dict):
        live_point = {
            "created_at": latest_data["created_at"],
            "temperature": latest_data["temperature"],
            "humidity": latest_data["humidity"],
        }
        latest_saved_at = readings[-1] if readings else None
        if (
            live_point["created_at"] >= cutoffs["30d"]
            and (
                latest_saved_at is None
                or live_point["created_at"] > latest_saved_at.created_at
            )
        ):
            points.append(live_point)

    chart_data = {}
    chart_averages = {}
    average_keys = {"1h": "hour", "24h": "day", "30d": "month"}
    for period, cutoff in cutoffs.items():
        period_points = [
            point for point in points if point["created_at"] >= cutoff
        ]
        chart_data[period] = bucket_readings(
            period_points,
            intervals[period],
        )
        chart_averages[average_keys[period]] = average_readings(period_points)

    data_age_seconds = None
    is_data_stale = False

    if latest_data is not None:
        latest_created_at = (
            latest_data["created_at"]
            if isinstance(latest_data, dict)
            else latest_data.created_at
        )
        age = timezone.now() - latest_created_at
        data_age_seconds = max(0, int(age.total_seconds()))
        is_data_stale = age >= DATA_SAVE_INTERVAL

    return render(
        request,
        "dashboard.html",
        {
            "data": data,
            "latest_data": latest_data,
            "data_age_seconds": data_age_seconds,
            "is_data_stale": is_data_stale,
            "stale_after_seconds": int(DATA_SAVE_INTERVAL.total_seconds()),
            "chart_data": chart_data,
            "chart_averages": chart_averages,
        },
    )