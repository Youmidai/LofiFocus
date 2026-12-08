# ЛР5: контейнеризация LofiFocus

## 1. Запуск

Нужен Docker Desktop с запущенным Linux engine и Docker Compose v2.
Команды выполняются из корня репозитория:

```sh
docker compose up
```

При первом запуске Compose скачивает образы и собирает приложения.
При изменении исходников или зависимостей:

```sh
docker compose up --build
```

В фоне, с ожиданием готовности:

```sh
docker compose up --build -d --wait
docker compose ps -a
docker compose logs -f api grpc notifications
```

`db-init` должен завершиться с кодом 0 — это разовая подготовка таблиц,
а не постоянно работающий сервер. Другие сервисы должны быть `healthy`.

| Компонент | Адрес с компьютера | Адрес внутри Docker |
|---|---|---|
| Nginx → API, Swagger | http://localhost:8080/docs | `nginx:80` → `api:8000` |
| Nginx → WebSocket | ws://localhost:8080/ws | `nginx:80` → `notifications:8001` |
| PostgreSQL | порт не опубликован | `postgres:5432` |
| gRPC | порт не опубликован | `grpc:50051` |
| RabbitMQ AMQP | порт не опубликован | `rabbitmq:5672` |
| RabbitMQ Management | http://localhost:15672 | `rabbitmq:15672` |

Вход в RabbitMQ: `lofifocus` / `lofifocus123`.

Остановить с сохранением данных:

```sh
docker compose down
```

Удалить контейнеры **и данные в томах**:

```sh
docker compose down -v
```

Локальный запуск предыдущих ЛР по-прежнему использует localhost:

```sh
conda activate lofifocus
make run
make run-grpc
make run-notifications
```

## 2. Демонстрация

В другом терминале, после запуска Compose:

```sh
docker compose exec api python -m app.db.demo
```

Команда повторяемая: создаёт отсутствующие демо-сущности, не очищает каталог.
Выводит реальные ID плейлиста, трека и настроения. Трек — запись с метаданными,
аудиофайл для проверки рекомендаций и уведомлений не требуется.

| Роль | Логин | Пароль |
|---|---|---|
| Администратор | `demo-admin` | `admin12345` |
| Слушатель | `demo` | `demo12345` |

При необходимости логины/пароли демо передаются через `docker compose exec -e
DEMO_PASSWORD=... -e DEMO_ADMIN_PASSWORD=... api python -m app.db.demo`.
Пароли существующих пользователей команда не меняет.

### Автоматическая сквозная проверка

```sh
docker compose run --rm --build --entrypoint python client -m clients.smoke_test --api-url http://nginx --ws-url ws://nginx/ws
```

Проверка создаёт уникального слушателя и небольшой каталог, открывает WebSocket,
проверяет уведомления о треке, плейлисте, старте и завершении сессии;
запрашивает обе рекомендации через настоящий gRPC. После первого запроса добавляет
трек в плейлист и проверяет, что gRPC видит изменение. Данные остаются в БД,
чтобы их можно было посмотреть в Swagger. Ошибка даёт ненулевой код завершения.

### Клиент в отдельном контейнере

```sh
docker compose run --rm --build client
```

Подключается как `demo` и выводит уведомления в консоль. Для другого пользователя:

```sh
docker compose run --rm client --api-url http://nginx --ws-url ws://nginx/ws --username fan --password password123
```

`client` находится в профиле `tools`: обычный `up` не запускает интерактивного
клиента, а `compose run client` запускает его явно. Никаких pip-install на хосте.

Либо воспользоваться conda-клиентом на компьютере:

```sh
conda run -n lofifocus python -m clients.notification_client --api-url http://localhost:8080 --ws-url ws://localhost:8080/ws --username demo --password demo12345
```

### Ручная демонстрация через Swagger

1. Открыть `/docs`, нажать **Authorize**, войти как `demo`.
2. Создать `POST /sessions` с ID из `app.db.demo`:
   `{"playlist_id": 1, "planned_duration_sec": 600}` (заменить 1 на выведенный ID).
