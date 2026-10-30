PY := .venv/bin/python

.PHONY: setup ingest sample scores behavior sim figures report test collectors all

setup:
	uv venv --python 3.11 .venv && uv pip install --python $(PY) -e ".[dev]"

# 1. backfill fills + markets from the public archive, then the wallet map (Jan 1 - Apr 28, 2026)
ingest:
	$(PY) -m ingest.hf_backfill
	$(PY) -m ingest.wallet_map

sample:
	$(PY) -m ingest.hf_backfill --sample

# 2. windows, trade returns, skill tests, FDR, persistence, power
scores:
	$(PY) -m skill.select
	$(PY) -m skill.persistence
	$(PY) -c "import polars as pl; from skill.power import power_curve; from common.io import write_derived; \
	  write_derived(pl.concat([power_curve(w) for w in range(6)]), 'power')"

# 3. parents, detector validation, split metrics, copy intensity (needs only step 1 + scores for leader sets)
behavior:
	$(PY) -m behavior.run
	$(PY) -m behavior.model.simulate

# 4. copy backtest over delays x sizes, every baseline through the same engine
sim:
	$(PY) -m sim.grid --sizes 10 100 1000 10000

# 5. figures and result tables for the milestone write-up
figures:
	$(PY) -m report.figures.make_all

test:
	$(PY) -m pytest -q

# live recorders: run on an always-on machine (cron for the leaderboard, daemons for the others)
collectors:
	$(PY) -m ingest.collectors.leaderboard
	$(PY) -m ingest.collectors.books --loop &
	$(PY) -m ingest.collectors.ws_trades &

all: ingest scores behavior sim figures
