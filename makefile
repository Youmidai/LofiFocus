.PHONY: test init-db run serve lint run-grpc run-notifications

test:
	pytest tests/ -v

# создать БД и таблицы (один раз)
init-db:
	python -c "from app.db.session import init_db; init_db()"

run:
	uvicorn app.main:app --reload

serve:
	gunicorn -c gunicorn.conf.py app.main:app

lint:
	ruff check .

run-grpc:
	python -m grpc_service.recommendation_server

run-notifications:
	python -m notification_service.main
