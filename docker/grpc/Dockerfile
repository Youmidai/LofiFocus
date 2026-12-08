FROM python:3.14.8-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/lofifocus

COPY docker/grpc/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY app/core/config.py ./app/core/config.py
COPY app/db/session.py app/db/bootstrap.py ./app/db/
COPY app/models ./app/models
COPY app/repositories/BaseRepo.py app/repositories/Exceptions.py app/repositories/FocusSessionRepo.py app/repositories/PlaylistRepo.py app/repositories/TrackRepo.py ./app/repositories/
COPY grpc_service/__init__.py grpc_service/recommendation_server.py ./grpc_service/
COPY proto/__init__.py proto/recommendations_pb2.py proto/recommendations_pb2_grpc.py ./proto/

RUN useradd --create-home appuser
USER appuser
EXPOSE 50051
CMD ["python", "-m", "grpc_service.recommendation_server"]
