"""Rolling formation/evaluation windows shared by skill, sim and behavior."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

DAY_MS = 86_400_000


@dataclass(frozen=True)
class Window:
    window_id: int
    form_start: dt.date
    form_end: dt.date      # inclusive
    eval_start: dt.date
    eval_end: dt.date      # inclusive

    @staticmethod
    def _ms(d: dt.date) -> int:
        return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)

    @property
    def form_start_ms(self) -> int:
        return self._ms(self.form_start)

    @property
    def form_end_ms(self) -> int:  # exclusive upper bound
        return self._ms(self.form_end) + DAY_MS

    @property
    def eval_start_ms(self) -> int:
        return self._ms(self.eval_start)

    @property
    def eval_end_ms(self) -> int:  # exclusive upper bound
        return self._ms(self.eval_end) + DAY_MS

    def bounds(self, part: str) -> tuple[int, int]:
        """(start_ms, end_ms_exclusive) for part in {'form', 'eval'}."""
        if part == "form":
            return self.form_start_ms, self.form_end_ms
        if part == "eval":
            return self.eval_start_ms, self.eval_end_ms
        raise ValueError(part)


def make_windows(start: dt.date | str, end: dt.date | str, formation: int = 28, eval: int = 14,
                 step: int = 14) -> list[Window]:
    """All formation/evaluation pairs whose evaluation window ends on or before `end`."""
    start = dt.date.fromisoformat(str(start))
    end = dt.date.fromisoformat(str(end))
    out, i = [], 0
    while True:
        fs = start + dt.timedelta(days=i * step)
        fe = fs + dt.timedelta(days=formation - 1)
        es = fe + dt.timedelta(days=1)
        ee = es + dt.timedelta(days=eval - 1)
        if ee > end:
            return out
        out.append(Window(i, fs, fe, es, ee))
        i += 1


def windows_from_config(cfg=None) -> list[Window]:
    from common.config import load_config

    cfg = cfg or load_config()
    w = cfg.windows
    return make_windows(cfg.period.start, cfg.period.end, w.formation_days, w.eval_days, w.step_days)
