"""Line up what a model wrote with what was really said, word by word."""

from functools import lru_cache

import numpy as np
from rapidfuzz.distance import Levenshtein


@lru_cache(maxsize=100_000)
def _similar(a: str, b: str) -> float:
    return Levenshtein.normalized_similarity(a, b)


@lru_cache(maxsize=512)
def align(ref: tuple[str, ...], hyp: tuple[str, ...]) -> list[tuple[int | None, int | None]]:
    """Pairs of (reference index, model index). None marks a missing or an added word."""
    n, m = len(ref), len(hyp)
    cost = np.zeros((n + 1, m + 1))
    cost[:, 0], cost[0, :] = np.arange(n + 1), np.arange(m + 1)
    # A substitution costs less when the words look alike, so "proxen" pairs with "naproxen".
    sub = np.array([[0 if r == h else 1.4 - 0.6 * _similar(r, h) for h in hyp] for r in ref])
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost[i, j] = min(
                cost[i - 1, j - 1] + sub[i - 1, j - 1], cost[i - 1, j] + 1, cost[i, j - 1] + 1
            )
    pairs: list[tuple[int | None, int | None]] = []
    i, j = n, m
    while i or j:
        if i and j and np.isclose(cost[i, j], cost[i - 1, j - 1] + sub[i - 1, j - 1]):
            i, j = i - 1, j - 1
            pairs.append((i, j))
        elif i and np.isclose(cost[i, j], cost[i - 1, j] + 1):
            i -= 1
            pairs.append((i, None))
        else:
            j -= 1
            pairs.append((None, j))
    return pairs[::-1]
