PYTHON ?= python

.PHONY: build up down calibrate test lint

build:
	docker build -t vkr-target:latest services/target

calibrate:
	$(PYTHON) -m stand calibrate

up: nginx/upstream.d/targets.conf
	docker compose up -d nginx

nginx/upstream.d/targets.conf:
	$(PYTHON) -c "from pathlib import Path; p = Path('$@'); p.parent.mkdir(parents=True, exist_ok=True); p.write_text('server 127.0.0.1:8000 down;\n', encoding='ascii')"

down:
	docker compose down

test:
	$(PYTHON) -m pytest -m "not docker"

lint:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .
