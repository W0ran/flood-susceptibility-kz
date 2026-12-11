# TG-24: PostgreSQL/PostGIS

TG-24 хранит завершённые результаты TG-22, версии административных границ,
пяти классов susceptibility и SHAP. HTTP-сервер и UI относятся к TG-25/TG-26.
Актуальный Taiga API вернул `NotAuthenticated`; реализация следует критериям
пользовательского задания и `docs/tg22-integration.md` на базе `e7afde8`.

## Семантика и архитектура

PostgreSQL 16 + PostGIS 3.5; образ закреплён по digest в `compose.yaml` и CI.
COG остаются в неизменяемом файловом/объектном хранилище, БД содержит ссылки,
SHA-256, размеры, CRS/affine/shape/NoData/units, исходные metadata и агрегаты.
Пиксельные SHAP contributions доступны через отдельные signed factor TIFF;
в таблицах находятся их signed mean и mean absolute по расчётному домену и
загруженным версиям административных полигонов. Бинарный `model.joblib`
проверяется как последовательность байтов и никогда не десериализуется.

`class_1_rf_score` — некалиброванный class-1 RF sampling score. Он не означает
вероятность будущего затопления. SHAP phi/base имеют единицу этого score;
signed mean и mean absolute не взаимозаменяемы. `score_spaces` отдельно
регистрирует `ahp_index`, `fr_index`, `calibrated_probability`; их ingestion
не реализован TG-24 и никакие результаты для этих методов не создаются.
Калибровка потребует отдельного принятого протокола и provenance.

Seed содержит только справочник `petropavl`, `oral`, `kulsary`, `atyrau` из
`config/cities.yaml`. Административные полигоны не создаются из `urban_bbox`,
буфера или AOI. `grids.footprint` означает охват расчётной сетки; SHAP
`scope=analysis_domain` — агрегат внутри этого охвата, даже если TG-22
называет исходную строку `city_domain`. Для геометрии официального города
нужен самостоятельный `boundaries.boundary_kind=city` с источником и версией.

## ER-диаграмма

```mermaid
erDiagram
    cities ||--o{ boundaries : has_versions
    cities ||--o{ grids : has_analysis_grids
    score_spaces ||--o{ models : defines_semantics
    models ||--o{ runs : produces
    grids ||--o{ runs : locates
    classifications ||--o{ runs : classifies
    runs ||--|{ assets : references
    runs ||--|{ class_statistics : has_five_classes
    runs ||--o{ boundary_coverage : intersects
    boundaries ||--o{ boundary_coverage : defines_area
    boundary_coverage ||--|{ boundary_classes : has_five_classes
    runs ||--o{ shap_summaries : explains
    boundaries o|--o{ shap_summaries : optional_administrative_scope
    shap_summaries ||--|{ shap_contributions : groups_features
```

| Таблица | Назначение / ключи |
|---|---|
| `schema_migrations` | Имя SQL-миграции, SHA-256 точных байтов, время применения |
| `cities` | Канонический `city_id`, названия en/ru/kk, регион; без вымышленных границ |
| `boundaries` | Identity PK; UNIQUE city/data_kind/kind/admin_code/version; source URI/hash, license, normalized geometry hash; MultiPolygon EPSG:4326 |
| `score_spaces` | Разрешённые пары method/output_space и их научная интерпретация |
| `models` | PK data_kind/model_id/split_id; порядок и единицы факторов; output_space FK |
| `grids` | PK data_kind/city_id/grid_id; fingerprint CRS/affine/shape и отдельный footprint |
| `classifications` | PK data_kind/classification_id; полное versioned Jenks правило с fitting provenance |
| `runs` | Identity PK; UNIQUE data_kind/city_id/run_id; composite FK модели/сетки/классификации, три manifest hashes, полный provenance/versions, coverage, m² |
| `assets` | PK run/bundle/filename; карты, SHAP, training и completion, URI/hash/size/role/unit/raster metadata |
| `class_statistics` | PK run/class 1–5; интервалы, inclusion rules, palette, count/m²/share_valid_area |
| `boundary_coverage` | PK run/boundary; raster domain/valid counts; composite FK исключает смешение city/data_kind |
| `boundary_classes` | PK run/boundary/class 1–5; counts; площадь и share вычисляются из run pixel area/coverage |
| `shap_summaries` | scope analysis_domain или administrative; model/grid через run, версия полигона через FK; coverage/base/score/provenance |
| `shap_contributions` | PK summary/feature; signed mean и отдельный mean_absolute, unit=class_1_rf_score |

