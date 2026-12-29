PYTHON ?= python

.PHONY: build up down scale status reset calibrate test lint test-docker demo-profiles run analyze report compare clean-results

build:
	docker build -t vkr-target:latest services/target

.PHONY: forecast forecast-evaluate forecast-report forecast-predict
forecast: forecast-evaluate
	$(PYTHON) -m forecasting report --series "$(SERIES)"

forecast-report:
	$(PYTHON) -m forecasting report --series "$(SERIES)"

forecast-predict:
	$(PYTHON) -m forecasting predict --series "$(SERIES)" --t $(T) $(if $(MODEL),--model "$(MODEL)")

forecast-evaluate:
	$(PYTHON) -m forecasting evaluate --series "$(SERIES)"

.PHONY: data data-download data-stats data-export data-windows data-profiles
data: data-stats
	$(PYTHON) -m workload export-series
	$(PYTHON) -m workload windows
	$(PYTHON) -m workload make-profiles $(if $(PEAK_RPS),--peak-rps $(PEAK_RPS))

data-profiles:
	$(PYTHON) -m workload make-profiles $(if $(PEAK_RPS),--peak-rps $(PEAK_RPS))

data-windows:
	$(PYTHON) -m workload windows

data-export:
	$(PYTHON) -m workload export-series

data-stats:
	$(PYTHON) -m workload stats

data-download:
	$(PYTHON) -m workload download $(if $(ARCHIVE),--archive "$(ARCHIVE)") $(if $(filter 1,$(YES)),--yes)

calibrate up down status reset:
	$(PYTHON) -m stand $@

scale:
	$(PYTHON) -m stand scale --n $(N)

demo-profiles:
	$(PYTHON) -m scripts.demo_profile

run:
	$(PYTHON) -m stand run --profile "$(PROFILE)" --n $(N) $(if $(K),--k $(K)) $(if $(LABEL),--label "$(LABEL)")

analyze report:
	$(PYTHON) -m stand $@ "$(RUN)"

compare:
	$(PYTHON) -m stand report --compare $(RUNS) $(if $(OUT),--out "$(OUT)")

clean-results:
	$(PYTHON) -c "from pathlib import Path; import shutil; p=Path('results'); shutil.rmtree(p) if p.is_dir() else None"

test-docker:
	$(PYTHON) -m pytest -m docker -s

test:
	$(PYTHON) -m pytest -m "not docker"

lint:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .
