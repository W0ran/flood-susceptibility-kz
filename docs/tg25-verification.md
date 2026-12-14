# TG-25 — проверка реализации

Дата работы: 14 декабря 2026, Asia/Qyzylorda. Ветка `TG-25-fastapi` от
`origin/TG-24-postgis` = `019ca99e815e047bfc67035c98f2f7866fdaba65`.
Remote проверен `git ls-remote`, затем fetched exact branch ref; remote
TG-25-fastapi на момент начала отсутствовал. Worktree создан отдельно,
без переключения/редактирования TG-24 и других рабочих веток.
Commit, push, PR, merge и изменения Taiga не выполнялись.

## Основание приёмки

Taiga project API `/api/v1/projects/by_slug?slug=yerkosh-flood-susceptibility-kz-diploma`
вернул HTTP 401 `NotAuthenticated`. Полные описания US независимо прочитать
не удалось. Распределение TG-26…31 по ранее проверенной доске уточнено
пользователем в итоговом ревью и исправлено в `tg25-handoff.md`.
Использованы пункты задания пользователя,
prototype, TG-22 integration, TG-24 storage/SQL/roles, cities config, Compose,
CI и NFR API p95 ≤500 ms **при 20 concurrent users** из requirements.

| Требование | Реализация/свидетельство |
|---|---|
| Изоляция | Отдельные branch/worktree; HEAD базы сохранён |
| FastAPI/Pydantic/routers/services | `src/api/`, OpenAPI/Swagger/ReDoc |
| PostgreSQL pool/read-only | SELECT-only reader + effective privilege check, bounded pool, repeatable read |
| Cities | Четыре города, только выбранный data_kind, bounded versions/boundaries |
| Summary | Analysis domain и administrative scope, five classes, m² и fractions/null coverage |
| Explain | Base-resolution COG/GeoTIFF, reprojection/pixel lookup, valid/NoData, signed phi/additivity |
| Compare | Immutable versions, class_share, сохранённые signed/absolute SHAP aggregates, compatibility checks |
| Export | Bytes-identical GeoTIFF; честный PDF 501 в границе TG-27 |
| Real vs synthetic | Real default, server + query synthetic opt-in, no mock fallback |
| URI/SQL/credentials | Allowlisted local TIFF, hashes, no URL fetch/URI disclosure, parameterized SQL |
| Compose | API opt-in profile; прежние DB/migrate/volume сохранены |
| Testing | Unit + contracts + actual loopback HTTP/PostGIS integration/E2E |
| HTTP performance | Отдельный JSON, 20 клиентов, median/p95/max/N/warmup/error rates |
| Документы/передача | `tg25-api.md`, этот отчёт, `tg25-handoff.md` |

## Тестовая среда и воспроизведение

Отдельный Docker container PostGIS 16/3.5 pinned digest из Compose,
порт 55425; данные тестов в tmpfs, без volume TG-24. Две базы:
`flood_storage_test` для полного регресса TG-24 и `flood_api_test` для TG-25.
API использует отдельный LOGIN `tg25_http_reader`, которому даны только
USAGE flood + SELECT tables. Owner используется только fixtures/migrations.
Случайные локальные тестовые credentials не включены в репозиторий/артефакты.

После повторного старта tmpfs-контейнера дождитесь готовности TCP подключения
и заново создайте две test DB. Первый review-прогон начался до их создания
и получил setup errors; после готовности среды API и полный pytest повторены
успешно, без ослабления тестов или coverage threshold.

Синтетический TG-22 fixture строится существующей тестовой фабрикой TG-24:
complete training/maps/SHAP bundles и ingestion через настоящий storage.
Для HTTP сравнения городов создана явно synthetic DB копия этого результата;
она нужна только для проверки протокола, не является моделью Oral. Три
synthetic boundaries: север, юг и непокрытая область. Реальных runs — 0.
Все научные исходники вне repo оставались неизменными; реальное обучение
не запускалось. Обучение маленьких synthetic models происходит только внутри
уже существующего pytest fixture и проверяет программный pipeline.

Python 3.11. Локальное отдельное API окружение использовало существующие
TG-24 packages через `.pth`, без изменения того окружения; API зависимости
установлены отдельно. Контейнер собирает runtime с нуля из requirements-api.
Полные версии PostgreSQL/PostGIS/Python и runtime settings есть в benchmark JSON.

