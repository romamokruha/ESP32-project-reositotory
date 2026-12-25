import json
from datetime import datetime, timedelta

from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .maintenance import cleanup_sensor_data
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


class SensorDataCleanupTests(TestCase):
    def test_dashboard_offers_a_protected_force_cleanup_form(self):
        response = self.client.get(reverse("dashboard"))

        self.assertContains(response, "Очистити старі дані")
        self.assertContains(response, 'action="/cleanup/"')
        self.assertContains(response, 'name="csrfmiddlewaretoken"')

    def test_force_cleanup_requires_post_and_csrf(self):
        self.assertEqual(
            self.client.get(reverse("force_cleanup")).status_code,
            405,
        )

        expired_reading = SensorData.objects.create(
            temperature=18.0,
            humidity=30.0,
        )
        SensorData.objects.filter(pk=expired_reading.pk).update(
            created_at=timezone.now() - timedelta(days=31)
        )
        csrf_client = Client(enforce_csrf_checks=True)
        self.assertEqual(
            csrf_client.post(reverse("force_cleanup")).status_code,
            403,
        )

        dashboard_response = csrf_client.get(reverse("dashboard"))
        csrf_token = dashboard_response.cookies["csrftoken"].value
        response = csrf_client.post(
            reverse("force_cleanup"),
            HTTP_X_CSRFTOKEN=csrf_token,
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Примусове очищення виконано.")
        self.assertContains(response, "видалено старих записів: 1")
        self.assertFalse(SensorData.objects.filter(pk=expired_reading.pk).exists())

    def test_cleanup_compacts_old_readings_and_deletes_data_older_than_30_days(self):
        now = timezone.now()
        old_bucket = (
            int(now.timestamp() // (12 * 60 * 60)) - 4
        ) * (12 * 60 * 60)
        old_times = [
            datetime.fromtimestamp(old_bucket + 60 * 60, tz=now.tzinfo),
            datetime.fromtimestamp(old_bucket + 5 * 60 * 60, tz=now.tzinfo),
        ]
        old_readings = [
            SensorData.objects.create(
                temperature=20.0,
                humidity=40.0,
                sample_count=3,
            ),
            SensorData.objects.create(
                temperature=26.0,
                humidity=60.0,
            ),
        ]
        SensorData.objects.filter(pk=old_readings[0].pk).update(
            created_at=old_times[0]
        )
        SensorData.objects.filter(pk=old_readings[1].pk).update(
            created_at=old_times[1]
        )
        recent_reading = SensorData.objects.create(
            temperature=22.0,
            humidity=50.0,
        )
        SensorData.objects.filter(pk=recent_reading.pk).update(
            created_at=now - timedelta(hours=1)
        )
        expired_reading = SensorData.objects.create(
            temperature=18.0,
            humidity=30.0,
        )
        SensorData.objects.filter(pk=expired_reading.pk).update(
            created_at=now - timedelta(days=30, seconds=1)
        )

        result = cleanup_sensor_data(now=now)

        compacted_reading = SensorData.objects.get(pk=old_readings[0].pk)
        self.assertEqual(result, {"expired": 1, "compacted": 1, "buckets": 1})
        self.assertEqual(compacted_reading.sample_count, 4)
        self.assertEqual(compacted_reading.temperature, 21.5)
        self.assertEqual(compacted_reading.humidity, 45.0)
        self.assertEqual(
            compacted_reading.created_at,
            datetime.fromtimestamp(
                (old_times[0].timestamp() * 3 + old_times[1].timestamp()) / 4,
                tz=now.tzinfo,
            ),
        )
        self.assertEqual(SensorData.objects.get(pk=recent_reading.pk).sample_count, 1)
        self.assertFalse(SensorData.objects.filter(pk=expired_reading.pk).exists())

        cleanup_sensor_data(now=now + timedelta(hours=1))

        compacted_reading.refresh_from_db()
        self.assertEqual(compacted_reading.sample_count, 4)
        self.assertEqual(compacted_reading.temperature, 21.5)
        self.assertEqual(SensorData.objects.count(), 2)

        response = self.client.get("/dashboard/")

        self.assertEqual(
            response.context["chart_data"]["30d"][0]["temperature"],
            21.5,
        )
        self.assertEqual(
            response.context["chart_averages"]["month"]["temperature"],
            21.6,
        )