3. В консоли клиента получить `session.started`.
4. Вызвать `GET /recommendations/playlists` и `GET /recommendations/tracks`
   с выведенным `mood_id`. В результатах должны быть демо-плейлист и трек.
5. Вызвать `POST /sessions/{session_id}/finish`; клиент получает `session.finished`.
6. Войти как `demo-admin`, создать трек или плейлист — клиент получает общее уведомление.

Плейлист заполняется через `POST /playlists/{playlist_id}/tracks/{track_id}`;
`PATCH /playlists/{id}` не принимает `track_ids`.

Логи участия сервисов:

```sh
docker compose logs -f api grpc notifications
```

## 3. Два API и два Nginx

Готовое дополнение `compose.defense.yaml`:

```sh
docker compose -f compose.yaml -f compose.defense.yaml up --build -d --wait
```

Получаются две цепочки:

```text
localhost:8080 → nginx:80   → api:8000
localhost:8081 → nginx-2:80 → api-2:8000
```

Оба API используют общие БД, gRPC и RabbitMQ и одинаковый JWT_SECRET.
Каждый Nginx направляет REST на свой API; `/ws` — на общий Notification Service.
`api-2` наследует конфигурацию `api` через `extends`, поэтому зависимости,
healthcheck и сети не приходится переписывать. Образы повторно используются.
Здесь две независимые точки входа, балансировки между API нет.

Проверить доступность второго API и совместимость токенов:

```sh
docker compose exec api python -m app.db.demo
docker compose run --rm --build --entrypoint python client -m clients.smoke_test --api-url http://nginx --ws-url ws://nginx/ws --second-api-url http://nginx-2
```

После запуска дополнения для `ps`, `logs`, `down` использовать те же два `-f`:

```sh
docker compose -f compose.yaml -f compose.defense.yaml down
```

## 4. Разделение сервисов и зависимостей

Настройки читаются через `pydantic-settings`: поля `Settings` задают типы и
значения по умолчанию, `.env` из корня проекта переопределяет их, а окружение процесса
имеет приоритет над `.env`. Порты и время жизни JWT валидируются при старте.
Объект `settings` создаётся один раз, поэтому после правки `.env` нужен перезапуск.
Путь файла определяется от `config.py`, а не от текущего каталога терминала.
Лишние параметры в `.env` (например HTTP_PORT для Compose) игнорируются Python-моделью.

Локальный `.env` исключён из Git и Docker-образов. Для других машин есть
`.env.example`. Контейнеры получают настройки через `environment` Compose;
адреса `postgres`, `grpc`, `rabbitmq` заданы там явно, поэтому локальные адреса
`localhost` из `.env` не ломают межконтейнерное соединение.
Compose читает `.env` для подстановки `${...}`, но не передаёт все его поля
в контейнер автоматически: нужные поля перечислены в `environment`.

Каждый Dockerfile находится в `docker/<service>/Dockerfile`, рядом отдельный
`requirements.txt` с фиксированными версиями, проверенными в conda `lofifocus`.
Для каждого сервиса нужен только его файл зависимостей. Общий `pyproject.toml`
используется для локальной разработки, а не установки всего проекта в каждый образ.

| Образ | Что копируется | Прямые Python-зависимости |
|---|---|---|
| API | REST, БД, модели, репозитории, сервисы, JWT, gRPC-клиент и stub | FastAPI, Uvicorn, SQLAlchemy, psycopg2, Pydantic/email-validator, JWT, Argon2, multipart, gRPC/protobuf, pika |
| gRPC | gRPC-сервер, stub, модели, БД, нужные репозитории и конфигурация | SQLAlchemy, psycopg2, gRPC, protobuf |
| Notifications | WebSocket/consumer, конфигурация, проверка JWT | aio-pika, websockets, PyJWT, pydantic-settings |
| Client | консольный клиент и сквозная проверка | httpx, websockets |
| Nginx | шаблон конфигурации и static | нет Python |

Notification Service не подключается к БД и не устанавливает ORM/драйвер БД.
Проверка JWT выделена в `app/core/tokens.py`, чтобы не тянуть Argon2 в сервис уведомлений.
API и gRPC используют общие исходники моделей/репозиториев, но работают отдельными
процессами с отдельными подключениями; каждый gRPC-запрос открывает свою SQLAlchemy Session.