Команды из корня checkout (пароли передать приватно через environment/pgpass):

```bash
pip install -r requirements.txt
pip install -e .
# Оператор заранее создаёт только отдельные disposable DB:
# flood_storage_test и flood_api_test, никогда рабочую flood.
# Environment:
# TG24_TEST_DATABASE_URL='host=127.0.0.1 port=55425 dbname=flood_storage_test user=postgres'
# TG25_TEST_DATABASE_URL='host=127.0.0.1 port=55425 dbname=flood_api_test user=postgres'
# TG24_ALLOW_SCHEMA_RESET=synthetic_test_only
# TG25_ALLOW_SCHEMA_RESET=synthetic_test_only
python -m pytest -q --cov=src/api --cov-report=term-missing --cov-fail-under=70
python -m ruff check .
python -m ruff format --check .
python -m pip check
git diff --check
# TG25_BENCHMARK_OUTPUT='local/tg25-benchmark.json'
python -m pytest tests/api/test_http_postgis.py::test_http_benchmark -q
```

TG-25 fixture требует явного reset sentinel и имени DB с суффиксом `_test`;
TG-24 сохраняет свой существующий guard. В CI созданы две отдельные базы.
Без DSN PostGIS tests skipped — такой запуск не заменяет описанную приёмку.
Пять network tests исключаются существующим `-m 'not network'`, без изменения
их кода или маркеров. Ни один существующий тест не удалён и не ослаблен.

## Результаты окончательного checkout

| Проверка окончательного worktree | Результат |
|---|---|
| Полный pytest TG-20…25 после review | **517 passed**, 5 network deselected; 87.00 s |
| Существующие TG-20…24 | **431 passed**, исходные тесты не изменены |
| Тесты TG-25 | **86 passed**, включая четыре новых случая aggregate SHAP |
| Coverage `src/api` | **94.88%**, 612/645 statements, порог 70% пройден |
| Ruff check | Passed |
| Ruff format --check | Passed, 118 Python files |
| pip check (локальное окружение) | No broken requirements |
| git diff --check | Passed |
| API image build + native import | Passed, libexpat1/Rasterio/App от UID 10001 |
| Compose HTTP smoke | health/ready/Cities/OpenAPI 200, Summary без real results 404 |
| Container isolation | UID 10001, read-only rootfs, `.env`/model artifacts отсутствуют |

В итоговом review повторены полный pytest/coverage, API tests, Ruff и diff check;
runtime benchmark повторён для Compare. Строки Docker/Compose отражают исходную
успешную проверку; их конфигурация этим review не изменялась.

Предупреждения — deprecations зависимостей SHAP/Affine и Starlette TestClient;
не скрывались и не превращались в успешные scientific assertions.
Полный pytest прошёл в реальном TG-25 worktree, не только в подготовительной
копии файлов. Контейнерный smoke выполнен после исправления и сборки image.
Smoke использовал отдельный Compose project и `--no-deps`, соединяясь только
с flood_api_test; исходный db service не пересоздавался. Smoke API остановлен
и удалён после проверки. Исходный `flood-tg24_postgis_data` сохранён; TG-24
checkout чистый, в его DB остался прежний один synthetic run, real runs=0.

## HTTP benchmark

Машиночитаемый результат: [`tg25-benchmark-synthetic.json`](tg25-benchmark-synthetic.json).
Фактические JSON ответы: [`tg25-http-examples-synthetic.json`](tg25-http-examples-synthetic.json).

Один отдельный Uvicorn worker и отдельный Python процесс нагрузки, loopback
TCP HTTP/1.1 keep-alive, чтение полного тела ответа. Для каждого case 20
последовательных warm-up + 200 measured requests, concurrency=20. P95 —
nearest rank. Ожидаемый PDF 501 учитывается отдельно: contract error rate=0,
но HTTP error response rate=100%. Это не успешная генерация PDF.

Fixture: 12×4 cells, 2 factors, 2 synthetic results, 3 boundaries,
небольшие локальные TIFF. Кеш SHA и окон прогрет. Результат не подтверждает
production latency, cold-file hash scans, большие/сложные реальные геометрии,
размер больших download или WAN. Время на первое чтение и большие файлы
нужно измерять после появления принятых данных и deployment.

