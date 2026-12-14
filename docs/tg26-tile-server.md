# TG-26 — Tile Server

База: `origin/TG-25-fastapi`, `7a8f3181c332b0e137f76f7d2ae64ac758783909`.
Отдельная ветка/worktree `TG-26-tile-server`. Taiga project API вернул HTTP 401;
полные текущие описания US-26 недоступны. Реализация следует заданию пользователя
и ранее подтверждённым критериям XYZ/COG, TiTiler/rio-tiler, palette/legend,
cache и времени tile ≤1 секунды. Taiga/GitHub не изменялись.

## Архитектура

Tile Server встроен в тот же FastAPI, lifespan и PostgreSQL reader pool TG-25.
Отдельный сервер, БД, migration или production volume не добавлены.

```mermaid
flowchart LR
  Map[Web GIS TG-28] --> Routes[XYZ / TileJSON / Layers / Legend]
  Routes --> DB[(TG-24: SELECT-only PostGIS)]
  Routes --> Resolver[TG-25 allowlist + SHA-256 + file signature]
  Resolver --> Cache[Bounded PNG LRU + single flight]
  Cache --> Workers[Bounded spawn process pool]
  Workers --> Readers[rio-tiler Reader per process]
  Readers --> COG[Immutable local COG + valid mask]
```

`src/api/tiles/routers.py` — HTTP; `schemas.py` — Pydantic contracts и TiTiler
TileJSON model; `service.py` — выбор результата/assets, легенда и rendering;
`cache.py` — thread-safe byte-bounded LRU; `benchmark.py` — фактические HTTP
измерения; `workers.py` — изолированные rendering processes. Новый код и tests
не содержат комментариев/поясняющих docstrings.

Зафиксированы `titiler.core==2.5.0`, `rio-tiler==9.6.1`, `morecantile==7.1.0`,
`rasterio==1.4.4`, `pyproj==3.7.2`, `numpy==2.4.6`, `affine==3.0.1`,
`Pillow==12.0.0`; FastAPI остаётся 0.168.0. Фактическая совместимость проверяется
pip check, полным pytest и сборкой API image. Зависимости старого pipeline
не заменяются отдельным GIS окружением сервера.

Применены rio-tiler Reader и TiTiler TileJSON, но не опубликован стандартный
`TilerFactory` с произвольным `url`. Это позволяет переиспользовать TG-25
resolver, result selection, data_kind, errors, DB role и version identities.
Модели TiTiler дают стандартный TileJSON 3.0.0; дополнительные поля TG-26
связывают его с принятой версией результата.

## Маршруты и версии

| GET | Назначение |
|---|---|
| `/api/v1/tiles/{city}/layers` | Доступные зарегистрированные layers и pinned metadata links |
| `/api/v1/tiles/{city}/tilejson.json` | Versioned TileJSON для выбранного layer и размера |
| `/api/v1/tiles/{city}/legend` | Все пять сохранённых классов, пороги и palette |
| `/tiles/{city}/{z}/{x}/{y}.png` | XYZ PNG RGBA в EPSG:3857, совместимый с draft prototype |

Общие параметры: `run_id` (optional), `data_kind=real` (default).
TileJSON/PNG также принимают `layer=classes|rf_score` (default classes),
`tile_size=256|512` (default 256; 128 может быть явно включён оператором).
Неподдерживаемые/лишние query fields отклоняются; `url`, expression, произвольные
palette/resampling и входной путь клиентом не задаются.

Канонические city IDs: petropavl/oral/kulsary/atyrau. Без run_id выбирается
latest по правилам TG-25; TileJSON и Layers **всегда** возвращают ссылки с
зафиксированным run_id и data_kind. Web GIS должен использовать их, а не
смешивать latest tiles, Summary и Explain из разных публикаций.

Legend/Layers имеют `version` того же формата, что Cities/Summary/Explain.
В TileJSON стандартное поле `version` остаётся строкой; result identities
лежат в **`result_version`**, контракт — `contract_version=tg26-v1`.
Сохраняются city/data_kind/run/model/split/grid/grid_sha256/classification IDs.
Bounds — footprint расчётной сетки из TG-24, не административный полигон.
URI файлов, локальные пути, credentials и internal run PK не выдаются.

```http
GET /api/v1/tiles/petropavl/tilejson.json?run_id=accepted-run-v1&layer=classes
GET /api/v1/tiles/petropavl/legend?run_id=accepted-run-v1
GET /tiles/petropavl/12/2820/1300.png?run_id=accepted-run-v1&layer=classes&tile_size=256
```

`accepted-run-v1` здесь — пример синтаксиса, не существующий научный результат.
Без real outputs сервер возвращает 404 no_results. Полный фактически полученный
synthetic TileJSON приведён в `tg26-tilejson-example-synthetic.json`.
В нём `tiles` имеет форму:

