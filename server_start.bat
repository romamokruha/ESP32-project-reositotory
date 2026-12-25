@echo off
cd /d "D:\VSProjects\ESP32_Project"
".venv\Scripts\python.exe" manage.py runserver 0.0.0.0:8000 --noreload