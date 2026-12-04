PYTHON ?= python
PYTEST ?= pytest

.PHONY: run test bench api

run:
	$(PYTHON) run_demo.py

test:
	$(PYTEST) -v

bench:
	PYTHONPATH=src $(PYTHON) -m voiceguard.bench

api:
	PYTHONPATH=src uvicorn voiceguard.api.app:app --host 127.0.0.1 --port 8000
