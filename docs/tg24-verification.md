# TG-24: итоговый инженерный отчёт и самостоятельный аудит

Дата: 11 декабря 2026, Asia/Qyzylorda. Реализованы PostgreSQL/PostGIS storage,
миграции, Docker Compose, ingestion, пространственные запросы, статистика
классов/SHAP и контракт чтения TG-25/TG-26. FastAPI не реализовывался.
Commit, push, PR, merge и изменения статусов Taiga не выполнялись.

## Окружение и база ветки

| Параметр | Фактическое значение |
|---|---|
| Worktree | `C:\Users\zhand\.codex\worktrees\tg24-postgis\flood-susceptibility-kz` |
| Branch | `TG-24-postgis` |
| Base | `origin/TG-22-random-forest-shap` |
| HEAD/base commit | `e7afde8d5a752b9ad798e1413641507494adb4be` |
| Remote refs | `git fetch origin '+refs/heads/*:refs/remotes/origin/*' --prune` выполнен |
| Python на host | 3.11.9, отдельная `.venv` TG-24 |
| PostgreSQL / PostGIS | 16.9 / 3.5.2, Linux amd64 |
| Docker / Compose | 29.9.2 / v5.6.1 |
| Docker resources | 12 CPU, 8 183 885 824 bytes RAM |
| PostGIS image | `postgis/postgis:16-3.5@sha256:94146ac37bc61e2322f88016056c5920729cb8c64c8542ed590af8fc2abdac07` |
| Соединение | Windows Python → TCP loopback `127.0.0.1:55424` → Docker Linux PostGIS |

Изучены `pyproject.toml`, `requirements.txt`, `config/cities.yaml`, существующие
CI, pipeline/model modules, tests и `docs/tg22-integration.md`. Базовые
`src/model`, `src/pipeline`, `tests/model`, `tests/pipeline` и cities config
не изменены. Ветки TG-21/TG-22 и существующие worktrees не переключались и
не переписывались; TG-20/main не изменялись. Настоящий Git index пуст.
Для полного diff новых файлов использован отдельный временный index вне
репозитория, без staging в настоящем index.

Страница Taiga недоступна веб-инструменту, а read-only API
`projects/by_slug` вернул `NotAuthenticated` / `Authentication credentials
were not provided`. Поэтому соответствие проверено по подробным критериям
пользовательского задания; актуальные acceptance criteria Taiga независимо
не подтверждены.

## Созданные и изменённые файлы

Изменены 6 файлов:

- `.github/workflows/ci.yml`: pinned PostGIS service, integration environment,
  полный pytest, Ruff format, pip check и whitespace check.
- `.gitignore`: локальные секреты, runs, model artifacts, dumps/backups,
  pgdata и pgpass исключены.
- `README.md`, `docs/README.md`: ссылки на запуск, архитектуру и verification.
- `pyproject.toml`: marker postgis и package data миграций; существующие
  ограничения Ruff и network selection сохранены.
- `requirements.txt`: подключены storage dependencies.

Созданы 23 файла:

```text
.dockerignore
.env.example
.gitattributes
compose.yaml
docker/storage.Dockerfile
requirements-storage.txt
src/storage/__init__.py
src/storage/__main__.py
src/storage/artifacts.py
src/storage/benchmark.py
src/storage/boundaries.py
src/storage/database.py
src/storage/ingest.py
src/storage/migrations/001_initial.sql
src/storage/queries.py
src/storage/zonal.py
tests/storage/conftest.py
tests/storage/test_artifacts.py
tests/storage/test_postgis.py
docs/tg24-postgis.md
docs/tg24-roles.example.sql
docs/tg24-benchmark-synthetic.json
docs/tg24-verification.md
```

Локальные checks, freeze, scripts и persistent synthetic bundles расположены
в `C:\Users\zhand\Documents\ChatGPT\flood-susceptibility-kz-tg20\tg24-development`.
Эти файлы не входят в diff TG-24. `.env` со случайным локальным паролем
создан только в worktree и игнорируется Git; пароль нигде в отчёте не сохранён.

## Соответствие критериям и структура БД