| Case | Median ms | P95 ms | Maximum ms | Contract errors |
|---|---:|---:|---:|---:|
| Health | 29.25 | 47.61 | 60.30 | 0% |
| Readiness | 97.54 | 162.29 | 203.85 | 0% |
| Cities, real empty | 121.74 | 162.01 | 181.22 | 0% |
| Cities, synthetic | 188.23 | 228.16 | 249.32 | 0% |
| Summary, analysis domain | 131.01 | 168.96 | 197.82 | 0% |
| Summary, district | 139.82 | 177.20 | 209.83 | 0% |
| Explain, pixel | 314.47 | 463.73 | 568.43 | 0% |
| Compare, cities | 185.28 | 220.31 | 282.99 | 0% |
| Compare, districts | 214.72 | 275.38 | 303.53 | 0% |
| Export, GeoTIFF | 200.88 | 270.29 | 320.29 | 0% |
| Export, PDF expected 501 | 105.98 | 148.45 | 158.36 | 0% expected-contract errors; 100% HTTP 501 |
| OpenAPI | 35.52 | 77.11 | 92.58 | 0% |

Всего 2400 measured + 240 warm-up запросов. Все измеренные p95 ≤500 ms;
maximum Explain >500 ms — критерий относится к p95, а не ко всем запросам.
Тест benchmark проверяет порог, а не просто печатает timings. Конкретные числа
относятся только к этому синтетическому локальному запуску.

Таблица и `tg25-benchmark-synthetic.json` выше сохраняют первичный замер.
После итогового ревью runtime Compare дополнен агрегатами; актуальный отдельный
повтор только Compare сохраняется в
[`tg25-compare-benchmark-synthetic.json`](tg25-compare-benchmark-synthetic.json).
Остальные endpoints при этом не переизмерялись; их прежние числа не выдаются
за новый общий benchmark.

| Compare после review | Median ms | P95 ms | Maximum ms | Requests | Concurrency | Warm-up | Error rate |
|---|---:|---:|---:|---:|---:|---:|---:|
| Города, с сохранёнными SHAP aggregates | 184.00 | 317.62 | 389.11 | 200 | 20 | 20 | 0% |
| Районы, с сохранёнными SHAP aggregates | 205.73 | 290.66 | 333.73 | 200 | 20 | 20 | 0% |

Оба повторных p95 ≤500 ms, чтение всего HTTP response, отдельные процессы
Uvicorn и нагрузки. Это только synthetic software benchmark, не production
performance. Для воспроизведения задайте `TG25_BENCHMARK_COMPARE_ONLY=1` вместе
с `TG25_BENCHMARK_OUTPUT` перед существующим pytest benchmark test.

## Негативные сценарии и финальный аудит

Проверены: NaN/Inf/out-of-range coordinates, invalid city/kind/version, длинные
и лишние параметры, SQL injection input, CSV alignment/duplicate selections,
пустые results, administrative zero coverage, отсутствующий SHAP bundle/asset,
неоднозначные synthetic grids, versioned boundary absence, неподдерживаемый
формат, forbidden synthetic access, CORS origins, uniform method/route errors.

URI атаки: metadata endpoint 169.254.169.254, localhost HTTP, https/s3, GDAL VSI,
UNC, traversal/encoded traversal/backslash/null/query/fragment, relative file URI,
отсутствующий/outside-root TIFF, symlink check, VRT masquerading as TIFF.
Rasters проверяются по SHA/size; changed bytes инвалидируют кеш. Изменённые
копии synthetic valid/base/classes дают соответственно NoData или consistency
error через настоящий HTTP. Все 48 cells сверены с массивом score; две
контрольные клетки дополнительно сверяют signed SHAP с каждым TIFF, исключая
подмену районным средним. GeoTIFF export byte-for-byte и ETag/hash совпадают.

Reader не может DELETE даже вне API transaction; owner role отклоняется readiness.
Safe exceptions/log filter исключают DSN/password/path из HTTP errors и pool logs.
Ответы не возвращают source metadata/URI. Приложение не принимает пользовательский
URL/файловый путь. Direct SQL interpolation пользовательского ввода отсутствует;
операторские fixture identifiers используют psycopg.sql.Identifier.

При аудите исправлены: несовместимое требование COG к TG-22 SHAP GeoTIFF;
повторные TIFF opens (bounded window cache); выбор historical footprint при
auto-city (теперь latest per city); city-scoped missing boundary status;
отсутствовавшие normalized abs shares; относительные/UNC URI; повторная
проверка одной цепочки каталогов внутри запроса. Cache содержит exact windows,
привязан к file signature/SHA/bundle/grid; между запросами цепочка каталогов
перепроверяется. Старые признаки/методы и научные файлы не менялись.

