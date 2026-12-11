"""Seeded, bounded statistical estimation. Floating point is for estimates only."""
from collections import Counter
from math import sqrt
from random import Random
from statistics import NormalDist, mean, stdev


def quantile(ordered, p):
    index = p*(len(ordered)-1)
    lo = int(index)
    return ordered[lo]+(ordered[min(lo+1,len(ordered)-1)]-ordered[lo])*(index-lo)


def reliability(rs, amounts):
    n = len(rs)
    se = stdev(rs)/sqrt(n) if n >= 2 else None
    size = len(amounts)
    wilson = None
    if size >= 5:
        p = sum(value>0 for value in amounts)/size
        z = NormalDist().inv_cdf(.975)
        center = (p+z*z/(2*size))/(1+z*z/size)
        half = z*sqrt(p*(1-p)/size+z*z/(4*size**2))/(1+z*z/size)
        wilson = [max(0,center-half),min(1,center+half)]
    stages = ("数据积累期", "初步探索期", "深入研究期", "参数研究期")
    split = n//2
    return dict(stage=stages[sum(n>=edge for edge in (30,100,200))], r_count=n, money_count=size,
                standard_error=se, approximate_ci=[mean(rs)-1.96*se,mean(rs)+1.96*se] if n>=30 else None,
                wilson_95=wilson, first_half_mean=mean(rs[:split]) if split>=5 else None,
                second_half_mean=mean(rs[split:]) if split>=5 else None,
                assumptions=["样本阶段只用于流程提示", "交易重叠及肥尾会影响独立同分布假设",
                             "市场环境变化与估计误差可能降低样本外稳定性"])


def resample(rng, values, count, mode, block):
    if mode == "shuffle":
        return rng.sample(values, count)
    if mode == "iid":
        return rng.choices(values, k=count)
    sampled = []
    while len(sampled) < count:
        start = rng.randrange(len(values)-block+1)
        sampled.extend(values[start:start+block])
    return sampled[:count]


def bootstrap(values, iterations, seed, mode, block):
    minimum = max(10, block*3) if mode == "block" else 10
    if len(values) < minimum:
        return {"status":"insufficient_samples","minimum":minimum,"interval":None}
    rng = Random(seed)
    distribution = sorted(mean(resample(rng, values, len(values), mode, block)) for _ in range(iterations))
    return {"status":"defined","iterations":iterations,"seed":seed,"method":mode,
            "interval":[quantile(distribution,.025),quantile(distribution,.975)],"confidence":.95}


def simulate(values, *, initial, trades, risk, paths, seed, mode, block, threshold, stress=None):
    if not values or mode=="shuffle" and trades>len(values) or mode=="block" and block>len(values):
        return {"status":"insufficient_samples"}
    rng = Random(seed)
    ends, worsts, all_paths, streaks = [], [], [], Counter()
    ruin = hit = 0
    for _ in range(paths):
        sequence = resample(rng, values, trades, mode, block)
        if stress is not None:
            sequence[rng.randrange(trades)] = stress
        equity = peak = initial
        worst = 0.0
        path = [equity]
        run = longest = 0
        for value in sequence:
            equity *= 1+risk*value
            equity = max(equity,0.0)
            peak = max(peak,equity)
            worst = max(worst,1-equity/peak)
            path.append(equity)
            run = run+1 if value<0 else 0
            longest = max(longest,run)
            if equity == 0:
                ruin += 1
                break
        path.extend([equity]*(trades+1-len(path)))
        ends.append(equity)
        worsts.append(worst)
        all_paths.append(path)
        hit += worst>=threshold
        streaks[longest] += 1
    def quantiles(result):
        ordered = sorted(result)
        return {str(q):quantile(ordered,q) for q in (.05,.25,.5,.75,.95)}
    return dict(status="defined", ending_equity=quantiles(ends), max_drawdown=quantiles(worsts),
                path_bands=[quantiles([path[i] for path in all_paths]) for i in range(trades+1)],
                loss_streak=dict(streaks), ruin_frequency=ruin/paths, threshold_frequency=hit/paths,
                seed=seed, method=mode, paths=paths)