| Требование | Реализовано / проверено |
|---|---|
| Четыре канонических города | Справочник без выдуманных административных геометрий |
| Города/районы | Versioned MultiPolygon EPSG:4326, source hash/URI/license, GiST |
| Модели и запуски | Hash model/split, run identity, experiment/data_kind, feature schema, версии inputs/packages |
| Карты и классификация | Content-addressed Jenks rule, COG references, raster grid fingerprint, coverage/NoData/units |
| Пять классов | Counts, projected m², valid shares, интервалы/имена/цвета; city-domain и administrative aggregates |
| SHAP | Signed spatial rasters + mean signed/mean absolute в исходном RF output space; analysis-domain и административные summaries |
| Provenance | Сохранены исходные metadata, source/context/configuration, training sources, hashes и versions |
| Integrity | PK/UNIQUE/composite FK/check domains, valid nonempty geometry, deferred completeness/area/additivity triggers |
| Atomic/versioned ingestion | Snapshot validation, одна transaction, advisory serialization, rollback, no overwrite, duplicate/concurrent import |
| Spatial queries | GiST-friendly &&/ST_Covers, boundary detection, all overlap matches, missing/outside/invalid handling |
| Scientific semantics | RF score, AHP/FR indices, SHAP и calibrated probability разделены; AOI не объявлен admin boundary |
| Delivery | Compose/healthcheck/volume, migrations, tests/CI, ER diagram, SQL/examples, TG-25/TG-26 read contract |

Схема `flood` содержит 14 таблиц, включая ledger: `schema_migrations`,
`cities`, `boundaries`, `score_spaces`, `models`, `grids`, `classifications`,
`runs`, `assets`, `class_statistics`, `boundary_coverage`, `boundary_classes`,
`shap_summaries`, `shap_contributions`. ER и подробности ограничений —
[`tg24-postgis.md`](tg24-postgis.md).

`grids.footprint` и `analysis_domain` описывают растровый расчётный домен.
Административные сводки создаются только для отдельно загруженных и явно
маркированных boundaries. Реальные городские/районные границы не придуманы.

## Миграции

Фактически выполнена документированная команда:

```bash
docker compose run --build --rm migrate
```

Первый запуск создал БД/schema/PostGIS и применил `001_initial.sql`.
Повтор после финальной сборки вернул `{"applied": []}`.
Integration test также создал отдельную временную БД из `template0`, применил
SQL с нуля, повторил миграции, проверил отказ при checksum drift и намеренно
сломал вторую миграцию после CREATE TABLE: DDL и ledger были откатаны.
Временная БД удалена после теста. Production downgrade не выполнялся.

Compose db healthcheck прошёл. После end-to-end прогона контейнер
`flood-tg24-db-1` перезапущен; один committed synthetic run и все 24 asset
references сохранились в persistent volume. Повторно проверены SHA-256 всех
24 оригинальных файлов, checksum SQL-миграции и наличие обоих GiST-индексов.
Контейнер оставлен работающим и healthy, порт — loopback 55424.

## Ingestion и end-to-end

Сохранённый synthetic сценарий действительно обучил маленький RF через TG-22,
выполнил TreeSHAP, построил Jenks COG maps, затем использовал CLI TG-24:
`migrate`, `boundaries`, `ingest`, повторный `ingest`, `locate`, `results`,
`shap`, `boundary-results`. Во время ingestion joblib не загружался.
Unit/integration monkeypatch дополнительно запрещал `joblib.load`.

| Проверка | Фактический результат |
|---|---|
| Первый CLI ingestion | inserted=true, run_pk=22 |
| Повтор того же набора | inserted=false, тот же run_pk=22 |
| Точка в synthetic городе/районе | status=inside, два matches |
| Северная половина synthetic grid | 24 valid cells, 21 600 m², пять классов, два SHAP factors |
| Synthetic boundary вне raster | 0 coverage/counts, NULL SHAP means и valid shares |
| CLI results с default real | Пустой список |
| Повреждённый bundle без COMPLETE | CLI exit 1; новых runs нет |
| Fault injection после run/classes INSERT | Все затронутые таблицы откатились |
| Два конкурентных imports | Ровно один INSERT; второй вернул существующий PK |
| История | Новый run_id сохранил предыдущую версию; конфликт того же ID отклонён |

