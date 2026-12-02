"""Linear spectral unmixing: HySime (how many materials), VCA (which spectra), FCLS (how much).

Linear mixing model: each pixel spectrum y (L bands) is a mixture y = E a + n of p pure spectra
(endmembers, columns of E) with abundances a >= 0 summing to 1. Arrays are (bands, pixels).

References
- J. M. Bioucas-Dias, J. M. P. Nascimento, "Hyperspectral subspace identification",
  IEEE TGRS 46(8), 2008 (HySime).
- J. M. P. Nascimento, J. M. Bioucas-Dias, "Vertex component analysis: a fast algorithm to unmix
  hyperspectral data", IEEE TGRS 43(4), 2005 (VCA).
- D. C. Heinz, C.-I Chang, "Fully constrained least squares linear spectral mixture analysis",
  IEEE TGRS 39(3), 2001 (FCLS: sum-to-one by an augmented row, then non-negative least squares);
  the NNLS is the exact active-set method of C. L. Lawson, R. J. Hanson, "Solving least squares
  problems", 1974, vectorised here over all pixels (pixels sharing an active set are solved with
  one small linear system). An ADMM (SUnSAL) was tried first: on real EMIT pixels, 99.5 % of which
  lie outside the endmember simplex, it had not converged after 400 iterations (abundance errors
  up to 0.09), hence the exact solver.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def _check(y: np.ndarray) -> np.ndarray:
    y = np.asarray(y, dtype=np.float64)
    if y.ndim != 2 or min(y.shape) < 2 or not np.isfinite(y).all():
        raise ValueError("expected finite (bands, pixels) data with at least 2 of each")
    return y


# --------------------------------------------------------------------------------- HySime
def estimate_noise(y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per-band noise by multiple regression on the other bands (additive noise model).

    Returns the noise estimate (bands, pixels) and its diagonal correlation matrix.
    """
    y = _check(y)
    bands, pixels = y.shape
    r = y @ y.T
    rr = np.linalg.inv(r + 1e-6 * np.trace(r) / bands * np.eye(bands))
    noise = np.empty_like(y)
    for i in range(bands):
        xx = rr - np.outer(rr[:, i], rr[i, :]) / rr[i, i]
        rra = r[:, i].copy()
        rra[i] = 0.0
        beta = xx @ rra
        beta[i] = 0.0
        noise[i] = y[i] - beta @ y
    rw = np.diag(np.diag(noise @ noise.T / pixels))
    return noise, rw


@dataclass
class HySimeResult:
    n_endmembers: int
    subspace: np.ndarray        # (bands, k) signal subspace basis
    noise_std: np.ndarray       # (bands,) estimated noise standard deviation


def hysime(y: np.ndarray) -> HySimeResult:
    """Signal-subspace dimension: eigen-directions where signal power exceeds twice the noise."""
    y = _check(y)
    noise, rw = estimate_noise(y)
    x = y - noise
    pixels = y.shape[1]
    ry = y @ y.T / pixels
    rx = x @ x.T / pixels
    eigvec, _, _ = np.linalg.svd(rx)
    py = np.einsum("ij,jk,ki->i", eigvec.T, ry, eigvec)
    pn = np.einsum("ij,jk,ki->i", eigvec.T, rw, eigvec)
    cost = -py + 2.0 * pn
    order = np.argsort(cost)
    k = int(np.sum(cost < 0))
    return HySimeResult(max(k, 1), eigvec[:, order[:max(k, 1)]], np.sqrt(np.diag(rw)))


# --------------------------------------------------------------------------------- VCA
def _snr_estimate(y: np.ndarray, mean: np.ndarray, projected: np.ndarray) -> float:
    bands, pixels = y.shape
    p = projected.shape[0]
    power_y = float(np.sum(y ** 2)) / pixels
    power_x = float(np.sum(projected ** 2)) / pixels + float(np.sum(mean ** 2))
    denominator = power_y - power_x
    if denominator <= 0:
        return np.inf
    return float(10 * np.log10(max(power_x - p / bands * power_y, 1e-12) / denominator))


