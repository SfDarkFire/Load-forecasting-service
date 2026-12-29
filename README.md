# Стенд для исследования масштабирования веб-сервиса

Стенд позволяет менять число экземпляров веб-сервиса за Nginx, измерять
время отклика под нагрузкой и определять пропускную способность одного
экземпляра при заданном SLO.

```mermaid
flowchart LR
    client[HTTP-клиент] -->|localhost:8080| nginx[Nginx]
    k6[k6] -->|vkr_net| nginx
    nginx -->|vkr_net| target[vkr-target-1..N:8000]
    stand[Python CLI] -->|Docker SDK| target
    stand -->|upstream и reload| nginx
    k6 --> csv[CSV]
    csv --> analysis[Анализ]
    stand -->|События и CPU| analysis
    analysis --> results[Метрики, графики и HTML]
    nginx --> logs[runtime/nginx_logs/access.log]
```

## Подготовка

Нужны Docker с Linux-контейнерами и Compose v2 или новее, GNU Make,
Python 3.11+ (команда `python`). На Windows запустите Docker Desktop
и разрешите доступ к конфигурации Nginx и каталогу журналов.

Из корня проекта в виртуальном окружении с pip 25.1+ выполните:

```sh
python -m pip install --group stand
make build
make calibrate
make demo-profiles
make run PROFILE=data/profiles/ramp.json N=2
make run PROFILE=data/profiles/ramp.json N=4
```

Для первого запуска нужны доступ к реестру образов и интернет для установки
зависимостей. Калибровка загрузит образы Nginx и k6. Прогоны используют
локальные образы. Перед каждым прогоном стенд сбрасывает предыдущие экземпляры.
Работайте с одним прогоном за раз. После завершения откройте
`results/<run_id>/report.html` в браузере. Для остановки Nginx выполните
`make down`.

## Профили нагрузки

Демонстрационные `ramp`, `spike` и `steady` служат только для отладки стенда.
Их нельзя использовать как экспериментальные данные ВКР. Настройка генератора:

```sh
python scripts/demo_profile.py --minutes 10 --base-rps 10 --peak-rps 50 --noise 0.5 --seed 1
python scripts/make_profile.py data/raw/counts.csv --start 30 --length 60 --out data/profiles/window.json
```

В CSV каждая строка задаёт одну минуту. Заголовок — `minute,count` или
`timestamp,count`. Параметр `--start` совпадает со значением первого столбца
первой строки окна, `--length` задаёт число строк. По умолчанию используется
весь ряд. После перевода в запросы/с пик масштабируется до
`analysis.peak_fraction × instances.max × mu_rps`. Для явного задания пика
добавьте, например, `--peak-rps 40`.

## Прогон, анализ и сравнение

Пример запуска с меткой и повторного анализа. Замените A и B именами
каталогов, которые напечатала команда запуска.

```sh
python -m stand run --profile data/profiles/ramp.json --n 2 --k 10 --label repeat --policy fixed
make analyze RUN=results/A
make report RUN=results/A
make compare RUNS="results/A results/B"
python -m stand report --compare results/A results/B --out results/comparison.html
```

Коэффициент k сжимает время, сохраняя интенсивность в запросах/с. При
k = 10 модельная минута занимает 6 секунд. Без `--k` используется
`time_compression` из конфигурации. Число экземпляров постоянно.

| Файлы в каталоге прогона | Содержимое |
|---|---|
| `run_meta.json`, `profile.json` | Снимки конфигурации, калибровки и профиля, версии и параметры запуска |
| `events.jsonl`, `cpu_samples.csv`, `host_samples.csv` | События и загрузка CPU экземпляров и хоста |
| `k6_raw.csv`, `nginx_access.log` | Измерения клиента и журнал Nginx |
| `metrics.json`, `series.json` | Итоги и ряды для графиков, включая прогрев в рядах |
| `plots/*.png`, `report.html` | Три графика и автономный отчёт |

Каждый завершённый прогон добавляет строку в `results/summary.csv`.
`analyze` повторно рассчитывает метрики и создаёт отчёт из локальных данных.
`report` обновляет только HTML. Сравнение по умолчанию сохраняется в
`results/comparison_<дата-время>.html`. Отчёты работают без сети.
Команда `make clean-results` удаляет весь каталог результатов, включая
исходные CSV и сводные файлы.

### Ограничения

Все контейнеры и генератор конкурируют за ресурсы одного хоста. В открытой
модели нагрузки k6 может пропускать итерации. При сжатии времени повышается
влияние секундной точности меток CSV на распределение запросов по минутам.
Для анализа выбирайте профиль длиннее периода прогрева. Смена машины,
образа или ограничений экземпляра требует повторной калибровки.

## Калибровка

`make calibrate` запускает `python -m stand calibrate`. Если уже работают
экземпляры стенда, сначала выполните `make reset`. Калибровка поднимает Nginx и один экземпляр
с лимитами из [конфигурации](config/stand.yaml), проверяет `/health` и
запускает k6 дважды. По завершении экземпляр удаляется, Nginx остаётся
доступным до `make down`. При Ctrl+C исходные CSV остаются в каталоге прогона.

1. При 5 запросах/с за 30 с измеряется медиана времени успешных ответов.
   Она умножается на 4 и округляется вверх до кратного 50 мс. Это порог SLO.
2. Интенсивность растёт от 5 до 100 запросов/с с шагом 5 каждые 30 с.
   `mu_rps` — последняя ступень до первого превышения SLO по p95 или
   доли ошибок 1%. Процентили считаются по успешным запросам. Ступень
   без успешных ответов не проходит проверку.

Если не прошла первая ступень, `mu_rps` равен `null`. Уменьшите начальную
нагрузку. Если прошли все ступени, получена нижняя оценка пропускной
способности. Увеличьте верхнюю границу и повторите измерение.

Команда обновляет `config/calibration.json` с результатами и параметрами.
В `results/calibration/<дата-время>/` остаются исходные `low.csv`,
`k6_raw.csv`, таблица `stages.csv` и график `stages.png`.
В CSV k6 одна строка соответствует измерению метрики. Для запросов
используется `http_req_duration` в миллисекундах и тег `stage` в `extra_tags`.

## Управление экземплярами

```sh
make up
curl http://localhost:8080/nginx-health
make scale N=3
make status
curl http://localhost:8080/health
curl -i http://localhost:8080/work
make scale N=1
```

В Windows PowerShell используйте `curl.exe` вместо `curl`.
Для `/work` проверьте код 200, совпадение `X-Instance-Id` с полем
`instance` и значение `iterations`.

| Команда | Эквивалент без Make | Действие |
|---|---|---|
| `make up` | `python -m stand up` | Запускает Nginx и доводит число экземпляров до минимума, сохраняя уже запущенные |
| `make scale N=3` | `python -m stand scale --n 3` | Устанавливает число экземпляров, при необходимости запускает Nginx |
| `make status` | `python -m stand status` | Показывает состояние Nginx и экземпляров, включая регистрацию |
| `make reset` | `python -m stand reset` | Очищает upstream и удаляет все контейнеры с меткой `vkr.role=target` |
| `make down` | `python -m stand down` | Выполняет сброс и останавливает Nginx через Compose |

Диапазон задаётся в `config/stand.yaml` полями `instances.min` и `instances.max`
(по умолчанию от 1 до 6). Для остановки всех экземпляров используйте `reset`.
Параметр `nginx.balancing` принимает `round_robin` или `least_conn`.
Менеджер сам обновляет `nginx/upstream.d/targets.conf` после проверки
`/health`. При уменьшении нагрузки он сначала исключает экземпляр
с наибольшим номером из балансировки, затем ждёт `drain_seconds` и
останавливает его. Выполняйте команды управления последовательно.

Журнал `runtime/events.jsonl` сохраняется между вызовами. В каждой строке
указаны время Unix, событие, имя экземпляра и число запущенных
и зарегистрированных экземпляров. Время работы отсчитывается от
`container_started` до `container_stopped`, включая ожидание регистрации.

## Нагрузка k6 (M2)

После проверки `/work` создайте каталоги для CSV. В PowerShell используйте
`New-Item -ItemType Directory -Force results/m2-step,results/m2-replay`,
в Bash — `mkdir -p results/m2-step results/m2-replay`.
Для повторных запусков выбирайте новые каталоги, чтобы сохранить предыдущие CSV.

```sh
docker compose run --rm -e END_RPS=15 -e STEP_SECONDS=4 k6 run --out csv=/results/m2-step/k6_raw.csv /scripts/step.js
docker compose run --rm k6 run --out csv=/results/m2-replay/k6_raw.csv /scripts/replay.js
python scripts/check_replay.py data/profiles/m2.json results/m2-replay/k6_raw.csv --k 10
```

