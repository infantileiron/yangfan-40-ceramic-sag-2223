"""Generalized Pareto peak-over-threshold model for positive sag excesses."""
from dataclasses import dataclass

import numpy as np
from scipy.stats import genpareto

QUANTILE = 0.80


@dataclass(frozen=True)
class Tail:
    threshold: float
    rate: float
    shape: float
    scale: float
    exceedances: int

    def survival(self, sag):
        if sag < self.threshold:
            return None
        return self.rate * float(genpareto.sf(sag - self.threshold, self.shape, scale=self.scale))

    def level(self, probability):
        return self.threshold + float(genpareto.isf(probability / self.rate, self.shape, scale=self.scale))


def fit_tail(sags):
    samples = np.asarray(sags, dtype=float)
    threshold = float(np.quantile(samples, QUANTILE))
    excess = samples[samples > threshold] - threshold
    if len(excess) < 30 or len(np.unique(excess)) < 12:
        raise ValueError("峰值超阈样本至少需要 30 条且具有 12 个不同读数，请核对同值堆积和测量分辨率。")
    shape, _, scale = genpareto.fit(excess, floc=0)
    if not np.isfinite([shape, scale]).all() or scale <= 0 or not -0.5 <= shape <= 1.0:
        raise ValueError("尾部拟合形状或尺度超出复验口径，请补采高挠度样本。")
    return Tail(threshold, len(excess) / len(samples), float(shape), float(scale), len(excess))