def vca(y: np.ndarray, p: int, *, seed: int = 0, snr: float | None = None
        ) -> tuple[np.ndarray, np.ndarray]:
    """Endmember spectra (bands, p) and the indexes of the pixels they were taken from."""
    y = _check(y)
    bands, pixels = y.shape
    if not 1 <= p <= min(bands, pixels):
        raise ValueError("p must be between 1 and min(bands, pixels)")
    rng = np.random.default_rng(seed)
    mean = y.mean(axis=1, keepdims=True)
    if snr is None:
        centred = y - mean
        ud = np.linalg.svd(centred @ centred.T / pixels)[0][:, :p]
        snr = _snr_estimate(y, mean, ud.T @ centred)
    if snr < 15 + 10 * np.log10(p):
        # Low SNR: projective projection onto the p-1 principal directions (plus the mean).
        d = p - 1
        centred = y - mean
        ud = np.linalg.svd(centred @ centred.T / pixels)[0][:, :d]
        x = ud.T @ centred
        y_proj = ud @ x + mean
        c = float(np.sqrt(np.max(np.sum(x ** 2, axis=0)))) if d else 1.0
        cloud = np.vstack([x, c * np.ones((1, pixels))])
    else:
        # High SNR: orthogonal projection onto p directions, then perspective projection.
        ud = np.linalg.svd(y @ y.T / pixels)[0][:, :p]
        x = ud.T @ y
        y_proj = ud @ x
        u = x.mean(axis=1)
        cloud = x / np.maximum(u @ x, 1e-12)
    indexes = np.zeros(p, dtype=int)
    a = np.zeros((p, p))
    a[-1, 0] = 1.0
    for i in range(p):
        w = rng.random(p)
        f = w - a @ np.linalg.pinv(a) @ w
        f /= max(np.linalg.norm(f), 1e-12)
        indexes[i] = int(np.argmax(np.abs(f @ cloud)))
        a[:, i] = cloud[:, indexes[i]]
    return y_proj[:, indexes], indexes


# --------------------------------------------------------------------------------- FCLS
def _solve_on_sets(gram: np.ndarray, rhs: np.ndarray, passive: np.ndarray) -> np.ndarray:
    """z (p, n): for each column, gram[P,P] z_P = rhs_P on its passive set P, zero elsewhere."""
    p, n = passive.shape
    z = np.zeros((p, n))
    keys = (passive.astype(np.int64) << np.arange(p, dtype=np.int64)[:, None]).sum(axis=0)
    for key in np.unique(keys):
        cols = np.flatnonzero(keys == key)
        members = np.flatnonzero((int(key) >> np.arange(p)) & 1)
        if members.size:
            z[np.ix_(members, cols)] = np.linalg.solve(gram[np.ix_(members, members)],
                                                       rhs[np.ix_(members, cols)])
    return z