После CLI end-to-end в БД: cities=4, runs=1, models=1, grids=1,
class_statistics=5, assets=24, boundaries=3, boundary_coverage=3,
boundary_classes=15, shap_summaries=4, shap_contributions=8.
Все результаты и границы — `synthetic_test`; строк real runs — 0.
Synthetic bundles сохранены в `tg24-development/synthetic-e2e/SYNTHETIC-TG24`.

## Пространственные запросы и benchmark

Тесты проверили strictly inside, точки на внешней/общей границе, независимые
overlaps, outside, missing boundaries, invalid WGS84 и изоляцию data_kind.
Возвращаются все совпадения; произвольного выбора одного района нет.

Финальный отдельный synthetic benchmark:

| Параметр | Значение |
|---|---:|
| Размер fixture | 10 000 synthetic administrative rectangles |
| Запросов | 1 000 |
| Warm-up | 50, не включены в статистику |
| Seed | 24 |
| Median | 2.63535 ms |
| p95, nearest-rank | 4.4575 ms |
| Maximum | 5.7871 ms |
| Проверяемый порог TG-24 | <100 ms, все 1 000 измерений прошли |
| EXPLAIN Planning Time | 0.221 ms |
| EXPLAIN Execution Time | 0.098 ms |

Измерялось client execute+fetchall через TCP loopback; cache тёплый.
Planner выбрал `Index Scan using boundaries_geom_gist` без отключения seqscan
или иных принудительных planner settings. EXPLAIN включает реальный
ANALYZE/BUFFERS; полный план, runtime versions и метрики сохранены в
[`tg24-benchmark-synthetic.json`](tg24-benchmark-synthetic.json).
Benchmark fixtures откатились целиком. На момент отдельного измерения
в таблице не было других committed boundary records.

Это подтверждение synthetic software benchmark, **не production SLA**:
нет измерений на принятых сложных границах, холодном cache и конкурентной
пользовательской нагрузке.

## Полный pytest

Команда `python -m pytest -q --tb=short` выполнена с работающим Docker PostGIS,
test DSN и явным `TG24_ALLOW_SCHEMA_RESET=synthetic_test_only`.

| Набор | Passed | Failed | Errors | Skipped | Deselected |
|---|---:|---:|---:|---:|---:|
| Весь репозиторий | **431** | **0** | **0** | **0** | **5** |
| Существующие TG-20–22 | 360 | 0 | 0 | 0 | 5 network в общей выборке |
| TG-24 unit / artifacts | 43 | 0 | 0 | 0 | 0 |
| TG-24 PostGIS integration | 28 | 0 | 0 | 0 | 0 |

Итог полного прогона: `431 passed, 5 deselected, 212 warnings in 65.09s`.
Network tests исключены существующим `-m 'not network'`; настройки не ослаблены.
Warnings относятся к pending deprecations SHAP matplotlib colormap и affine
matrix operators в rasterio/текущем геопространственном стеке; они не скрывались.
JUnit XML и полный stdout сохранены локально в `tg24-development/checks`.
Повторные прогоны выполнялись при добавлении проверок; указаны финальные
результаты, а не сумма passed разных запусков.

## Ruff и зависимости

- `ruff check .`: **All checks passed**, exit 0.
- `ruff format --check .`: **100 files already formatted**, exit 0.
- `pip check`: **No broken requirements found**, exit 0.
- Установлены все `requirements.txt`, включая psycopg/psycopg-binary 3.3.10.
  Фактические версии сохранены в local `environment-freeze.txt`.
- Существующие Ruff rules/line length/test assertions не ослаблялись.
- Обновлённая GitHub Actions конфигурация добавлена; удалённый Actions run
  не запускался, поскольку commit/push/PR запрещены заданием.

## Git

`git diff --check` прошёл, exit 0. Дополнительно все новые файлы проверены
через `git diff --cached --check` с **временным GIT_INDEX_FILE**; exit 0.
Настоящий `git diff --cached --stat` пуст, HEAD всё ещё e7afde8.
`git check-ignore` подтвердил защиту `.env`, локальных runs/model artifacts
и dumps. Предупреждения Git LF→CRLF — следствие Windows config, не whitespace
errors; конфигурация Git ради отчёта не менялась.

Фактический `git status --short`:

```text
 M .github/workflows/ci.yml
 M .gitignore
 M README.md
 M docs/README.md
 M pyproject.toml
 M requirements.txt
?? .dockerignore
?? .env.example
?? .gitattributes
?? compose.yaml
?? docker/
?? docs/tg24-benchmark-synthetic.json
?? docs/tg24-postgis.md
?? docs/tg24-roles.example.sql
?? docs/tg24-verification.md
?? requirements-storage.txt
?? src/storage/
?? tests/storage/
```

Фактический `git diff --stat` показывает tracked changes; новые файлы до
staging в эту команду не входят:

```text
 .github/workflows/ci.yml | 36 +++++++++++++++++++++++-------------
 .gitignore              | 23 +++++++++++++++++++++++
 README.md               |  4 ++++
 docs/README.md          |  5 +++++
 pyproject.toml          |  6 +++++-
 requirements.txt        |  3 +++
 6 files changed, 63 insertions(+), 14 deletions(-)
```

Полный состав работы — 29 файлов (6 изменённых, 23 новых), перечисленных выше.
Полный stat с новыми файлами сохранён в local `checks/all-files-diff-stat.txt`.

## Выявленные и устранённые дефекты

Самостоятельный аудит закрыл следующие потенциальные ошибки хранения:

1. Проверка только существования TIFF недостаточна: импортируется полный
   COMPLETE/manifest contract с повторным хешированием и проверкой file set.
2. TG-22 map verifier не связывает сам по себе CSV с legend: добавлена
   поэлементная проверка CSV, area/fractions/intervals и raster-derived counts.
3. Совпадение геометрии не доказывает city/grid identity: обязателен независимый
   expected registry и сверка fingerprint, model/split/schema/experiment.
4. Для проверки model_id не нужен опасный pickle load: training validator
   проверяет joblib только как bytes, frozen split и CSV/metadata отдельно.
5. Исходный city_domain мог быть ошибочно выдан за admin city: в БД он
   явно analysis_domain, а административные агрегаты требуют собственных границ.
6. JSON summary нельзя принимать только по его checksum: SHAP summaries и
   signed/absolute агрегаты пересчитаны из raster; DB проверяет additivity.
7. Повторная/конкурентная загрузка и конфликт ID разделены; mixed real/test
   relations запрещены composite FK и explicit read filters.
8. Deferred integrity checks покрывают обе стороны переноса дочерних строк;
   отсутствующий класс/factor и несогласованные площади не проходят commit.
9. Rollback проверен после частичных INSERT и после DDL failure;
   источники не меняются, история версий не перезаписывается.
10. Credentials, signed URI tokens, model deserialization, accidental Docker
    build context data и публикация локальных dumps исключены из обычного пути.
11. На host установлен core.autocrlf=true: добавлен `.gitattributes` с
    `text eol=lf` для миграций; Git подтвердил LF. Это предотвращает ложный
    checksum drift между Windows и Linux checkouts, не ослабляя hash checks.

Эти пункты описывают исправления и усиления TG-24. Научные результаты или
чужая реализация TG-20–22 не переписывались. Независимое внешнее review
не выполнялось: это самостоятельный технический аудит с тестами.

## Ограничения и готовность

Нет принятых реальных административных границ/registry и реальных принятых
результатов TG-22 для этих четырёх городов. `data_kind=real` остаётся
объявлением поставщика, а hashes не являются цифровой подписью автора.
Научные метрики и выводы TG-23 не выдуманы. Не подтверждена performance
production. Asset bundles должны сохраняться в immutable storage; ingestion
не является cloud uploader, backup/restore service или объектным ACL.
Pixel-centre статистика не равна точной площади произвольного векторного
полигона; NoData/excluded coverage явно сохраняется.

Локальный Compose использует owner для инициализации/тестов; перед production
нужны отдельные operator-managed LOGIN roles, TLS/network policy и backups.
Пример минимальных NOLOGIN reader/ingestor grants подготовлен, автоматически
на чужие сервисы не применялся. Raw AHP/FR/calibrated ingestion и REST/API
не входят в эту реализацию; их score semantics зарезервированы отдельно.

Инженерная реализация **готова к техническому review и ручной подготовке
commit/push** с учётом перечисленных зависимостей. Ни один запрещённый Git
или Taiga write-action не выполнен. Для ревью доступны схема, SQL, тесты,
полный reproducible запуск и реальные логи PostGIS/Docker.
