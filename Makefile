.PHONY: export-contracts test-contracts test-backend test-engine eval dev-backend dev-frontend clean-runtime

PYTHON ?= python3

export-contracts:
	$(PYTHON) -m contracts.export_schema

test-contracts:
	$(PYTHON) -m contracts.export_schema --check

test-backend:
	PYTHONPATH=. $(PYTHON) -m pytest backend/tests -q

test-engine:
	PYTHONPATH=. $(PYTHON) -m pytest engine/tests -q

eval:
	PYTHONPATH=. $(PYTHON) evaluation/run_ac_benchmark.py

dev-backend:
	PYTHONPATH=. $(PYTHON) -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload

dev-frontend:
	cd frontend && npm run dev

clean-runtime:
	rm -rf backend/.runtime/*
