# Стенд для исследования масштабирования веб-сервиса

Этап M1 проверяет время отклика одного экземпляра при фиксированном объёме CPU-работы.

```mermaid
flowchart LR
    client[HTTP-клиент] -->|localhost:8080| nginx[Nginx]
    nginx -->|vkr_net| target[vkr-target-1:8000]
    nginx --> logs[runtime/nginx_logs/access.log]
```

## Запуск

Нужны Docker с Linux-контейнерами и Compose v2 или новее, GNU Make,
Python 3.11+ (команда `python`). На Windows запустите Docker Desktop
и разрешите доступ к конфигурации Nginx и каталогу журналов.

Из корня проекта выполните в PowerShell или Bash:

```sh
make build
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
`instance` и значение `iterations`. [Результаты проверки и параметры](docs/stand.md).

## Остановка

Верните в `targets.conf` строку `server 127.0.0.1:8000 down;` той же
командой записи, чтобы при следующем запуске Nginx не искал удалённый контейнер.
Затем выполните:

```sh
docker stop vkr-target-1
make down
```

## Проверки без Docker

В активном виртуальном окружении с pip 25.1+ установите зависимости и запустите проверки:

```sh
python -m pip install -r services/target/requirements.txt --group dev
make test
make lint
```

Тесты вызывают приложение в памяти. Сеть для тестов не требуется.
Управление экземпляром на M1 ручное. [Допущения](docs/ASSUMPTIONS.md) · [ТЗ](docs/TZ_stand.md)