`grpcio-tools` нужен для генерации, но не для исполнения готового stub и не
устанавливается в контейнеры. Версии gRPC/protobuf соответствуют уже сгенерированным
файлам. Изменив `.proto`, сначала перегенерировать код и согласовать версии runtime.

`pydantic-settings` установлен в API, gRPC и Notifications — каждый из них
самостоятельно загружает и проверяет свою конфигурацию.

`.dockerignore` допускает в контекст только исходники и файлы сборки. Dockerfile
копирует конкретные каталоги: тесты, IDE, conda, `.git`, `.env` и документы в образ не попадают.
Образы PostgreSQL и RabbitMQ официальные и запускаются отдельно от приложений.

## 5. Объяснение Dockerfile целиком (на примере API)

```dockerfile
FROM python:3.14.8-slim
```

Базовый официальный Linux-образ с Python 3.14.8, совпадающим с окружением разработки.
`slim` — компактная Debian-сборка. Python и pip уже установлены; conda внутри не нужна.
Устанавливаются binary wheels, поэтому компиляторы и инструменты разработки не добавляются.

```dockerfile
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/lofifocus
```

Первая переменная отключает `.pyc`, вторая выводит логи сразу.
`WORKDIR` задаёт/создаёт рабочую директорию последующих команд и приложения.

```dockerfile
COPY docker/api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
```

Сначала копируются зависимости, затем устанавливаются при **сборке** образа.
`--no-cache-dir` не сохраняет pip-кэш в слое. Отдельный слой позволяет Docker
переиспользовать установку, когда меняется только исходный код.

Следующие `COPY` переносят нужные файлы из контекста (корня репозитория) в образ.
Пути источников считаются от `context`, а назначения — от `WORKDIR`.
`COPY` не подключает живую папку компьютера: в образе лежит снимок файлов.