Для другого профиля поместите файл в `data/profiles` и передайте
`-e PROFILE=/profiles/имя.json -e TIME_COMPRESSION=10` перед именем сервиса
`k6`. Укажите тот же файл и коэффициент при проверке. Проверка возвращает
ненулевой код при отклонении более 5% хотя бы на одном этапе, ошибках
запросов или пропусках итераций.

## Проверки без Docker

Для теста этапов k6 нужен Node.js 22.11+ в PATH. Пакеты npm не требуются.
В активном виртуальном окружении с pip 25.1+ установите зависимости и запустите проверки:

```sh
python -m pip install -r services/target/requirements.txt --group dev --group stand --group data
make test
make lint
```

Тесты вызывают приложение в памяти. Сеть для тестов не требуется.

## Проверка с Docker

После калибровки при наличии локальных образов Nginx, k6 и vkr-target выполните `make test-docker`
на свободном стенде с настройками по умолчанию. Тест проверит распределение
300 запросов между тремя экземплярами, отправит запросы во время уменьшения
их числа до одного, затем выполнит сброс и проверит журнал событий.
Отдельный тест воспроизведёт две модельные минуты на двух экземплярах
и проверит файлы прогона.

## Трасса Azure Functions 2019

Источник — [Azure Functions Trace 2019](https://github.com/Azure/AzurePublicDataset/blob/master/AzureFunctionsDataset2019.md), [CC BY](https://github.com/Azure/AzurePublicDataset/blob/master/LICENSE).
Публикация — Shahrad et al., [Serverless in the Wild](https://www.usenix.org/conference/atc20/presentation/shahrad), USENIX ATC 2020.

В виртуальном окружении из корня проекта выполните команды ниже.

```console
python -m pip install --group data
make data-download
```

Команда показывает размер и запрашивает подтверждение. Для запуска без вопроса используйте
`make data-download YES=1`. При наличии локального архива выполните
`make data-download ARCHIVE="путь/к/архиву.tar.xz"`.
Эквиваленты без Make — `python -m workload download` и
`python -m workload download --archive "путь/к/архиву.tar.xz"`.

В `data/raw/azure2019/` появятся проверенные файлы вызовов за 14 суток.
Параметры заданы в `config/data.yaml`. Для чтения суток вызовите
`workload.load.read_day(path)` с путём типа `pathlib.Path`. Функция читает CSV
частями и возвращает таблицу HTTP-функций с поминутными счётчиками.

### Статистика HTTP-приложений

После загрузки всех суток выполните `make data-stats` или `python -m workload stats`.
Программа суммирует вызовы функций одного приложения за каждую минуту.
Таблица в консоли показывает число приложений, прошедших каждый фильтр
отдельно и все условия до этого шага включительно.

В каталоге `data/interim/` появятся следующие файлы.

- `http_app_minutes.csv` содержит поминутные суммы. Пустые ячейки означают
  отсутствие HTTP-данных за сутки. Для просмотра используйте Python,
  поскольку 20 160 минутных столбцов превышают лимит листа Excel.
- `http_app_stats.csv` содержит показатели всех HTTP-приложений.
- `candidates.csv` содержит первые `max_candidates` записей после фильтрации
  по разделу `selection` в `config/data.yaml` и сортировки по убыванию среднего.
- `candidates/<app8>.png` показывает нагрузку за весь период и средний
  суточный профиль. Обе шкалы нагрузки выражены в вызовах за 10 минут.

Для выбора сопоставьте первые восемь символов `HashApp` с именем графика.
В `selected_apps` внесите полные идентификаторы одного или двух приложений.
Команда статистики оставляет выбор за автором.

### Экспорт выбранных рядов

После расчёта статистики выполните `make data-export` или
`python -m workload export-series`. Команда берёт полные идентификаторы
из `selected_apps` в `config/data.yaml` и проверяет, что в таблице минут
есть все сутки. При пропусках экспорт останавливается.

В `data/series/` для каждого приложения сохраняются три файла. Имя
начинается с первых восьми символов HashApp.

- CSV содержит сквозной индекс минуты от 0, номер суток от 1, минуту внутри
  суток от 0 и суммарное число HTTP-вызовов.
- JSON содержит контрольную сумму SHA-256 файла CSV, настройки отбора,
  статистики, границы разбиения, дату сборки и версии данных и кода.
- PNG показывает весь ряд с разбиением и средний профиль по минутам суток.

Границы в `config/forecast.yaml` включают оба конца интервала.
Обучению соответствуют сутки 1–10, проверке 11–12, тесту 13–14.
Средний профиль по всем суткам предназначен для просмотра ряда.