GiST: `boundaries.geom`, `grids.footprint`. B-tree: фильтры границ и версий,
история результатов по city/data_kind/model. Геометрии проходят NOT EMPTY,
ST_IsValid, SRID/type и проверку WGS84 extent. Float domains исключают NaN/Inf.
Deferred constraint triggers проверяют при commit наличие пяти классов, сумму
counts, m²/fractions, интервалы/имена classification, completeness факторов
SHAP, additivity и покрытие. Проверяются обе стороны переноса строки между
родителями. Composite FK разделяют `real` и `synthetic_test`.

## Запуск одной командой

Нужны работающий Docker Engine и Compose. Скопируйте `.env.example` в `.env`
и замените placeholder локальным случайным паролем. Настоящие секреты нельзя
добавлять в Git. Из корня репозитория:

```bash
docker compose run --build --rm migrate
```

Команда запускает `db`, ждёт healthcheck, собирает лёгкий migration container
и применяет SQL; завершённый контейнер миграций удаляется, БД продолжает
работать. Повторная команда безопасна и возвращает `{"applied": []}`.
Порт по умолчанию `127.0.0.1:55424`; persistent volume —
`flood-tg24_postgis_data`. Имена БД/пользователя/порт настраиваются в `.env`.
Для второго экземпляра задайте другой Compose project (`-p`) и порт.

```bash
docker compose ps
docker compose stop db
docker compose start db
```

`docker compose down` сохраняет volume. Удаление volume не является обычной
командой эксплуатации и удалит историю; в инструкцию запуска оно не входит.
Изменение пароля `.env` не меняет пароль уже инициализированной PostgreSQL БД.
Образ миграций содержит только psycopg и storage CLI; ingestion/benchmark
запускаются в полном Python-окружении проекта.

## Миграции и доступ

```bash
pip install -r requirements.txt
pip install -e .
# Задайте FLOOD_DATABASE_URL приватно либо используйте libpq PG* env.
python -m src.storage migrate
```

Пример DSN без пароля: `host=127.0.0.1 port=55424 dbname=flood user=flood_owner`.
Пароль передаётся через `PGPASSWORD`/приватный pgpass, не CLI argument.
URI-пароли требуют URL encoding; libpq keyword DSN избавляет от этой проблемы.
CLI не печатает driver exception/DSN при ошибках подключения.

Миграции лежат в `src/storage/migrations/NNN_name.sql`, включены как package
data. Advisory transaction lock сериализует запуски; checksum drift,
неизвестная миграция или нарушенный порядок вызывают ошибку. Все pending SQL
и ledger INSERT выполняются в одной транзакции. Применённые файлы не
редактируют: новые изменения добавляют следующей миграцией. Автоматического
destructive downgrade нет. `.gitattributes` закрепляет LF для SQL-миграций,
чтобы Windows autocrlf не менял их checksum при новом checkout.
Первая миграция требует права CREATE EXTENSION
postgis; у локального Compose owner оно есть. Production runtime не должен
использовать owner/superuser: пример минимальных ролей в
[`tg24-roles.example.sql`](tg24-roles.example.sql), применяется оператором
отдельно, без секретов в SQL. Read-only TG-25 получает только SELECT.

`.gitignore` исключает `.env*` (кроме example), pgpass, dumps/backups, pgdata,
локальные artifacts и model pickle. `.dockerignore` разрешает в контекст
только migration source и requirements; `.env` и данные в image не попадают.
Резервное копирование volume/объектного хранилища и проверка восстановления
относятся к эксплуатации, не заменяются миграциями.

## Ingestion TG-22

Обязательны complete RF training и maps bundles; SHAP spatial bundle
опционален. Пример с файлами, произведёнными pipeline:

```bash
python -m src.storage ingest runs/maps-v1 --training runs/rf-v1 \
  --expected-grid registry/petropavl-grid-v1.json \
  --shap runs/shap-v1 --boundary-version accepted-boundaries-v1
```

Независимое описание сетки должно быть взято из принятого shared-pipeline
registry, а не восстановлено из загружаемых metadata. Формат:

