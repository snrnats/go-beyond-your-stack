"""How sure a run's numbers are: bootstrap intervals over questions. Pure, and seeded, so the
same rows always give the same interval.

Questions are drawn, not answers: the answers to one question share a Rubric, and treating
them as independent would make every interval too narrow.
"""

import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from evals.metrics import Metric, Tally, value

SAMPLES = 2000
_SEED = 20261209
_LOW, _HIGH = 0.025, 0.975

type Verdict = Literal["better", "worse", "within noise"]


@dataclass(frozen=True)
class Estimate:
    """A metric of a run, with the 95% interval a bootstrap over its questions gives."""

    value: float
    low: float
    high: float


@dataclass(frozen=True)
class Difference:
    """A metric of run B less that of run A on the questions both hold, with its 95%
    interval, and what that says of B.
    """

    a: float
    b: float
    low: float
    high: float
    verdict: Verdict

    @property
    def change(self) -> float:
        return self.b - self.a


def estimate(metric: Metric, clusters: Mapping[str, Tally]) -> Estimate | None:
    """A metric over every cluster; None when the clusters hold nothing to take it of."""
    point = value(metric, _total(list(clusters.values())))
    if point is None:
        return None
    draws = [
        drawn
        for sample in _samples(list(clusters.values()))
        if (drawn := value(metric, _total(sample))) is not None
    ]
    low, high = _interval(draws) if draws else (point, point)
    return Estimate(point, low, high)


def difference(metric: Metric, a: Mapping[str, Tally], b: Mapping[str, Tally]) -> Difference | None:
    """B against A on `metric`, paired: each draw takes the same questions from both runs, so
    what the questions have in common cancels out. None when either run has nothing of it.
    """
    shared = sorted(a.keys() & b.keys())
    pairs = [(a[question], b[question]) for question in shared]
    point_a = value(metric, _total([pair[0] for pair in pairs]))
    point_b = value(metric, _total([pair[1] for pair in pairs]))
    if point_a is None or point_b is None:
        return None
    draws: list[float] = []
    for sample in _samples(pairs):
        drawn_a = value(metric, _total([pair[0] for pair in sample]))
        drawn_b = value(metric, _total([pair[1] for pair in sample]))
        if drawn_a is not None and drawn_b is not None:
            draws.append(drawn_b - drawn_a)
    low, high = _interval(draws) if draws else (0.0, 0.0)
    return Difference(point_a, point_b, low, high, _verdict(metric, low, high))


def _verdict(metric: Metric, low: float, high: float) -> Verdict:
    """B is better or worse only when the whole interval of the difference is on one side of
    zero; anything else could be chance.
    """
    if low <= 0 <= high:
        return "within noise"
    rose = low > 0
    return "better" if rose == metric.higher_is_better else "worse"


def _samples[Cluster](clusters: Sequence[Cluster]) -> list[list[Cluster]]:
    rng = random.Random(_SEED)  # noqa: S311 - a seeded resampling, not a secret
    if not clusters:
        return []
    return [rng.choices(clusters, k=len(clusters)) for _ in range(SAMPLES)]


def _total(tallies: Sequence[Tally]) -> Tally:
    total: Tally = defaultdict(float)
    for counts in tallies:
        for name, count in counts.items():
            total[name] += count
    return total


def _interval(draws: list[float]) -> tuple[float, float]:
    ordered = sorted(draws)
    last = len(ordered) - 1
    return ordered[round(_LOW * last)], ordered[round(_HIGH * last)]
