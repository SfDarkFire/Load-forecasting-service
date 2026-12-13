PYTHON ?= python

.PHONY: build up down scale status reset calibrate test lint test-docker

build:
	docker build -t vkr-target:latest services/target

calibrate up down status reset:
	$(PYTHON) -m stand $@

scale:
	$(PYTHON) -m stand scale --n $(N)

test-docker:
	$(PYTHON) -m pytest -m docker -s

test:
	$(PYTHON) -m pytest -m "not docker"

lint:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .
