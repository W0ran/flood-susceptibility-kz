# TG-26 — проверка реализации

Дата: 14 декабря 2026, Asia/Qyzylorda. Worktree:
`C:/Users/zhand/.codex/worktrees/tg26-tile-server/flood-susceptibility-kz`.
Ветка `TG-26-tile-server`, база актуальной `origin/TG-25-fastapi`:
`7a8f3181c332b0e137f76f7d2ae64ac758783909`. Remote refs обновлены перед созданием
worktree; remote TG-26 на начало отсутствовал. Другие рабочие ветки не изменялись.
Commit/push/PR/merge и изменения Taiga не выполнялись.

Taiga project API вернул HTTP 401 NotAuthenticated. Независимо перечитать полное
текущее описание US-26 не удалось. Приёмка следует заданию пользователя и ранее
подтверждённым XYZ/COG, TiTiler/rio-tiler, cache, palette/legend, tile ≤1 секунды.
Изучены requirements, prototype README, TG-22 integration, TG-24/TG-25 docs,
storage/API, cities config, Compose, requirements и CI.

## Матрица приёмки

| Критерий | Реализация и проверка |
|---|---|
| XYZ EPSG:3857, PNG alpha | rio-tiler Reader.tile; shape/RGBA/palette/transparent coverage tests |
| Classes и RF score | Зарегистрированные maps assets + valid mask, только allowlisted layer IDs |
| Palette/legend | Сохранённые пять class_statistics конкретной classification; exact boundary tests |
| CRS и overviews | EPSG:32642 и rotated EPSG:32639; tiled COG, native pixel alignment, low zoom |
| TileJSON | TiTiler model, standard 3.0.0, tg26-v1, immutable result_version и pinned links |
| TG-25 consistency | Cities/Summary/Explain/legend/tiles IDs; categorical pixel ↔ Explain |
| Cache | Bounded LRU, single-flight, byte/entry/pending limits, isolation, real replacement/invalidation |
| HTTP caching | ETag strong/weak/list, 304, explicit real/synthetic/latest policy, CORS |
| Security | TG-25 local resolver, SHA/signatures before hits, GTiff only, no URI in responses |
| Real default | 404 no_results при отсутствии реальных результатов; synthetic требует двух opt-ins |
| Ресурсы | Bounded process/jobs/cache pools, raster handles shutdown, graceful HTTP test lifecycle |
| Docker/CI | Тот же API image/service, read-only DB/artifacts, disposable PostGIS tests |
| Future tasks | TG-28/TG-32 handoff, без frontend или фиктивных AHP/FR/SHAP/factors |
| ≤1 секунды | Максимум всех 2000 измеренных HTTP requests 949.51 ms, ошибок/превышений 0 |

## Изолированные данные и стенд

Отдельный контейнер `flood-tg26-test`, PostGIS 16/3.5 pinned image TG-24,
localhost:55428, tmpfs storage. Три разные disposable БД:
`flood_storage_test`, `flood_api_test`, `flood_tiles_test`. Destructive schema
reset требует suffix `_test`, sentinel `synthetic_test_only` и проверку разных
имён БД. Рабочая TG-24 на 55424 и её volume не использовались для тестов.
API использует отдельный LOGIN с SELECT-only правами; owner применяется только
fixture setup/migrations. Секреты передавались приватно, в Git не добавлены.

Небольшой завершённый synthetic TG-22 RF/maps/SHAP bundle нужен для проверки
Explain. Полный pytest запускает только предусмотренные тестами маленькие
synthetic RF fixtures. Научное обучение и изменение исходных геоданных не
выполнялись. Крупные raster fixtures — искусственные display inputs, **не RF
predictions для городов**: seeded random score, производные classes, valid mask
с отверстиями, metadata synthetic_test и notice SYNTHETIC SOFTWARE TEST.
Для них не создаются SHAP contributions или мнимые научные выводы.

| Fixture | Shape rows×columns | CRS / affine | Размер score / classes / valid, bytes |
|---|---|---|---|
| synthetic-large-utm42 | 4096×4096 | EPSG:32642, 30 m, north-up | 70594860 / 6803994 / 36791 |
| synthetic-rotated-utm39 | 2048×3072 | EPSG:32639, 30 m, rotation 8° | 26483952 / 2556152 / 14671 |

Оба COG: DEFLATE, blocks 256×256, overviews [2,4,8]. Classes/valid NEAREST,
score AVERAGE. Тесты проверяют HTTP PNG обоих слоёв/CRS, alpha/holes/outside,
исходные pixels, два tile sizes и классы без вымышленных промежуточных цветов.

## HTTP benchmark

Фактический отчёт: [tg26-benchmark-synthetic.json](tg26-benchmark-synthetic.json),
включает каждый request, status, bytes, cache status, z/x/y, latency и per-zoom
statistics. Полученный HTTP [TileJSON](tg26-tilejson-example-synthetic.json) и
[PNG](tg26-tile-preview-synthetic.png) помечены synthetic; PNG — демонстрация
rendering, не научная карта.

Windows 10.0.26300, Python 3.11.9, 12 logical CPUs. Отдельный Uvicorn process
с одним API worker, 4 spawn render processes; loopback HTTP/1.1 keep-alive,
httpx load generator в другом процессе, timer до полного PNG body.
GDAL/PNG cache limits и фактические package/PostGIS versions записаны в JSON.
Измерение завершено 2026-12-14 14:28:21 UTC (19:28:21 Asia/Qyzylorda).

В каждом scenario **200 различных URL, concurrency 20**, zoom 8/10/12/14/16,
различные x/y. Cold: новый сервер, пустые application/GDAL caches, warm-up 0.
Software workers initialized до readiness, raster Readers ещё не открыты.
OS filesystem cache не сбрасывался; это не измерение физически холодного диска.
Warm: новый сервер, предварительно выполнены все 200 URL при concurrency 20,
затем измерены те же 200. Cold hit rate 0%, warm 100%, coalesced 0%.
Итого 2000 timed + 1000 warm-up requests; metadata/readiness вне timer.
Nearest-rank p95 описателен; критерий проверяется по **maximum ≤1000 ms**.

| Fixture / layer / size | Scenario | Median ms | p95 ms | Maximum ms |
|---|---|---:|---:|---:|
| synthetic-large-utm42 / classes / 256 | cold | 204.22 | 380.78 | 514.22 |
| synthetic-large-utm42 / classes / 256 | warm | 131.58 | 170.08 | 206.58 |
| synthetic-large-utm42 / rf_score / 256 | cold | 224.24 | 463.11 | 610.55 |
| synthetic-large-utm42 / rf_score / 256 | warm | 126.53 | 250.64 | 315.55 |
| synthetic-rotated-utm39 / classes / 256 | cold | 215.07 | 394.47 | 514.95 |
| synthetic-rotated-utm39 / classes / 256 | warm | 121.72 | 189.95 | 230.12 |
| synthetic-rotated-utm39 / rf_score / 256 | cold | 206.85 | 443.45 | 550.82 |
| synthetic-rotated-utm39 / rf_score / 256 | warm | 133.04 | 181.29 | 229.04 |
| synthetic-large-utm42 / rf_score / 512 | cold | 458.58 | 658.50 | 949.51 |
| synthetic-large-utm42 / rf_score / 512 | warm | 123.55 | 201.59 | 223.72 |

Во всех строках >1s = 0/200 (0%), error rate = 0%. Заданный максимум выполнен
на этом synthetic стенде; production performance не измерена. Запаса worst-case
512 cold немного, target CPU/storage и реальная нагрузка требуют повторной проверки.