```json
{
  "city_id": "petropavl",
  "grid_id": "synthetic-example-grid",
  "crs": "EPSG:32642",
  "transform": [30, 0, 400000, 0, -30, 5700000],
  "shape": [12, 4]
}
```

Это **synthetic software example**, не принятая сетка Петропавловска.
Проверка геометрии сама по себе не доказывает правильность названия города.
Approved registry и административные источники остаются внешними входами.

Проверки выполняются над частными временными snapshots всех трёх bundles:

1. Обычные файлы, отсутствие symlink/subdirectory и неожиданных pickle;
   строгий JSON без duplicate keys/NaN/Inf, manifest и final COMPLETE;
   полный file set и SHA-256 каждого payload и manifest.
2. TG-22 `_verify_training_bundle`, `verify_maps`, `load_breaks`,
   `validate_spatial` повторно используются без `load_model`/`joblib.load`.
   Training binary hash связывает `model_id`; canonical split hash и CSV
   сверяются с metadata; feature order/units и experiment совпадают.
3. Канонический city, run/grid/model/split/classification identity; источник
   SHAP связан с maps manifest/context; фиксированная классификация сохраняет
   fitting provenance, cross-model reuse требует уже записанного approval.
4. Metric projected CRS, реальная affine/shape и grid fingerprint сверяются
   с registry. COG layout/overview pixels/lossless values, dtype/NoData,
   valid mask, score range, классы 1–5, интервалы и units проверяются TG-22.
   CSV/legend/count/area/share сверяются с raster-derived statistics.
5. SHAP additivity и saved summaries перепроверяются по растру; signed phi
   не превращаются в probability. Summary использует grouped original features,
   mean absolute вычисляется после signed one-hot grouping.
6. Все DB INSERT выполняются атомарно под advisory lock. Повторный fingerprint
   возвращает прежний run_pk; конфликт того же data_kind/city/run_id — ошибка,
   без overwrite. Одновременные повторные загрузки дают ровно один run.

Source hashes, версии пакетов и training configuration сохраняются целиком.
Файлы исходных факторов при ingestion не загружаются повторно; проверяется
их зафиксированная идентичность в TG-22 provenance, а не научная пригодность.
SHA-256 обнаруживает повреждение, но не доказывает авторство.

Без `--boundary-version` создаётся analysis-domain summary, без вымышленных
районов. С версией границ классы пересчитываются для каждого полигона;
SHAP также пересчитывается, если supplied bundle содержит contributions.
Overlaps агрегируются независимо; их площади нельзя безусловно суммировать.
Используется pixel-centre / `all_touched=False`, clipping к raster footprint,
площадь = count × abs(affine determinant), м². Это площадь растровых ячеек,
а не точная векторная площадь района. Вне grid domain/valid/counts равны 0,
mean SHAP и доли valid area — NULL; это отсутствие покрытия.

По умолчанию URI ссылаются на оригинальные `file://` bundles.
Для опубликованного неизменяемого хранилища предусмотрены
`--maps-base-uri`, `--shap-base-uri`, `--training-base-uri` (`https`, `s3`,
`file`, без userinfo/query/fragment). Импортёр не загружает объекты в cloud.
Оператор обязан сохранять оригинальные bundles и проверять recorded hashes
при переносе/чтении. Повторная загрузка не меняет URI: перенос хранилища
требует отдельного контролируемого процесса. Новые артефакты или состав
границ/SHAP требуют нового run_id. Свободное место для snapshots и COG
validation proportional to raster size обязательно.

## Административные данные

```bash
python -m src.storage boundaries accepted-boundaries.geojson
```

FeatureCollection обязан явно иметь `"crs": "EPSG:4326"`; каждый Feature:
Polygon/MultiPolygon и properties `city_id`, `data_kind`,
`boundary_role: administrative`, `boundary_kind: city|district`, `admin_code`,
`name`, `version`, `source_uri`, `source_sha256`, `license`. Пустые, invalid
или выходящие за WGS84 полигоны отклоняются. Geometry hash нормализованного
WKB вычисляется импортёром; повтор версии идемпотентен, изменение — ошибка.
Новая версия сохраняет предыдущую. Объявление administrative и `real`
является заявлением владельца данных; программа не подтверждает их юридическую
или научную достоверность. Реальные административные fixtures не придуманы.

## Пространственные SQL и контракт TG-25/TG-26

