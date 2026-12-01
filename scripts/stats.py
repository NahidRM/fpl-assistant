"""Statistical helpers shared by the legacy percentile score and the xP model.

The negative-binomial and percentile routines follow src/stats.js so a player
scored in Python lands on the same number the browser would produce.
"""
import math


def shrink(rate, minutes, median_rate, k):
    return (minutes * rate + k * median_rate) / (minutes + k)


def median(values):
    if not values:
        return 0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def poisson_at_least(threshold, mean):
    if mean <= 0 or threshold <= 0:
        return 0.0 if mean <= 0 else 1.0
    term = math.exp(-mean)
    cumulative = term
    for k in range(1, int(threshold)):
        term *= mean / k
        cumulative += term
    return max(0.0, 1.0 - cumulative)


def neg_binom_at_least(threshold, mean, r):
    """P(X >= threshold). Variance = mean + mean^2 / r. Infinite r is Poisson."""
    if mean <= 0:
        return 0.0
    if r is None or not math.isfinite(r) or r <= 0:
        return poisson_at_least(threshold, mean)
    p = r / (r + mean)
    term = p ** r
    cumulative = term
    for k in range(1, int(threshold)):
        term *= ((k - 1 + r) / k) * (1 - p)
        cumulative += term
    return max(0.0, 1.0 - cumulative)


def percentile_ranks(values):
    """Percentile rank on 0..1. Ties share the average of the ranks they span."""
    n = len(values)
    if n == 0:
        return []
    if n == 1:
        return [0.5]
    order = sorted(range(n), key=lambda i: values[i])
    out = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        average_rank = (i + j) / 2
        for k in range(i, j + 1):
            out[order[k]] = average_rank / (n - 1)
        i = j + 1
    return out


def spearman(xs, ys):
    """Spearman rank correlation. Ties get the average rank. Empty or constant input is 0."""
    if len(xs) != len(ys) or len(xs) < 2:
        return 0.0
    rx = percentile_ranks(list(xs))
    ry = percentile_ranks(list(ys))
    # percentile_ranks is 0..1 with average ties, monotone with average ranks.
    mx = sum(rx) / len(rx)
    my = sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    dy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if dx == 0 or dy == 0:
        return 0.0
    return num / (dx * dy)
