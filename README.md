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
```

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
python -m pip install -r services/target/requirements.txt --group dev --group stand
make test
make lint
```

Тесты вызывают приложение в памяти. Сеть для тестов не требуется.

## Проверка с Docker

При наличии локальных образов Nginx и vkr-target выполните `make test-docker`
на свободном стенде с настройками по умолчанию. Тест проверит распределение
300 запросов между тремя экземплярами, отправит запросы во время уменьшения
их числа до одного, затем выполнит сброс и проверит журнал событий.
