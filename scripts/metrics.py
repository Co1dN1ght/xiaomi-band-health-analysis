"""Statistics on independent reporting units (days, nights and hourly means)."""
from collections import Counter
from datetime import date, timedelta
from math import atan2, cos, erfc, hypot, sin, sqrt, tau
from random import Random
from statistics import correlation, fmean, median, stdev, variance


def describe(xs):
    if not xs:
        return None
    result = dict(n=len(xs), mean=fmean(xs), median=median(xs), min=min(xs), max=max(xs))
    if len(xs) > 1:
        result['sd'] = stdev(xs)
    return result


def paired(a, b):
    keys = sorted(a.keys() & b.keys())
    x, y = [a[k] for k in keys], [b[k] for k in keys]
    r = None
    if len(keys) >= 10 and min(x) != max(x) and min(y) != max(y):
        r = correlation(x, y)
    return {'n': len(keys), 'r': r}


def trend(xs):
    # Mann–Kendall S from counts of preceding smaller/larger ranks (Fenwick tree).
    n = len(xs)
    counts = Counter(xs)
    ranks = {v: i for i, v in enumerate(sorted(counts), 1)}
    tree = [0] * (len(ranks) + 1)

    def prefix(i):
        total = 0
        while i:
            total += tree[i]
            i -= i & -i
        return total

    score = 0
    for seen, x in enumerate(xs):
        i = ranks[x]
        score += prefix(i - 1) + prefix(i) - seen
        while i < len(tree):
            tree[i] += 1
            i += i & -i
    def term(m):
        return m * (m - 1) * (2 * m + 5)
    var = (term(n) - sum(term(m) for m in counts.values())) / 18
    result = {'n': n, 'S': score, 'p_approx': None}
    if not var:
        return result
    result['p_approx'] = erfc(max(0, abs(score) - 1) / sqrt(2 * var))
    if n >= 4:
        half = n // 2
        a, b = xs[:half], xs[-half:]
        pooled = sqrt((variance(a) + variance(b)) / 2)
        result['d_late_minus_early'] = (fmean(b) - fmean(a)) / pooled if pooled else None
    if n >= 14:
        rng = Random(42)
        means = sorted(fmean(rng.choices(xs, k=n)) for _ in range(1000))
        result['mean_ci95_iid'] = [means[24], means[974]]
    return result


def rhythm(hours):
    days = sorted({d for d, _ in hours})
    day = [x for (_, h), x in hours.items() if 10 <= h < 17]
    night = [x for (_, h), x in hours.items() if 2 <= h < 6]
    out = {'day': describe(day), 'night': describe(night),
           'ratio': fmean(day) / fmean(night) if day and night else None}
    # Avoid bridging gaps in IV or filling missing hours with artificial zeroes.
    run, best, prev = [], [], None
    for d in days:
        current = date.fromisoformat(d)
        if prev is None or current - prev != timedelta(days=1):
            run = []
        if all((d, h) in hours for h in range(24)):
            run.append(d)
            if len(run) > len(best):
                best = run
        else:
            run = []
        prev = current
    out['continuous_days'] = len(best)
    if len(best) < 7:
        return out
    out['window'] = [best[0], best[-1]]
    xs = [hours[d, h] for d in best for h in range(24)]
    mean = fmean(xs)
    ss = sum((x - mean) ** 2 for x in xs)
    if not ss:
        return out
    profile = [fmean(xs[h::24]) for h in range(24)]
    out['IS'] = len(best) * sum((x - mean) ** 2 for x in profile) / ss
    out['IV'] = len(xs) * sum((x - y)**2 for x, y in zip(xs, xs[1:])) / ((len(xs) - 1) * ss)
    # Single 24 h cosinor on a balanced grid; each bin is centred at h + 0.5.
    a, b = [sum(x * fn(tau * (h + 0.5) / 24) for h, x in enumerate(profile)) / 12
            for fn in (cos, sin)]
    amp = hypot(a, b)
    out['cosinor'] = {'mesor': mean, 'amplitude': amp,
                      'peak_hour': atan2(b, a) * 24 / tau % 24 if amp > 1e-8 else None,
                      'r2': len(xs) * amp ** 2 / (2 * ss)}
    return out