def nnls_batch(gram: np.ndarray, rhs: np.ndarray, *, tol: float | None = None) -> np.ndarray:
    """Exact non-negative least squares for many right-hand sides sharing one Gram matrix.

    Solves min ||M x - b||² s.t. x >= 0 for every column, given gram = M'M (p, p) and
    rhs = M'b (p, n), with the Lawson–Hanson active-set iterations run in lock-step.
    """
    p, n = rhs.shape
    # Optimality tolerance on the gradient w = rhs - gram x: just above its float64 rounding
    # error (≈ eps × magnitude). A looser relative tolerance stops early when the sum-to-one row
    # makes gram and rhs ≈ 1e6 while the data part of the gradient is ≈ 1.
    if tol is None:
        tol = 1e-14 * (float(np.abs(gram).max()) + float(np.abs(rhs).max()) + 1.0)
    x = np.zeros((p, n))
    passive = np.zeros((p, n), dtype=bool)
    active = np.arange(n)
    for _ in range(3 * p):
        w = rhs[:, active] - gram @ x[:, active]
        w = np.where(passive[:, active], -np.inf, w)
        best = np.argmax(w, axis=0)
        keep = w[best, np.arange(active.size)] > tol
        active, best = active[keep], best[keep]
        if active.size == 0:
            break
        passive[best, active] = True
        inner = active
        for _ in range(3 * p):
            z = _solve_on_sets(gram, rhs[:, inner], passive[:, inner])
            infeasible = (passive[:, inner] & (z <= 0)).any(axis=0)
            feasible = inner[~infeasible]
            x[:, feasible] = z[:, ~infeasible]
            inner, z = inner[infeasible], z[:, infeasible]
            if inner.size == 0:
                break
            xp, pp = x[:, inner], passive[:, inner]
            ratio = np.where(pp & (z <= 0), xp / np.maximum(xp - z, 1e-300), np.inf)
            alpha = ratio.min(axis=0)
            xp = xp + alpha * (z - xp)
            drop = pp & (xp <= 1e-12)     # abundance scale, not the gradient's (δ² ≈ 1e6)
            xp[drop] = 0.0
            x[:, inner] = xp
            passive[:, inner] = pp & ~drop
    return x


def fcls(endmembers: np.ndarray, y: np.ndarray, *, delta: float = 1e3,
         chunk: int = 200_000) -> np.ndarray:
    """Abundances (p, pixels): least squares under a >= 0 and sum(a) = 1 (exact, Heinz–Chang).

    Data are scaled by the mean endmember norm; the sum-to-one constraint is the augmented row
    delta·1' (delta = 1000 ≫ 1 enforces it to ≈ 1e-6, then each column is renormalised). Pixels
    whose sum-to-one least-squares solution is already non-negative need no iteration.
    """
    e = np.asarray(endmembers, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if e.ndim != 2 or y.ndim != 2 or e.shape[0] != y.shape[0]:
        raise ValueError("endmembers (bands, p) and y (bands, pixels) must share bands")
    p = e.shape[1]
    scale = float(np.mean(np.linalg.norm(e, axis=0))) or 1.0
    e = e / scale
    gram = delta ** 2 * np.ones((p, p)) + e.T @ e
    out = np.empty((p, y.shape[1]))
    gram_inv = np.linalg.inv(gram)
    for start in range(0, y.shape[1], chunk):
        rhs = delta ** 2 + e.T @ (y[:, start:start + chunk] / scale)
        unconstrained = gram_inv @ rhs
        done = (unconstrained >= 0).all(axis=0)
        block = np.empty_like(rhs)
        block[:, done] = unconstrained[:, done]
        if (~done).any():
            block[:, ~done] = nnls_batch(gram, rhs[:, ~done])
        out[:, start:start + chunk] = block / np.maximum(block.sum(axis=0, keepdims=True), 1e-12)
    return out


# --------------------------------------------------------------------------------- metrics
def sad_deg(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Spectral angle (degrees) between matching columns of a and b (bands, n)."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    cos = np.sum(a * b, axis=0) / np.maximum(
        np.linalg.norm(a, axis=0) * np.linalg.norm(b, axis=0), 1e-12)
    return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))


def match_endmembers(estimated: np.ndarray, reference: np.ndarray) -> np.ndarray:
    """Permutation of estimated columns that minimises the total spectral angle to reference."""
    from scipy.optimize import linear_sum_assignment

    cost = np.array([[float(sad_deg(estimated[:, [i]], reference[:, [j]])[0])
                      for j in range(reference.shape[1])] for i in range(estimated.shape[1])])
    rows, cols = linear_sum_assignment(cost)
    order = np.empty(reference.shape[1], dtype=int)
    order[cols] = rows
    return order