Параметризованный запрос в `src/storage/queries.py` использует GiST-friendly
`&&` и `ST_Covers`: точки на границе включаются, все совпадения сохраняются.
`ST_Contains` отличает строгое попадание от границы. Выбор версии обязателен:
исторические геометрии не смешиваются. Координаты longitude/latitude WGS84
проверяются до обращения к БД, включая NaN/Inf, bool, диапазон и тип.

```sql
WITH p AS (SELECT ST_SetSRID(ST_MakePoint(69.15,54.87),4326) AS geom)
SELECT b.city_id,b.boundary_kind,b.admin_code,b.version,
       NOT ST_Contains(b.geom,p.geom) AS on_boundary
FROM flood.boundaries b CROSS JOIN p
WHERE b.data_kind='real' AND b.version='accepted-boundaries-v1'
  AND b.geom && p.geom AND ST_Covers(b.geom,p.geom);
```

Python handoff, всегда с уже открытым psycopg dict-row connection:

| Функция | Результат для будущего API |
|---|---|
| `locate(conn, lon, lat, boundary_version=..., data_kind='real')` | status inside/boundary/ambiguous/outside/missing_boundaries + все matches; district содержит parent city_id |
| `results(conn, city_id, run_id=None, data_kind='real')` | Версии run, score semantics, все пять классов и assets; отсутствие — пустой список |
| `boundary_results(conn, run_pk, boundary_id, data_kind='real')` | Пять районных classes с coverage/count/m²/share и legend; нет данных — пустой список |
| `shap_statistics(conn, run_pk, boundary_id=None, data_kind='real')` | Analysis-domain либо versioned administrative signed/absolute features, coverage/base/score/provenance |

TG-25 должен выбирать конкретные версии, ограничивать выдаваемые metadata,
использовать read-only role, отображать неоднозначность и отличать missing
boundary от точки вне покрытых административных полигонов. `outside`
не доказывает отсутствие flood susceptibility за границами исследования.
`real` — default во всех read-функциях; тестовые строки выдаются только при
явном запросе. Это разграничение протокола, не tenant-security/RLS.
TG-26 получает legend, five-class shares, flags synthetic, score semantics,
SHAP contributions и URI COG; для pixel lookup TG-25 должен прочитать
georeferenced asset и valid mask. TG-24 не создаёт pixel REST endpoint.
Сравнения городов требуют одинаковых model/background/domain/classification
протоколов. High/Very high area share не является наблюдённым flood capture.

## Проверки и benchmark

```bash
# Только новая disposable DB; тесты пересоздают schema flood.
# TG24_TEST_DATABASE_URL: DSN без опубликованного пароля
# TG24_ALLOW_SCHEMA_RESET=synthetic_test_only — обязательное подтверждение тестового назначения
python -m pytest -q
ruff check .
ruff format --check .
pip check
git diff --check
python -m src.storage benchmark --districts 10000 --queries 1000
```

Без test DSN integration tests маркируются skipped, unit tests остаются
доступны. CI предоставляет pinned PostGIS service и запускает полный pytest.
Тесты используют явно synthetic RF/SHAP/maps/геометрии, проверяют clean/repeat
migrations, checksum drift и DDL rollback, corrupted/resigned artifacts,
NoData/classes/area, FKs, версии, повторный и конкурентный ingestion,
transaction rollback и отделение real. Полный результат и технический аудит —
[`tg24-verification.md`](tg24-verification.md).

Benchmark создаёт synthetic regular polygons только внутри rollback transaction,
50 warm-up запросов и заданное число execute+fetchall; сохраняет median, p95
(nearest-rank), maximum, PostgreSQL/PostGIS versions и настоящий EXPLAIN ANALYZE
BUFFERS JSON. Планировщик не принуждается использовать индекс. Порог 100 мс
проверяется отдельно; запуск на простых synthetic прямоугольниках не подтверждает
production latency для сложных реальных границ, холодного cache и нагрузки.

## Оставшиеся зависимости

Принятые реальные границы/registry, факторы и inventory, научно принятые модели,
протокол классификации и TG-23 quality/stability metrics остаются внешними
входами. В БД не созданы фиктивные реальные результаты. Production требует
отдельных учётных записей, TLS/network/backup/retention и контроля неизменности
object storage. TG-24 реализует storage contract; FastAPI не добавлен.
