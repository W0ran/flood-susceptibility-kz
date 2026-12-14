# TG-25 — REST API Flood Susceptibility KZ

Реализация на базе `origin/TG-24-postgis`, commit
`019ca99e815e047bfc67035c98f2f7866fdaba65`. Ветка `TG-25-fastapi`.
Критерии публичной [Taiga US-25](https://tree.taiga.io/project/yerkosh-flood-susceptibility-kz-diploma/us/25)
не удалось прочитать: API проекта вернул `NotAuthenticated`. Основание объёма:
пользовательское задание, `prototype/README.md`, контракты TG-22/TG-24 и
`docs/requirements.md`. Taiga не изменялась.

## Семантика и архитектура

`class_1_rf_score` — **некалиброванный class-1 RF sampling score**.
Это не вероятность будущего паводка. SHAP base и signed contributions имеют
единицу этого score. Пять классов: 1 Very low, 2 Low, 3 Moderate, 4 High,
5 Very high. Интервалы `[0,b1], (b1,b2], …, (b4,1]`; внутренний порог относится
к нижнему классу. Границы/цвета берутся из сохранённой classification TG-22.

Реального обучения RF и принятых результатов пока нет. API не запускает
обучение, inference, SHAP или ingestion, не загружает `joblib` и не создаёт
научные данные. Тесты используют исключительно `synthetic_test`; synthetic
бандлы и их программные производные не являются результатами городов.

```mermaid
flowchart LR
  HTTP[HTTP /api/v1] --> R[FastAPI routers + Pydantic]
  R --> S[Services: versions, scope, comparability]
  S --> P[Bounded psycopg pool]
  P --> DB[(PostgreSQL 16 / PostGIS 3.5)]
  S --> C[RasterStore: allowlist, SHA-256, window cache]
  C --> F[Immutable local COG / SHAP GeoTIFF]
```

`src/api/config.py` — environment configuration; `schemas.py` — публичные
контракты; `routers.py` — HTTP; `services.py` — выбор результата и семантика;
`database.py` — пул и read-only транзакции; `rasters.py` — безопасный lookup;
`errors.py`/`main.py` — lifecycle, ошибки, CORS, request ID;
`benchmark.py` — действительные HTTP измерения. Синхронные handlers работают
в thread pool FastAPI; ресурсы пула открываются/закрываются через lifespan.

Каждый запрос использует `REPEATABLE READ, READ ONLY`. Пул ограничен числом
соединений и ожидающих запросов, SQL — statement timeout. API проверяет, что
DB role не superuser, не owner схемы/таблиц и не имеет эффективных прав
изменения flood-таблиц или CREATE в flood. Owner/ingestor для API отклоняются
с `503 unsafe_database_role`. Это дополняет SELECT-only PostgreSQL grants.

## Общие правила контракта

- Базовый путь `/api/v1`. Изменения несовместимого контракта требуют `/api/v2`.
- Только GET. OpenAPI `/openapi.json`, Swagger `/docs`, ReDoc `/redoc`.
- Город: `petropavl`, `oral`, `kulsary`, `atyrau` из канонического справочника
  TG-24/`config/cities.yaml`. Astana из старого UX-примера не входит в этот MVP.
- `data_kind=real` по умолчанию. `synthetic_test` требует одновременно явного
  query parameter и серверного `FLOOD_API_ALLOW_SYNTHETIC=true`; иначе `403`.
  Параметр действует на все запросы к БД, включая границы и версии.
- `run_id` выбирает неизменяемый результат. Без него берётся последний по
  `(created_at DESC,run_pk DESC)` в городе и data_kind. Это выбор последней
  опубликованной записи, не утверждение о её научном превосходстве.
- Run/boundary version identifiers: 1–128 ASCII букв, цифр, `_ . : -`.
  Coordinates — конечные WGS84 `lon [-180,180]`, `lat [-90,90]`, always_xy.
  Boundary ID — положительное bigint. Неизвестные query fields отклоняются.
- `version` содержит `city`, `run_id`, `data_kind`, `model_id`, `split_id`,
  `grid_id`, `grid_sha256`, `classification_id`, `output_space`, `score_semantics`,
  `bbox` и список доступных `boundaries`. Hash identities сохраняются из TG-24.
  `bbox` — WGS84 extent **расчётной сетки**, не административная граница.
- У каждого boundary есть `boundary_id`, `boundary_kind`, `admin_code`, `name`,
  `version`; это только загруженные административные границы с coverage.
  AOI/буфер не превращается в район. В одном version возвращаются первые
  200 boundaries; `boundaries_truncated=true` предупреждает об ограничении.
  Более крупный каталог требует отдельного будущего pagination-контракта.
- URI, credentials, произвольные metadata, пути факторов/модели, геометрии и
  внутренние PK результата не входят в ответы. Source provenance остаётся
  в защищённом storage для аудита.

## Endpoints

| GET | Параметры | Успех | Отсутствие/конфликт |
|---|---|---|---|
| `/api/v1/cities` | `data_kind` | 200, массив четырёх городов | Нет результатов: `status=no_results`, `results=[]` |
| `/api/v1/summary` | `city`, optional `run_id`, `boundary_id`, `data_kind` | 200, пять классов, площади, доли и scope | 404 no_results/boundary_unavailable |
| `/api/v1/explain` | `lat`, `lon`, optional `city`, `run_id`, `boundary_version`, `data_kind` | 200, score/class и пиксельные SHAP | 404 no_results/outside_coverage/nodata; 409 ambiguous_result/explanation_unavailable |
| `/api/v1/compare` | `cities`, optional `runs`, `boundary_ids`, `data_kind` | 200, `comparable=true`, summaries | 409 incomparable_results; 422 invalid_comparison |
| `/api/v1/export/{city}` | optional `format`, `layer`, `run_id`, `data_kind` | 200, существующий GeoTIFF | 501 PDF TG-27; 404 no_results; 503 asset_unavailable |
| `/health` | — | 200 alive | Не обращается к БД/научным данным |
| `/ready` | — | 200 ready | 503 БД, role, ledger/schema/PostGIS недоступны |

### Cities

```bash
curl -s http://127.0.0.1:8000/api/v1/cities
```

Объект города: `id`, `name` (en/ru/kk), `region`, `status`, `results`,
`results_truncated`. Не более 20 последних results на город. Исторический
`run_id` остаётся доступен напрямую. Если реальные результаты отсутствуют,
API честно возвращает четыре справочных города с пустыми results.
Полный фактически полученный пример — `cities_real` в
[`tg25-http-examples-synthetic.json`](tg25-http-examples-synthetic.json).

### Summary

```bash
curl -i 'http://127.0.0.1:8000/api/v1/summary?city=petropavl'
curl -s 'http://127.0.0.1:8000/api/v1/summary?city=petropavl&run_id=synthetic-maps-v1&data_kind=synthetic_test'
```

Первый запрос без принятых реальных результатов даёт `404 no_results`.
Второй допустим только в отдельном synthetic-enabled окружении.
Для района добавьте `boundary_id` из `version.boundaries`.

Ответ: `version`, `scope=analysis_domain|administrative`, `boundary|null`,
`domain_cells`, `valid_cells`, `valid_area_m2`, `classes[5]`,
`high_very_high_share`. Класс содержит `class_id`, `name`, `lower_bound`,
`upper_bound`, inclusion flags, `colour`, `pixel_count`, `area_m2`,
`share_valid_area` (доля 0–1). Площадь — count × projected pixel area,
pixel-centre / all_touched=False. Overlapping boundaries нельзя складывать
как непересекающиеся площади. High+Very high share не является flood capture.

Без boundary scope относится к analysis domain. Административная статистика
города требует настоящего `boundary_kind=city`, района — `district`.
Для coverage=0 возвращаются пять нулевых классов и `share_valid_area=null`,
`high_very_high_share=null`; это отсутствие покрытия.

### Explain

```bash
curl -i 'http://127.0.0.1:8000/api/v1/explain?city=petropavl&lat=54.87&lon=69.15'
```

Это пример формы запроса, не свидетельство результата в указанной точке.
Без real outputs ожидается `404`. Для воспроизведения synthetic success
используйте координаты и run из сохранённого `explain` в JSON примеров.

Lookup: WGS84 → CRS результата → inverse affine → floor(row/column) →
конкретная ячейка valid/score/classes/base/signed feature TIFF. Base-resolution
COG читается без overview, интерполяции или resampling. Правый/нижний край
растра исключён правилом индексации; значение ячейки постоянно внутри неё.
Проверяются grid, single band, NoData, valid=1, finite score [0,1], согласие
класса с rule и согласие maps/SHAP score. Карты TG-22 — COG; SHAP export TG-22
также допускает обычный геопривязанный GeoTIFF, с той же строгой сеткой.

Проверяется `abs(base + sum(phi) - score) <= export_atol + rtol*abs(score) + 1e-10`.
Допуски берутся из принятого SHAP bundle, не подбираются API. Несогласованность
даёт `503 inconsistent_artifact`. Районные средние не используются.

Ответ включает `row`, `column` (zero-based), `score`, `class_id`, `class_name`,
`base_value`, `factors[{name,shap,importance,share_percent,unit}]`,
`additivity_error`, `additivity_tolerance`. `importance=abs(phi)`,
`share_percent=100*abs(phi)/sum(abs(phi))`; при всех нулевых phi все shares=0.
Signed contributions сохраняют направление влияния на score. Исходные значения
факторов не реконструируются: TG-24 не регистрирует их как доступные raster assets.

Без city рассматривается последний выбранный run каждого города; при
нескольких покрывающих сетках — `409 ambiguous_result`, требуется city.
`boundary_version` необязателен. Без него `boundary_status=not_requested`;
с ним: inside/boundary/ambiguous/outside/missing_boundaries и все совпадения
выбранного города. Неоднозначность не разрешается произвольным районом.
Missing boundaries и outside не означают отсутствие паводковой подверженности.

### Compare

```bash
curl -i 'http://127.0.0.1:8000/api/v1/compare?cities=petropavl,oral'
# Два района одного города: подставьте действительные IDs из Cities/Summary.
curl -i 'http://127.0.0.1:8000/api/v1/compare?cities=petropavl,petropavl&boundary_ids=1,2'
```

2–4 различные selections, CSV в одном порядке. `runs` — отдельный run_id для
каждой позиции; без него latest. `boundary_ids` — положительный ID для каждой
позиции; без него analysis domains. Смешивание административных и расчётных
scopes не допускается. Ошибочные количества/дубликаты/города — `422`.

Требуются одинаковые data_kind, model/split/classification/output space,
feature schema, experiment scope, SHAP assumptions/background IDs/hash,
площадь и единицы ячейки. Административные selections имеют одинаковые
boundary kind/version; coverage>0. Разные UTM zones сами по себе не препятствие,
но площадь должна быть метрической и сопоставимой.

Для **разных immutable results** дополнительно нужен ровно один операторски
принятый `FLOOD_API_COMPARISON_PROTOCOLS`: id, data_kind, approval_reference,
список точных `bundle_sha256` из storage. Он фиксирует принятие общей процедуры
domain/valid-mask, научных условий и административного сопоставления. Это
декларация ответственного исследователя, не автоматическое научное доказательство.
API не принимает approval через HTTP. Для районов одного run общий raster
domain известен из одного immutable результата. При отсутствии принятого
протокола или несовместимости возвращается `409`, без графика сомнительных чисел.

Успех: `{comparable:true, protocol:..., items:[ComparisonItem,...]}`. Существующий
envelope и поля Summary сохранены. В каждом item дополнительно присутствуют
`city` и `class_share` из исходного draft-контракта prototype: ключи
`very_low`, `low`, `moderate`, `high`, `very_high`, доли 0–1 прямо из пяти классов.
В отличие от draft-массива, envelope сохраняет protocol и version/scope для
проверки сопоставимости и воспроизводимости. Старый illustrative Astana не
добавляется в канонический справочник.

`shap_status=available` и `shap_statistics` передают **существующие** TG-24
aggregates выбранного run и `boundary_id` (NULL для analysis_domain): scope,
boundary_id, domain_cells/valid_cells/valid_area_m2, mean_base, mean_score,
`features[{feature_id,signed_mean,mean_absolute,unit}]`.
Features упорядочены по mean_absolute убывающе, ties — по feature_id.
Signed mean и mean absolute взяты отдельно из БД: `mean(abs(phi))` не подменяется
`abs(mean(phi))`; mean_base + сумма signed_mean соответствует mean_score.
Единица — `class_1_rf_score`, не калиброванная вероятность паводка.

Если агрегата в TG-24 нет, выдаются `shap_status=unavailable`,
`shap_statistics=null`; доступные class shares остаются в сравнении. API не
восстанавливает недостающие агрегаты, не подставляет другой scope, нули или
synthetic results. Внутренние summary_id, provenance, URI и пути не выдаются.
Проверки контрактов не подтверждают AUC, калибровку или научную пригодность
сравнения разных городов без принятого протокола.

### Export и граница TG-27

```bash
curl --fail 'http://127.0.0.1:8000/api/v1/export/petropavl?format=geotiff&layer=classes' -o classes.tif
curl -i 'http://127.0.0.1:8000/api/v1/export/petropavl?format=pdf'
```

`format=geotiff` (default), `layer=classes|rf_score|valid` (default classes):
поток существующего проверенного файла из maps bundle. Сохранены CRS,
transform, pixels, NoData, SHA-256. Нет повторного расчёта, clipping или
переклассификации. `Content-Type=image/tiff`, attachment, Content-Length,
ETag=SHA-256, `X-Data-Kind`, `X-Model-ID`, `X-Classification-ID`, `X-Run-ID`
(percent-encoded). Range/HEAD и conditional ETag не реализованы; GET скачивает
целый файл. Отсутствующий real result даёт 404 до создания download.

`format=pdf`: после выбора существующего результата —
`501 pdf_export_not_implemented`. Действующего PDF job/фиктивной ссылки нет.
TG-27 получает versioned Summary/Explain/Compare и этот extension point для
отчёта. Экспорт PDF и новая инфраструктура фоновых задач в TG-25 не реализованы.

## Ошибки и эксплуатационные ответы

```json
{"error":{"code":"no_results","message":"No result matches the selected city and version","request_id":"<32 hex characters>"}}
```

| HTTP | Значение |
|---|---|
| 200 | Успешный ответ, включая пустой каталог результатов |
| 403 | Synthetic access отключён сервером |
| 404 | Нет результата/coverage/валидной ячейки/статистики границы; неизвестный route |
| 405 | Метод не поддержан; тот же error envelope |
| 409 | Ambiguous result, SHAP отсутствует, comparison несовместим |
| 422 | Некорректные/лишние параметры, NaN/Inf, неподдерживаемый identifier |
| 500 | Безопасная непредвиденная ошибка без traceback/driver details |
| 501 | PDF относится к TG-27 |
| 503 | БД/pool/role/schema/asset недоступны; integrity/consistency failure |

Все ответы имеют сгенерированный сервером `X-Request-ID`, `nosniff`,
`Cache-Control: no-store`; ошибки не отражают ввод, DSN или локальные пути.
CORS выдаёт headers только явно перечисленным origins, без credentials.
На уровне reverse proxy возможны отдельные транспортные ограничения/ответы.

## Конфигурация

Переменные имеют префикс `FLOOD_API_`. DSN хранится как SecretStr, не печатается.
Списки и объекты в environment передаются JSON; `.env` автоматически не читается
Python-приложением, а Compose использует его для подстановки своих параметров.

| Суффикс | Default | Назначение |
|---|---|---|
| DATABASE_URL | пустой | Приватный libpq DSN SELECT-only LOGIN role |
| RASTER_ROOTS | `[]` | Существующие разрешённые локальные каталоги |
| CORS_ORIGINS | `[]` | Явные HTTP(S) origins; wildcard запрещён |
| ALLOW_SYNTHETIC | false | Явное разрешение synthetic для тестового развёртывания |
| COMPARISON_PROTOCOLS | `[]` | Принятые протоколы для immutable bundle hashes |
| POOL_MIN / POOL_MAX | 1 / 8 | 1…16 / 1…32, min ≤ max |
| POOL_TIMEOUT | 2 s | 0…10 s, max 32 ожидающих requests |
| STATEMENT_TIMEOUT_MS | 2000 | 100…10000 ms |
| ASSET_CACHE_SIZE | 256 | До 1024 проверенных file signatures; 0 отключает |
| TILE_CACHE_BYTES | 32000000 | До 128 MB данных+масок, дополнительно max 1024 окон; 0 отключает |
| MAX_ASSET_BYTES | 20000000000 | Максимальный размер одного зарегистрированного TIFF |

Первый доступ проверяет SHA-256 всего файла. Hash cache привязан к path, SHA,
device/inode/size/mtime_ns/ctime_ns. Window cache хранит только base-resolution
окна до 128×128, с ключом hash+signature+bundle+grid+window, без открытых GDAL
handles. При изменении файла ключ меняется, SHA проверяется заново. Размер
лимитирует payload/mask; служебные объекты Python имеют дополнительный overhead.
Для каждого запроса сохраняются проверки путей и file signatures. Cold hash
scan больших файлов может существенно превышать 500 ms; warm synthetic
benchmark не характеризует этот случай.

## Запуск локально и в Compose

```bash
python -m venv .venv
# activate .venv; Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .
# Set FLOOD_API_DATABASE_URL privately; do not pass passwords in CLI/history.
uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --no-access-log
curl -i http://127.0.0.1:8000/health
curl -i http://127.0.0.1:8000/ready
```

DB role: оператор применяет пример `docs/tg24-roles.example.sql` и предоставляет
отдельному LOGIN только flood_reader. Пароль задаётся приватно вне Git.
Owner credentials остаются только у миграций/оператора. Не используйте
`TG24_TEST_DATABASE_URL`/`TG25_TEST_DATABASE_URL` для рабочей БД.

Для Compose сохранены project name `flood-tg24`, исходный db service, migrate,
порт DB и `postgis_data` volume. API opt-in profile `api`; остальные команды
TG-24 не требуют конфигурации API. Подготовьте `.env` из example, реальный
SELECT-only DSN с `host=db`, существующий `API_ARTIFACTS_DIR` и разрешённые roots:

```bash
docker compose run --build --rm migrate
docker compose --profile api up --build -d api
docker compose --profile api ps
docker compose stop api
```

API работает непривилегированным UID 10001, root filesystem и artifact bind
read-only, cap_drop ALL, no-new-privileges, ограниченный tmpfs. Порт привязан
к 127.0.0.1. Для публичного размещения TLS/reverse proxy относятся к deployment.
Production plaintext HTTP наружу этим Compose не публикуется.

URI должны соответствовать **пути внутри контейнера**. При новом ingestion
используйте принятые canonical `file:///artifacts/maps/<run>`,
`file:///artifacts/shap/<run>` URI через TG-24 `--maps-base-uri/--shap-base-uri`,
а bundle-файлы разместите в том же layout immutable mount. Исторические
Windows `file:///C:/...` нельзя прочитать из Linux mount без отдельного
контролируемого переноса storage; API не переписывает историю/URI автоматически.
Дополнительные mounts объявляйте read-only и добавляйте в RASTER_ROOTS.

Remote https/s3 assets, UNC, userinfo, query/fragment, traversal, symlink,
Windows reparse points, не-TIFF/не-обычные файлы и выход из roots запрещены.
Только GTiff driver; VRT Python и GDAL directory/PAM sidecars выключены.
Корни должны быть операторски неизменяемыми: runtime hash/stat cache не является
защитой от привилегированного противника, одновременно меняющего mount/files.

## Проверка и передача

Команды и фактические результаты — [`tg25-verification.md`](tg25-verification.md).
Контракты TG-26…31 — [`tg25-handoff.md`](tg25-handoff.md).
TG-25 не реализует tiles, frontend, geocoding, PDF generator, обучение,
scientific validation, public deployment или мониторинг остальных задач.
