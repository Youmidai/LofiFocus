FROM python:3.14.8-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/lofifocus

COPY docker/notifications/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY app/core/config.py app/core/tokens.py ./app/core/
COPY notification_service ./notification_service

RUN useradd --create-home appuser
USER appuser
EXPOSE 8001
CMD ["python", "-m", "notification_service.main"]
