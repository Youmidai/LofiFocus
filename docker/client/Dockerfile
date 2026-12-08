FROM python:3.14.8-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/lofifocus

COPY docker/client/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY clients ./clients

RUN useradd --create-home appuser
USER appuser
ENTRYPOINT ["python", "-m", "clients.notification_client"]
