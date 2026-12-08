# LofiFocus
Выполнили студенты 6404: Явкин И.А. и Саттаров Р.Р.

## ЛР5 — запуск в Docker

Установить и запустить Docker Desktop (Linux containers), затем из корня проекта:

```sh
docker compose up
```

- API и Swagger: http://localhost:8080/docs
- WebSocket: `ws://localhost:8080/ws`
- RabbitMQ Management: http://localhost:15672 (`lofifocus` / `lofifocus123`)

Все компоненты запускаются в отдельных контейнерах. PostgreSQL и RabbitMQ
хранят данные в именованных томах. Локальные Python, conda, PostgreSQL и RabbitMQ
для запуска контейнеров не требуются. Порты и параметры можно изменить в `.env`
по образцу `.env.example`.

Подготовить демо-каталог и проверить взаимодействие всех сервисов:

```sh
docker compose exec api python -m app.db.demo
docker compose run --rm --build --entrypoint python client -m clients.smoke_test --api-url http://nginx --ws-url ws://nginx/ws
```

Клиент уведомлений:

```sh
docker compose run --rm --build client
```

Конфигурация для двух API и двух Nginx:

```sh
docker compose -f compose.yaml -f compose.defense.yaml up --build
```

Второй API доступен через http://localhost:8081/docs.

Подробности запуска, демонстрации и ответы на вопросы защиты: [docs/lab5.md](docs/lab5.md).

## Настройки

Python-сервисы читают `.env` из корня проекта через `pydantic-settings`.
Образец всех параметров — `.env.example`; локальный `.env` не попадает в Git.
Переменные окружения процесса имеют приоритет над файлом. В коде используется
типизированный объект `settings` из `app/core/config.py`, например `settings.db_host`.
После изменения настроек нужно перезапустить сервисы.