```json
{"tilejson":"3.0.0","scheme":"xyz","contract_version":"tg26-v1","crs":"EPSG:3857","tiles":["/tiles/petropavl/{z}/{x}/{y}.png?run_id=synthetic-large-utm42&data_kind=synthetic_test&layer=classes&tile_size=256"]}
```

Это сокращённый пример структуры, не полный ответ. По умолчанию URLs относительны
к API origin и не зависят от пользовательского Host header. Для reverse proxy
или другого origin задайте доверенный `XYZ_PUBLIC_BASE_URL`, включая prefix,
без credentials/query/fragment. Сервер не запрашивает этот URL.

## Слои, palette и научная семантика

`classes` читает зарегистрированный `maps/classes.tif`, `rf_score` —
`maps/rf_score.tif`; оба требуют зарегистрированного `maps/valid.tif` того же run.
Нет строк assets — слой не рекламируется в Layers; нет самого результата — 404.
Повреждённый/недоступный зарегистрированный asset даёт 503, а не фиктивный слой.

Palette и шесть границ берутся из пяти `class_statistics` конкретного run,
которые TG-24 связал с сохранённой classification при ingestion. Отдельных
TG-26 Jenks thresholds нет. Class 1…5: Very low, Low, Moderate, High, Very high.
Интервалы `[0,b1], (b1,b2], …, (b4,1]`; внутренний threshold относится к нижнему
классу. Legend возвращает inclusion flags и сохранённые цвета без переобучения.

Категориальный слой: nearest при warp и resize, COG overviews TG-22 должны быть
NEAREST. Дополнительные классы или смешанные RGB не создаются. Continuous RF
score: bilinear warp/resize с AVERAGE overviews TG-22; для отображения его
интерполированные значения окрашиваются по той же сохранённой classification.
RF sampling score **не является калиброванной вероятностью будущего паводка**.

NoData, valid=0 и клетки вне реального footprint прозрачны (RGBA 0,0,0,0),
а не Very low. Корректный XYZ вне покрытия возвращает прозрачный PNG 200.
Отсутствующий результат/слой не заменяется прозрачным «успешным результатом».
Reader получает только single-band GTiff с проверенными CRS/affine/shape,
dtype/NoData и COG layout; GCP override не допускается. EPSG:3857 target TMS
обрабатывает исходные UTM CRS и rotation средствами rio-tiler/GDAL.

На низких zoom один экранный pixel объединяет большую территорию; nearest
overview выбирает представителя, не большинство/площадь класса. Небольшие
NoData islands или классы могут визуально исчезать. RF score bilinear/average
не является analytical pixel score. Для точной оценки используйте Explain
на base-resolution и Summary для площадей; не рассчитывайте площади по PNG.
При native/detail zoom categorical tile проверен на совпадение с исходной
клеткой и Explain. Больший zoom не добавляет научной точности к 30 m grid.

## Кеш и ресурсы

PNG cache — in-memory LRU с max bytes и max entries, mutex и bounded in-flight
dictionary. Одинаковый concurrent miss вычисляется один раз, остальные получают
его Future. Ошибки не кешируются. Key включает data_kind и все result identities,
bundle/asset/mask SHA, path/file signatures, raster metadata/grid, palette/breaks,
layer/resampling, z/x/y, tile_size, PNG format/compression и contract version.
HTTP ETag учитывает identity key и полные PNG bytes.

Resolver TG-25 вызывается перед **каждым** hit и 304. Новый SHA/signature/URI,
mask, grid или palette меняют ключ; отсутствующий/повреждённый файл не выдаётся
из старого кеша. Hash cache TG-25 повторно проверяет SHA при изменении signature.
Проверки file signatures выполняются также после rendering/lookup.

Render misses выполняет bounded ProcessPoolExecutor с multiprocessing spawn.
По умолчанию четыре процесса, один последовательный Reader slot на процесс,
до двух открытых DatasetReader (layer/mask) в каждом. Общий PNG cache находится
в родительском API process; DB pool не переносится в дочерние процессы.
Software initialization всех workers заканчивается до readiness, без открытия
растра или предварительного rendering. Это уменьшает конкуренцию Python/GDAL
при 20 клиентах. Первое чтение COG остаётся частью cold HTTP measurement.

При смене asset/version/signature старые Readers закрываются. При shutdown
закрываются и внешние dataset handles: Reader.close не владеет переданным
dataset. Lifespan ожидает завершения process pool; parent watcher завершает
дочерний процесс и при аварийной смерти родителя. Child settings не содержат
DB DSN. Задания передают минимальные identities/grid/asset metadata и доверенные
проверенные пути, без provenance или внутренних DB PK.

