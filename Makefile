PY := .venv/bin/python

.PHONY: setup ingest impact sample scores behavior sim figures report test collectors all

setup:
	uv venv --python 3.11 .venv && uv pip install --python $(PY) -e ".[dev]"

# 1. backfill fills + markets from the public archives (v1 to Apr 28, v2 after), then the wallet map
ingest:
	$(PY) -m ingest.hf_backfill
	$(PY) -m ingest.wallet_map

# 1b. fit the price-impact model on archived order books (downloads ~26 book days)
impact:
	$(PY) -m ingest.impact.fit --fetch

sample:
	$(PY) -m ingest.hf_backfill --sample

# 2. windows, trade returns, skill tests, FDR, persistence, power
scores:
	$(PY) -m skill.select
	$(PY) -m skill.persistence
	$(PY) -c "import polars as pl; from skill.power import power_curve; from common.io import write_derived; \
	  from common.windows import windows_from_config; \
	  write_derived(pl.concat([power_curve(w.window_id) for w in windows_from_config()]), 'power')"

# 3. parents, detector validation, split metrics, copy intensity, leaderboard rebuild, event study
behavior:
	$(PY) -m behavior.run
	$(PY) -m behavior.leaderboard_rebuild
	$(PY) -m behavior.event_study
	$(PY) -m behavior.model.simulate

# 4. copy backtest over delays x sizes, every baseline through the same engine
sim:
	$(PY) -m sim.grid --sizes 10 100 1000 10000
	$(PY) -m sim.overfit
	$(PY) -m sim.crowding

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

all: ingest impact scores behavior sim figures
