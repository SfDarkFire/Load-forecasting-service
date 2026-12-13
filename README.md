# Стенд для исследования масштабирования веб-сервиса

Стенд измеряет время отклика одного экземпляра при ступенчатой нагрузке
или воспроизведении профиля и определяет пропускную способность при заданном SLO.

```mermaid
flowchart LR
    client[HTTP-клиент] -->|localhost:8080| nginx[Nginx]
    k6[k6] -->|vkr_net| nginx
    nginx -->|vkr_net| target[vkr-target-1:8000]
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

`make calibrate` запускает `python -m stand calibrate`. Если уже работает
вручную запущенный экземпляр, сначала остановите его командой
`docker stop vkr-target-1`. Калибровка поднимает Nginx и один экземпляр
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

## Ручной запуск одного экземпляра

```sh
make up
curl http://localhost:8080/nginx-health
docker run -d --rm --name vkr-target-1 --hostname vkr-target-1 --network vkr_net vkr-target:latest
```

Запишите адрес экземпляра в `nginx/upstream.d/targets.conf`.
В PowerShell:

```powershell
Set-Content -Encoding ascii nginx/upstream.d/targets.conf 'server vkr-target-1:8000;'
```

В Bash:

```sh
echo 'server vkr-target-1:8000;' > nginx/upstream.d/targets.conf
```

Проверьте конфигурацию и примените её после запуска сервиса:

```sh
docker exec vkr-nginx nginx -t
docker exec vkr-nginx nginx -s reload
curl http://localhost:8080/health
curl -i http://localhost:8080/work
```

В Windows PowerShell используйте `curl.exe` вместо `curl`.
Для `/work` проверьте код 200, совпадение `X-Instance-Id` с полем
`instance` и значение `iterations`.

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

## Остановка

Верните в `targets.conf` строку `server 127.0.0.1:8000 down;` той же
командой записи, чтобы при следующем запуске Nginx не искал удалённый контейнер.
Затем выполните:

```sh
docker stop vkr-target-1
make down
```

## Проверки без Docker

Для теста этапов k6 нужен Node.js 22.11+ в PATH. Пакеты npm не требуются.
В активном виртуальном окружении с pip 25.1+ установите зависимости и запустите проверки:

```sh
python -m pip install -r services/target/requirements.txt --group dev --group stand
make test
make lint
```

Тесты вызывают приложение в памяти. Сеть для тестов не требуется.
