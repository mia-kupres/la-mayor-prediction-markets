PYTHON ?= .venv/bin/python
PYTHON_VERSION ?= python3.13
START ?=
END ?=
QUERY ?= los angeles mayor
PLATFORM ?= configured
KALSHI_PERIOD_INTERVAL ?= 1
POLYMARKET_INTERVAL ?= 1m
POLYMARKET_FIDELITY ?= 10

.PHONY: help setup doctor discover-preview discover-write collect normalize analyze reproduce export-report test notebooks

help:
	@echo "Common workflows:"
	@echo "  make setup             Install Python dependencies into the active environment"
	@echo "  make doctor            Inspect config, raw archives, and clean outputs"
	@echo "  make discover-preview  Preview market discovery YAML"
	@echo "  make discover-write    Write discovered markets to config/markets.yaml for review"
	@echo "  make collect START=YYYY-MM-DD END=YYYY-MM-DD [PLATFORM=kalshi|polymarket|configured]"
	@echo "  make normalize         Rebuild clean Parquet tables from archived raw data"
	@echo "  make analyze           Rebuild event and analysis outputs"
	@echo "  make reproduce         Run normalize, analyze, and tests from archived raw data"
	@echo "  make export-report     Rebuild the May 6 presentation package"
	@echo "  make test              Run the test suite"
	@echo "  make notebooks         Start Jupyter Lab in notebooks/"

setup:
	$(PYTHON_VERSION) -m venv .venv
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -r requirements.txt

doctor:
	$(PYTHON) -m src.pipeline doctor

discover-preview:
	$(PYTHON) -m src.collect.discover_markets --query "$(QUERY)"

discover-write:
	$(PYTHON) -m src.collect.discover_markets --query "$(QUERY)" --write

collect:
	@if [ -z "$(START)" ] || [ -z "$(END)" ]; then \
		echo "Usage: make collect START=YYYY-MM-DD END=YYYY-MM-DD"; \
		exit 2; \
	fi
	$(PYTHON) -m src.pipeline collect --start "$(START)" --end "$(END)" --platform "$(PLATFORM)" --kalshi-period-interval "$(KALSHI_PERIOD_INTERVAL)" --polymarket-interval "$(POLYMARKET_INTERVAL)" --polymarket-fidelity "$(POLYMARKET_FIDELITY)"

normalize:
	$(PYTHON) -m src.pipeline normalize

analyze:
	$(PYTHON) -m src.pipeline analyze

reproduce:
	$(PYTHON) -m src.pipeline reproduce

export-report:
	$(PYTHON) -m src.analysis.debate_report_package

test:
	$(PYTHON) -m pytest

notebooks:
	$(PYTHON) -m jupyter lab notebooks/
