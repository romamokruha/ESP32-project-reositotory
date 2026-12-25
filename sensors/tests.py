import json
from datetime import datetime, timedelta

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from .models import SensorData
from .views import LATEST_SENSOR_DATA_CACHE_KEY


class SensorDataSaveIntervalTests(TestCase):
    def setUp(self):
        cache.delete(LATEST_SENSOR_DATA_CACHE_KEY)

    def post_reading(self, temperature=22.5, humidity=50.0):
        return self.client.post(
            "/api/sensor/",
            data=json.dumps({"temperature": temperature, "humidity": humidity}),
            content_type="application/json",
        )

    def test_saves_first_reading_immediately_and_skips_readings_within_five_minutes(self):
        first_response = self.post_reading()
        second_response = self.post_reading()

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        self.assertEqual(SensorData.objects.count(), 1)

    def test_saves_a_new_reading_after_five_minutes(self):
        self.post_reading()
        SensorData.objects.update(
            created_at=timezone.now() - timedelta(minutes=5, seconds=1)
        )

        response = self.post_reading()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(SensorData.objects.count(), 2)

    def test_dashboard_shows_latest_reading_before_it_is_saved_to_database(self):
        self.post_reading()
        self.post_reading(temperature=24.7, humidity=55.0)

        response = self.client.get("/dashboard/")

        self.assertContains(response, "Температура: 24.7 °C")
        self.assertContains(response, "Вологість: 55.0 %")
        self.assertEqual(SensorData.objects.count(), 1)


class DashboardFreshnessTests(TestCase):
    def setUp(self):
        cache.delete(LATEST_SENSOR_DATA_CACHE_KEY)

    def test_dashboard_reports_error_when_no_data_has_arrived(self):
        response = self.client.get("/dashboard/")

        self.assertContains(response, "ESP32 ще не надіслав жодних даних.")
        self.assertIsNone(response.context["latest_data"])

    def test_dashboard_reports_recent_data_as_current(self):
        reading = SensorData.objects.create(temperature=22.5, humidity=50.0)
        SensorData.objects.filter(pk=reading.pk).update(
            created_at=timezone.now() - timedelta(seconds=5)
        )

        response = self.client.get("/dashboard/")

        self.assertContains(response, "Дані надходять.")
        self.assertFalse(response.context["is_data_stale"])
        self.assertEqual(response.context["latest_data"].pk, reading.pk)

    def test_dashboard_reports_error_when_data_is_stale(self):
        reading = SensorData.objects.create(temperature=22.5, humidity=50.0)
        SensorData.objects.filter(pk=reading.pk).update(
            created_at=timezone.now() - timedelta(minutes=5, seconds=1)
        )

        response = self.client.get("/dashboard/")

        self.assertContains(response, "Помилка: нові дані не надходили")
        self.assertTrue(response.context["is_data_stale"])


class DashboardChartDataTests(TestCase):
    def setUp(self):
        cache.delete(LATEST_SENSOR_DATA_CACHE_KEY)

    def test_chart_data_contains_only_readings_within_each_time_range(self):
        now = timezone.now()
        readings = [
            (22.0, now - timedelta(minutes=30)),
            (23.0, now - timedelta(hours=2)),
            (24.0, now - timedelta(hours=25)),
        ]
        for temperature, created_at in readings:
            reading = SensorData.objects.create(
                temperature=temperature,
                humidity=50.0,
            )
            SensorData.objects.filter(pk=reading.pk).update(created_at=created_at)

        response = self.client.get("/dashboard/")

        chart_data = response.context["chart_data"]
        self.assertEqual(
            [point["temperature"] for point in chart_data["1h"]],
            [22.0],
        )
        self.assertEqual(
            [point["temperature"] for point in chart_data["24h"]],
            [23.0, 22.0],
        )
        self.assertEqual(
            response.context["chart_averages"]["hour"],
            {"temperature": 22.0, "humidity": 50.0},
        )
        self.assertEqual(
            response.context["chart_averages"]["day"],
            {"temperature": 22.5, "humidity": 50.0},
        )

    def test_chart_periods_use_their_configured_sampling_intervals(self):
        now = timezone.now()
        previous_bucket = datetime.fromtimestamp(
            (int(now.timestamp() // (30 * 60)) - 4) * (30 * 60),
            tz=now.tzinfo,
        )
        readings = [
            (20.0, previous_bucket + timedelta(minutes=1)),
            (24.0, previous_bucket + timedelta(minutes=10)),
            (30.0, now - timedelta(minutes=10)),
            (40.0, now - timedelta(days=28)),
            (50.0, now - timedelta(days=31)),
        ]
        for temperature, created_at in readings:
            reading = SensorData.objects.create(
                temperature=temperature,
                humidity=50.0,
            )
            SensorData.objects.filter(pk=reading.pk).update(created_at=created_at)

        response = self.client.get("/dashboard/")

        chart_data = response.context["chart_data"]
        self.assertContains(response, 'id="chart-period"')
        self.assertEqual(response.content.count(b'<svg id="chart"'), 1)
        self.assertEqual(len(chart_data["1h"]), 1)
        self.assertEqual(len(chart_data["24h"]), 2)
        self.assertEqual(len(chart_data["30d"]), 2)
        self.assertEqual(chart_data["24h"][0]["temperature"], 22.0)
        self.assertEqual(response.context["chart_averages"]["month"]["temperature"], 28.5)