GDAL block cache ограничен 32 MB на процесс; warp memory — 32 MB на rendering,
output ≤512×512. По умолчанию 4 render processes (до 8 открытых TIFF), PNG cache
64 MB/512 entries и до 64 различных pending cache keys/render jobs. Byte accounting кеша
включает payload и фиксированный per-entry overhead; process RSS дополнительно
включает библиотеки каждого процесса, buffers, DB pool и Python objects. Это bounded application
resources, не hard OS memory sandbox. При перегрузке — 503 tile_busy.

Response headers: ETag, X-Tile-Cache (HIT/MISS/COALESCED), X-Data-Kind,
X-Run-ID (percent-encoded), X-Model-ID, X-Grid-SHA256, X-Classification-ID.
If-None-Match поддерживает strong/weak lists и `*`; unchanged verified PNG — 304.
Pinned real run: `public, max-age=3600, immutable`. Latest и synthetic:
`private, max-age=0, must-revalidate`. Metadata остаются no-store. Errors —
no-store, единый error envelope TG-25. Origin учитывается через Vary/CORS.

Production artifacts и metadata должны быть immutable; публикация изменений —
новый run. HTTP immutable не обещает мгновенно отозвать уже закешированный
браузером неправомерно изменённый старый run. Защита не предполагает противника
с правом одновременно переписывать mount, inode/time metadata и DB registry.
Пул может держать открытый immutable файл до переиспользования slot/shutdown;
при переносе/retention это учитывается, особенно на Windows.

## Настройки и запуск

Все переменные — `FLOOD_API_...`, как у TG-25. Новые suffixes:

| Настройка | Default | Ограничение |
|---|---|---|
| XYZ_MIN_ZOOM / XYZ_MAX_ZOOM | 0 / 18 | 0…24, min ≤ max |
| XYZ_TILE_SIZES | `[256,512]` | Unique subset 128/256/512, включает default 256 |
| XYZ_CACHE_BYTES | 64000000 | 0…256000000; 0 отключает хранение PNG |
| XYZ_CACHE_ENTRIES | 512 | 0…4096 |
| XYZ_RENDER_WORKERS | 4 | 1…16 rendering processes на один API worker |
| XYZ_PUBLIC_BASE_URL | пустой | Относительные URLs либо доверенный HTTP(S) base |

Сохраняются DATABASE_URL (SELECT-only LOGIN), RASTER_ROOTS (JSON list),
CORS_ORIGINS, ALLOW_SYNTHETIC=false, DB/query/hash-cache ограничения TG-25.
Synthetic требует одновременно server opt-in и `data_kind=synthetic_test`.
Invalid environment values не отражаются в Settings error repr.

```powershell
pip install -r requirements.txt
pip install -e .
uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

DSN и секреты передаются приватно через environment/pgpass; пароли не задаются
в CLI/history и не добавляются в Git. URI должны соответствовать runtime path;
Linux container читает canonical `file:///artifacts/...`, а не Windows `file:///C:/...`.
Перенос старых URI — отдельная контролируемая операция storage.

```powershell
docker compose run --build --rm migrate
docker compose --profile api up --build -d api
docker compose --profile api ps
```

Compose сохраняет project name, db/migrate и postgis_data TG-24. В тот же API
image установлены tile dependencies; filesystem/artifact mount read-only,
UID 10001, cap_drop ALL, no-new-privileges, порт на 127.0.0.1, прежний healthcheck.
TLS и публичный ingress относятся к deployment; этот task не публикует сервер.

| Status | Значение |
|---|---|
| 200 | Metadata или PNG, включая прозрачный tile вне покрытия |
| 304 | Проверенный tile не изменился |
| 403 | Synthetic server opt-in отключён |
| 404 | Нет результата или зарегистрированного слоя |
| 422 | City/layer/query/XYZ/zoom/tile_size вне контракта |
| 503 | DB/role/asset/integrity/rendering unavailable, resource capacity |
| 500 | Безопасная непредвиденная ошибка TG-25 envelope |

## Безопасность и расширение

Нет client URL, expressions, VRT input или raw source URI в ответах. Resolver
отклоняет https/s3/VSI/UNC/relative paths, traversal, symlinks/reparse points,
не-TIFF и выход из roots. Explicit GTiff dataset передаётся Reader; filename
с `.tif` не позволяет прочитать VRT. Directory/PAM sidecars и VRT Python
выключены. SQL — параметры; DB connection остаётся read-only.

Контракт будущих AHP/FR/SHAP/factor layers и Web GIS — `tg26-handoff.md`.
Слои не объявляются доступными только по имени score_space или source_files:
нужны зарегистрированные COG assets, units, accepted display protocol и tests.
Frontend, обучение и реализация TG-32 не входят в TG-26.