Первый вариант с повторным открытием COG превышал 1 s: cold maximum до 1745.98 ms.
Повторное использование Readers в thread pool тоже давало превышения до 1297.15 ms.
После перехода на bounded processes выполнен полный benchmark заново, без
уменьшения concurrency/числа запросов, исключения медленных samples или замены
maximum на p95. Performance assertion остался maximum ≤1000 ms + errors=0.

## Проверки и исправления

| Проверка | Фактический результат |
|---|---|
| Полный pytest TG-20–26 | 582 passed (517 прежних + 65 новых), 5 network deselected, 235.75 s |
| API coverage | 91.95%, обязательный порог 70% выполнен |
| Отдельный TG-26 process-backend suite | 65 passed до полного regression |
| HTTP benchmark | 1 passed, 10 scenarios, 2000 measured requests, 151.85 s |
| Ruff check | All checks passed |
| Ruff format --check | 134 files already formatted (итоговый worktree) |
| pip check | No broken requirements found |
| Новый source/test style | AST/tokenize: no comments/docstrings, проходит в полном pytest |
| Docker | build OK; UID 10001; healthy; /health, /ready, OpenAPI, Cities, Layers, Legend, TileJSON, PNG 200; ETag 304; default real 404; container pip check OK |
| git diff --check | exit 0, whitespace errors отсутствуют |

846 предупреждений полного прогона — deprecation/pending-deprecation и
предусмотренные fixture warnings; ошибок/пропущенных PostGIS tests нет.
Coverage собирается в parent process: дочерний raster rendering и отдельный
HTTP server проверены assertions/E2E, но не все child lines отражаются в coverage.

Первый полный сбор тестов выявил одинаковые имена новых modules и TG-25 modules;
новые переименованы в test_tile_contract.py/test_tile_http_postgis.py.
Sandbox Windows запрещал os.link в неизменённых TG-22 tests: полный прогон
перезапущен вне sandbox в изолированном worktree/test DB. Тесты не ослаблялись.
При разработке исправлены parsing tile_size query, явное закрытие внешних
DatasetReader, завершение дочерних render processes и graceful stop test server.

Аудит охватывает: HTTP defaults/limits, честное отсутствие real outputs,
согласованность IDs/classification/Explain, SHA invalidation на cache hits,
фактическую замену зарегистрированного COG, single-flight/eviction/pending limits,
ресурсный lifecycle и наследование credentials. URL/URI, traversal, remote/VSI,
UNC, missing/hash corruption и VRT disguised as TIFF дают безопасные ошибки;
в HTTP нет путей, DSN, provenance или DB PK. SQL selection параметризован,
клиент не задаёт filename, URL, palette или GDAL expression. Существующие tests
TG-25 дополнительно проверяют symlinks/reparse roots и read-only privileges.

AST + tokenize проверяют все новые source/tests: комментариев, docstrings,
TODO или закомментированных blocks нет. Существующие комментарии/докстроки
TG-20–25 сохранены. Runtime API/Tile Server не загружает модели и не запускает обучение.

## Воспроизведение

```powershell
pip install -r requirements.txt
pip install -e .
```

Создать три отдельные disposable PostGIS БД. Owner password передать через
приватный PGPASSWORD/pgpass; server credentials не помещать в CLI/history.

```powershell
$env:TG24_TEST_DATABASE_URL='host=127.0.0.1 port=55428 dbname=flood_storage_test user=postgres'
$env:TG25_TEST_DATABASE_URL='host=127.0.0.1 port=55428 dbname=flood_api_test user=postgres'
$env:TG26_TEST_DATABASE_URL='host=127.0.0.1 port=55428 dbname=flood_tiles_test user=postgres'
$env:TG24_ALLOW_SCHEMA_RESET='synthetic_test_only'
$env:TG25_ALLOW_SCHEMA_RESET='synthetic_test_only'
$env:TG26_ALLOW_SCHEMA_RESET='synthetic_test_only'
python -m pytest -q --cov=src/api --cov-report=term-missing --cov-fail-under=70
$env:TG26_BENCHMARK_OUTPUT='tg26-benchmark-synthetic-local.json'
python -m pytest tests/tiles/test_benchmark.py -q
Remove-Item Env:TG26_BENCHMARK_OUTPUT
python -m ruff check .
python -m ruff format --check .
python -m pip check
git diff --check
docker build -f docker/api.Dockerfile -t flood-tg26-api:local .
```

