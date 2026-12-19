import json
import math
from datetime import timedelta

from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .models import SensorData

DATA_STALE_AFTER_SECONDS = 15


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

    SensorData.objects.create(
        temperature=temperature,
        humidity=humidity,
    )

    return JsonResponse({"status": "success"})


def dashboard(request):
    data = SensorData.objects.order_by("-created_at")[:20]
    latest_data = SensorData.objects.order_by("-created_at").first()
    data_age_seconds = None
    is_data_stale = False

    if latest_data is not None:
        age = timezone.now() - latest_data.created_at
        data_age_seconds = max(0, int(age.total_seconds()))
        is_data_stale = age >= timedelta(seconds=DATA_STALE_AFTER_SECONDS)

    return render(
        request,
        "dashboard.html",
        {
            "data": data,
            "latest_data": latest_data,
            "data_age_seconds": data_age_seconds,
            "is_data_stale": is_data_stale,
            "stale_after_seconds": DATA_STALE_AFTER_SECONDS,
        },
    )