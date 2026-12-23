# Keep system-wide PYTHONPATH entries (e.g. ROS) out of the project venv.
unexport PYTHONPATH
# --no-sync: keep what `make setup` installed.
RUN := uv run --no-sync
CODE := src tests

.PHONY: setup hooks test lint format demo smoke chaos clean

setup:            ## everything needed for the tests, the demo and the experiments
	uv sync --frozen

hooks:
	$(RUN) pre-commit install

test:
	$(RUN) pytest

lint:
	$(RUN) ruff check $(CODE)
	$(RUN) ruff format --check $(CODE)

format:
	$(RUN) ruff check --fix $(CODE)
	$(RUN) ruff format $(CODE)

demo:             ## mock services, one worker and the page on http://127.0.0.1:18080
	$(RUN) durable-agent demo

smoke:            ## a small failure experiment, offline; fails if the durable agent loses a run
	$(RUN) durable-agent chaos -c configs/smoke.yaml --out runs/smoke

chaos:            ## the full experiment behind the README; writes reports/chaos.json and chaos.md
	$(RUN) durable-agent chaos --out reports --resume

clean:            ## remove run outputs and the demo database
	rm -rf runs
