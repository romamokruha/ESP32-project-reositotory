import json
import math
from datetime import timedelta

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


def dashboard(request):
    data = SensorData.objects.order_by("-created_at")[:20]
    latest_data = cache.get(LATEST_SENSOR_DATA_CACHE_KEY)
    if latest_data is None:
        latest_data = SensorData.objects.order_by("-created_at").first()

    now = timezone.now()
    one_hour_ago = now - timedelta(hours=1)
    one_day_ago = now - timedelta(hours=24)
    chart_data = {"1h": [], "24h": []}
    readings = SensorData.objects.filter(
        created_at__gte=one_day_ago,
    ).order_by("created_at")
    for reading in readings:
        point = {
            "created_at": reading.created_at,
            "temperature": reading.temperature,
            "humidity": reading.humidity,
        }
        chart_data["24h"].append(point)
        if reading.created_at >= one_hour_ago:
            chart_data["1h"].append(point)

    if isinstance(latest_data, dict):
        live_point = {
            "created_at": latest_data["created_at"],
            "temperature": latest_data["temperature"],
            "humidity": latest_data["humidity"],
        }
        latest_saved_at = readings.last()
        if (
            live_point["created_at"] >= one_day_ago
            and (
                latest_saved_at is None
                or live_point["created_at"] > latest_saved_at.created_at
            )
        ):
            chart_data["24h"].append(live_point)
            if live_point["created_at"] >= one_hour_ago:
                chart_data["1h"].append(live_point)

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
        },
    )