Compose runtime smoke дополнительно обнаружил отсутствие `libexpat.so.1`
в минимальном Python image, чего `pip check` не выявляет. В Dockerfile добавлен
`libexpat1`, базовый Python image закреплён digest; build теперь импортирует
Rasterio и приложение от имени UID 10001. CI дополнен сборкой этого image.

Первый 20-client Explain benchmark до cache показал p95 около 1944 ms и не
прошёл критерий. После оптимизации повторный same-process замер дал 464.51 ms.
Финальный замер отделяет процесс нагрузки от Uvicorn; источник и числа
сохраняются отдельно. Порог теста benchmark не ослаблялся: при указанном
output file требуется error_rate=0 и p95≤500 для каждого case.

## Исправления по итоговому ревью

Распределение задач исправлено: TG-26 — XYZ Tile Server (TiTiler/rio-tiler, COG),
TG-27 — PDF/GeoTIFF, TG-28 — React/Leaflet/Vite Web GIS, TG-29 — поиск адреса
и координат, TG-30 — SHAP explanations, TG-31 — сравнение городов/районов.

В Compare сохранён существующий envelope, к items добавлены `city` и пять
`class_share` из исходного draft. `shap_statistics` читает только существующие
TG-24 rows по выбранным run/data_kind/boundary_id. Сохранены scope, coverage,
mean_base/mean_score, signed_mean и mean_absolute каждого фактора. Произвольные
provenance, локальные пути и internal IDs не выдаются. При отсутствии агрегата
возвращаются unavailable/null, без нулей или fallback к другому scope.

Новые HTTP/PostGIS tests сверяют агрегаты с БД и независимым чтением растров
для analysis_domain, северного и южного районов; отдельно проверены отсутствие
агрегата и отсутствие fallback, исходные class_share keys и OpenAPI schemas.
Синтетическая копия Oral получает точные сохранённые domain aggregates исходного
fixture, без выдуманных значений; реальные строки/научные результаты не создаются.

## Ограничения и публикация

API является software foundation; научных результатов пока нет. Для scientific
acceptance нужны принятые реальные модели/границы/данные/validation и утверждённый
comparison domain protocol. PDF, tiles, geocoder, UI и публичное deployment
остаются соседним задачам. Для Linux Compose нужны соответствующие immutable
`file:///artifacts/...` URI; автоматической подмены Windows URI нет.

Публичная публикация требует операторского TLS/network/secrets setup и замеров
целевой среды. Лимиты каталога — 20 runs/city и 200 boundaries/run с truncated
flags; для больших историй отдельная pagination остаётся расширением.
Изменения подготовлены для ревью; они остаются незакоммиченными по заданию.

## Файлы и Git

31 файл: 9 изменённых отслеживаемых и 22 новых, без staged changes,
merge conflicts или новых commits. HEAD остаётся `019ca99`; upstream —
`origin/TG-24-postgis`; remote TG-25-fastapi не создан.

Изменены: `.dockerignore`, `.env.example`, `.github/workflows/ci.yml`,
`.gitignore`, `README.md`, `compose.yaml`, `docs/README.md`,
`prototype/README.md`, `requirements.txt`.

Новые: `docker/api.Dockerfile`, `requirements-api.txt`;
`src/api/__init__.py`, `benchmark.py`, `config.py`, `database.py`, `errors.py`,
`main.py`, `rasters.py`, `routers.py`, `schemas.py`, `services.py`;
`tests/api/conftest.py`, `test_contract.py`, `test_http_postgis.py`,
`test_rasters.py`; `docs/tg25-api.md`, `tg25-verification.md`,
`tg25-handoff.md`, `tg25-benchmark-synthetic.json`,
`tg25-http-examples-synthetic.json`, `tg25-compare-benchmark-synthetic.json`.

`git diff --stat` без staging показывает только 9 tracked files; новые файлы
нужно учитывать по `git status --untracked-files=all`. Не использовался
`git add` лишь для включения новых файлов в статистику. Локальные credentials,
venv, pytest XML/logs, synthetic rasters и вспомогательные scripts находятся
вне publishable checkout либо исключены `.gitignore`.