При необходимости приватно задаются TG25_READER_PASSWORD/TG26_READER_PASSWORD;
default passwords в fixtures исключительно synthetic CI. TG26 benchmark
assertion не включён в обычный smoke test: результат зависит от машины;
флаг output включает все десять сценариев и строгий maximum assertion.
Windows запуск должен разрешать существующие atomic hard links TG-22.

Запуск API/Compose, environment и status codes: [tg26-tile-server.md](tg26-tile-server.md).
Linux artifact URI должны соответствовать mount `/artifacts`; Windows URI
не переносятся в контейнер автоматически. Docker smoke временно менял URI
**только synthetic test DB**, восстанавливая их в finally; mounts read-only.

## Git и ограничения

HEAD остаётся base commit; index пуст, все изменения unstaged. 9 изменённых
tracked files и 19 новых файлов (всего 28). `git diff --stat` показывает только
tracked часть; новые source/tests/docs пока untracked:

```text
 .env.example             |  8 ++++++++
 .github/workflows/ci.yml |  8 ++++++--
 README.md                |  8 ++++++++
 compose.yaml             |  9 ++++++++-
 docs/README.md           |  6 ++++++
 requirements-api.txt     | 11 ++++++++---
 src/api/config.py        | 35 ++++++++++++++++++++++++++++++++++-
 src/api/main.py          | 17 ++++++++++++++---
 src/api/routers.py       |  1 +
 9 files changed, 93 insertions(+), 10 deletions(-)
```

Полный `git status --short --untracked-files=all`:

```text
 M .env.example
 M .github/workflows/ci.yml
 M README.md
 M compose.yaml
 M docs/README.md
 M requirements-api.txt
 M src/api/config.py
 M src/api/main.py
 M src/api/routers.py
?? docs/tg26-benchmark-synthetic.json
?? docs/tg26-handoff.md
?? docs/tg26-tile-preview-synthetic.png
?? docs/tg26-tile-server.md
?? docs/tg26-tilejson-example-synthetic.json
?? docs/tg26-verification.md
?? src/api/tiles/__init__.py
?? src/api/tiles/benchmark.py
?? src/api/tiles/cache.py
?? src/api/tiles/routers.py
?? src/api/tiles/schemas.py
?? src/api/tiles/service.py
?? src/api/tiles/workers.py
?? tests/tiles/conftest.py
?? tests/tiles/server.py
?? tests/tiles/test_benchmark.py
?? tests/tiles/test_cache_palette.py
?? tests/tiles/test_tile_contract.py
?? tests/tiles/test_tile_http_postgis.py
```

TG-24 и TG-25 worktrees остаются clean на 019ca99 и 7a8f318 соответственно.
Синтетический smoke API удалён после проверки, test URI восстановлены;
production TG-24 container/volume не менялись.


Нет реальных обученных RF/bundles, поэтому real tiles не опубликованы.
Функциональная готовность относится к Tile Server и synthetic verification.
Taiga criteria ограничены HTTP 401. Локальные TIFF mounts; удалённое object
storage/CDN/auth/TLS ingress, distributed cache, frontend и новые layer types
не реализованы. Ограничения low zoom/resampling описаны отдельно; PNG нельзя
использовать для аналитических площадей или подменять им base-resolution Explain.
Перед production запуском нужны принятые real immutable assets/URI, deployment
configuration и новый benchmark на целевой инфраструктуре.
