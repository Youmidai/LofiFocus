FROM python:3.14.8-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/lofifocus

COPY docker/api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY app/api ./app/api
COPY app/core ./app/core
COPY app/db ./app/db
COPY app/models ./app/models
COPY app/repositories ./app/repositories
COPY app/services ./app/services
COPY app/main.py ./app/main.py
COPY grpc_service/__init__.py grpc_service/recommendation_client.py ./grpc_service/
COPY proto/__init__.py proto/recommendations_pb2.py proto/recommendations_pb2_grpc.py ./proto/

RUN useradd --create-home appuser
USER appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
