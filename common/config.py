"""Reads config.yaml into a frozen object; the only place dates and grids live."""
from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _freeze(x: Any) -> Any:
    if isinstance(x, dict):
        return Section({k: _freeze(v) for k, v in x.items()})
    if isinstance(x, list):
        return tuple(_freeze(v) for v in x)
    return x


class Section(dict):
    """Read-only dict with attribute access (cfg.sim.delays_s)."""

    def __getattr__(self, k: str) -> Any:
        try:
            return self[k]
        except KeyError as e:
            raise AttributeError(k) from e

    def __setitem__(self, k, v):
        raise TypeError("config is frozen")


@dataclass(frozen=True)
class Config:
    raw: Section
    path: Path

    def __getattr__(self, k: str) -> Any:
        return getattr(self.raw, k)

    @property
    def data_dir(self) -> Path:
        return ROOT / self.raw.paths.data

    @property
    def out_dir(self) -> Path:
        p = ROOT / self.raw.paths.out
        p.mkdir(parents=True, exist_ok=True)
        return p

    def date(self, s: str | dt.date) -> dt.date:
        return s if isinstance(s, dt.date) else dt.date.fromisoformat(str(s))


@lru_cache(maxsize=4)
def load_config(path: str | Path | None = None) -> Config:
    # COPYTRADE_CONFIG selects another config (e.g. config_long.yaml: longer period, own data folder)
    path = path or os.environ.get("COPYTRADE_CONFIG")
    p = (Path(path) if Path(path).is_absolute() else ROOT / path) if path else ROOT / "config.yaml"
    with open(p) as f:
        raw = yaml.safe_load(f)
    return Config(raw=_freeze(raw), path=p)