```dockerfile
RUN useradd --create-home appuser
USER appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

Создаётся пользователь приложения; `USER` переключает запуск с root.
`EXPOSE` документирует порт, но **не публикует** его на компьютере.
`CMD` запускается при создании контейнера; exec-форма даёт серверу сигналы остановки
напрямую. `0.0.0.0` позволяет принимать соединения с других контейнеров;
`127.0.0.1` ограничил бы доступ самим контейнером.

`RUN` выполняется при сборке, `CMD` — при запуске. `command` в Compose заменяет
`CMD`: так `db-init` использует образ gRPC, но запускает подготовку таблиц.
У клиента `ENTRYPOINT` фиксирует Python-модуль; аргументы `compose run client ...`
становятся аргументами CLI. Для smoke-test entrypoint заменяется явно.

Nginx использует официальный `nginx:1.28-alpine`. Его штатный entrypoint подставляет
переменные окружения в `/etc/nginx/templates/*.template`, создаёт конфигурацию и
запускает Nginx в foreground. Шаблон общий для двух Nginx; адрес API задаёт `API_HOST`.

## 6. Объяснение Compose

- `name`: имя проекта, префикс контейнеров, сетей и томов.
- `services`: отдельные контейнеры и параметры их запуска.
- `image`: готовый официальный образ либо имя нашего собираемого образа.
- `build.context`: файлы, доступные сборке; `dockerfile`: рецепт конкретного сервиса.
- `environment`: переменные процесса внутри контейнера.
- `${VAR:-default}`: Compose берёт значение из окружения/`.env` или использует default.
- `x-*`, `&anchor`, `*anchor`, `<<`: повторное использование общих настроек YAML;
  `x-*` не создаёт сервисов.
- `depends_on`: порядок запуска. `service_healthy` ждёт healthcheck;
  `service_completed_successfully` ждёт успешного завершения `db-init`.
- `healthcheck`: периодическая команда внутри контейнера; проверяет готовность.
  У gRPC проверяет установление gRPC-соединения, у Notifications — слушающий порт;
  сквозное взаимодействие проверяется отдельно smoke-test.
- `restart: unless-stopped`: перезапуск упавшего сервиса и после старта engine,
  кроме явно остановленного. `db-init` завершается штатно и имеет `restart: "no"`.
- `ports`: публикация порта на хосте; `expose`: описание внутреннего порта.
- `networks`: сети, к которым подключён контейнер.
- `volumes`: постоянные данные вне записываемого слоя контейнера.
- `profiles`: необязательные сервисы, например CLI.
- `hostname: rabbitmq`: стабильное имя узла RabbitMQ для повторного использования его тома.

Цепочка запуска: PostgreSQL готов → `db-init` создал таблицы → gRPC готов;
RabbitMQ готов → API и Notifications готовы → Nginx.
Инициализация вынесена в один процесс, чтобы два API и gRPC не создавали таблицы одновременно.
PostgreSQL-образ сам создаёт БД по `POSTGRES_DB`, `db-init` создаёт ORM-таблицы.

## 7. Две сети

```text
backend (bridge): postgres, db-init, grpc, api, nginx
events  (bridge): rabbitmq, notifications, api, nginx, client

Дополнение: api-2 и nginx-2 также подключены к обеим сетям.
```

Основные требуемые группы: **API–gRPC–БД** и **API–Notifications–RabbitMQ**.
Nginx подключён к обеим сетям, поскольку проксирует и REST, и WebSocket.
Client находится в `events` и обращается к Nginx.

`bridge` — виртуальная сеть на одном Docker-хосте с отдельными адресами контейнеров
и встроенным DNS. Имена сервисов (`postgres`, `grpc`, `rabbitmq`) разрешаются внутри
общей сети. `localhost` внутри API означает сам API, поэтому в Compose используются
имена сервисов, а не localhost.

Если убрать только `driver: bridge`, поведение здесь сохранится: bridge — драйвер
по умолчанию для таких сетей. Если убрать объявление сети, оставив ссылки на неё,
Compose выдаст ошибку. Если убрать все сетевые настройки, Compose создаст одну
default bridge-сеть: сервисы смогут взаимодействовать по именам, но разделения
на две группы больше не будет. Если отключить API от `backend`, он потеряет прямой
доступ к БД/gRPC; от `events` — к RabbitMQ.

## 8. Внешние и внутренние порты

`8080:80` означает **порт компьютера 8080 → порт контейнера 80**.
Внутри оба Nginx могут слушать **80**, как оба API могут слушать **8000**:
у каждого контейнера свой сетевой адрес и пространство портов.

Два Nginx не могут одновременно публиковать один и тот же `8080:80` на одном IP
хоста: внешний порт уже занят. Поэтому у второго `8081:80`.
Это относится и к API: если публиковать их напрямую, внешние порты тоже должны
различаться, например `8000:8000` и `8002:8000`.

У PostgreSQL, gRPC, API и AMQP нет `ports`, потому что к ним обращаются контейнеры.
Отсутствие `ports` не мешает взаимодействию внутри сети. `expose` не открывает
порт на хосте и не является сетевым firewall: контейнеры общей сети могут обращаться
к слушающим внутренним портам даже без него.

Чтобы подключить PgAdmin с компьютера, добавить PostgreSQL:

```yaml
ports:
  - "5433:5432"
```

На компьютере подключаться к `localhost:5433`; внутри API остаётся `postgres:5432`.
Внешний порт не надо подставлять в межконтейнерное соединение.

## 9. Тома — подробные ответы

```yaml
volumes:
  - postgres-data:/var/lib/postgresql/data
```

Слева имя Docker volume, справа каталог **в контейнере**. В выбранном PostgreSQL 17
это штатный каталог данных. Docker хранит том отдельно от контейнера; на Docker Desktop
он находится в Linux-среде Docker, а не по этому пути на Windows.

- **Образ**: слои с программой и исходниками, без текущих данных PostgreSQL.
- **Контейнер**: запущенный образ и его записываемый слой. При удалении контейнера
  этот слой удаляется.
- **Том**: отдельное хранилище, переживает удаление и пересоздание контейнера.
- **Именованный том**: имя задаётся явно, Compose переиспользует его.
- **Анонимный том**: Docker генерирует имя; повторное подключение менее удобно.
- **Bind mount**: явный каталог/файл компьютера, например
  `./nginx.conf:/etc/nginx/conf.d/default.conf:ro`; полезен для редактирования
  конфигурации без сборки. Зависит от расположения файлов на хосте.
- **tmpfs**: временные данные в памяти; исчезают после остановки.

В проекте есть `postgres-data` и `rabbitmq-data`. Обычно фактические имена:
`lofifocus_postgres-data` и `lofifocus_rabbitmq-data`.
`docker compose down` не удаляет эти тома; `down -v` удаляет.
`docker compose up --build` пересобирает код, но сохраняет данные.
Удаление образа тоже не удаляет именованный том.

Посмотреть:

```sh
docker volume ls
docker volume inspect lofifocus_postgres-data
docker compose exec postgres sh -c 'echo "$PGDATA"; ls "$PGDATA"'
```

Если смонтировать том поверх каталога, его содержимое закрывает файлы каталога
из образа. Пустой новый volume по умолчанию может получить имеющиеся файлы каталога;
bind mount просто показывает содержимое хоста. Несколько контейнеров могут
смонтировать один том, но нельзя запускать два PostgreSQL с одним физическим
каталогом данных одновременно. Два API подключаются к одному серверу БД по сети,
а не получают прямой доступ к его файлам.

Переменные `POSTGRES_DB/USER/PASSWORD` используются entrypoint официального образа
при **первой инициализации пустого каталога данных**. Изменение `.env` с существующим
томом не переименует БД и не изменит пароль пользователя. Нужно изменить данные
в самой БД либо пересоздать том, если его содержимое больше не нужно.
Аналогично начальные учётные данные RabbitMQ относятся к первичной настройке.

Том RabbitMQ сохраняет состояние брокера. Уже обработанные и подтверждённые сообщения
удаляются из очереди; очередь не является архивом. Pending-уведомления в памяти
Notification Service не переживают его перезапуск — Docker volume брокера их не сохраняет.

Проверка сохранения PostgreSQL:

```sh
docker compose exec api python -m app.db.demo
docker compose exec postgres psql -U admin -d lofidb -c 'SELECT count(*) FROM "Playlist";'
docker compose down
docker compose up -d --wait
docker compose exec postgres psql -U admin -d lofidb -c 'SELECT count(*) FROM "Playlist";'
```

Логическая резервная копия средствами PostgreSQL (без проблем кодировки перенаправления
PowerShell 5.1):

```sh
docker compose exec postgres pg_dump -U admin -d lofidb -Fc -f /tmp/lofidb.dump
docker compose cp postgres:/tmp/lofidb.dump ./lofidb.dump
```

## 10. Быстрые изменения по просьбе преподавателя

| Просьба | Где менять |
|---|---|
| Два API и два Nginx | подключить `compose.defense.yaml` |
| Поменять внешние порты | `HTTP_PORT`, `HTTP_PORT_2`, `RABBITMQ_UI_PORT` в `.env` |
| Другой адрес API за Nginx | `API_HOST`/`API_PORT` в environment Nginx |
| Другая БД или брокер | environment соответствующих сервисов и общий YAML-anchor |
| Изменить Python-код API | `app/`, затем `up --build` |
| Добавить пакет только Notifications | `docker/notifications/requirements.txt`, затем `up --build notifications` |
| Сменить внутренний порт | команда/переменная слушающего сервиса, адрес клиентов и healthcheck |
| Подключить БД с компьютера | добавить `ports: ["5433:5432"]` к postgres |
| Оставить одну сеть | заменить списки сетей общей сетью и объявить её |
| Проверить Compose перед запуском | `docker compose config -q` |
| Проверить дополнение | `docker compose -f compose.yaml -f compose.defense.yaml config -q` |
| Новый образ приложения | его Dockerfile, requirements и service в Compose |

Сборка конкретного образа:

```sh
docker compose build api
docker compose up -d api
```

Для независимого проекта без конфликта имён контейнеров/томов:

```sh
docker compose -p lofifocus-extra up -d
```

Он получит отдельные сети и тома. Для одновременного запуска нужно также задать
другие **внешние** HTTP/UI-порты через окружение или отдельный env-файл.
