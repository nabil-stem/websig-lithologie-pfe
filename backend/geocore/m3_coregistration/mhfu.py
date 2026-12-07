"""Run the pretrained MHFU-former on co-registered EMIT and Sentinel-2 reflectance."""

import json
from collections.abc import Iterator, Sequence
from functools import cache
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt

CHECKPOINT = "mhfu_s0"
_DATA = Path(__file__).with_name("data")
S2_INPUT_BANDS = ("B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12")
RATIO = 6
PATCH = 72
# The experiment aligns the sliding-window stride to a multiple of the resolution ratio.
STRIDE = 60
_WAVELENGTH_TOLERANCE_NM = 2.0  # Smaller than half a native EMIT channel spacing (~7.5 nm).


@cache
def _wavelengths() -> np.ndarray:
    metadata = json.loads((_DATA / f"{CHECKPOINT}.json").read_text(encoding="utf-8"))
    return np.asarray(metadata["hsi_wavelengths_nm"], dtype=float)


def input_band_indices(
    hsi_wavelengths_nm: Sequence[float] | np.ndarray,
    hsi_good: Sequence[bool] | np.ndarray,
    msi_band_names: Sequence[str],
) -> tuple[np.ndarray, np.ndarray]:
    """Return native HSI and S2 indexes in the checkpoint's channel order."""
    missing = [name for name in S2_INPUT_BANDS if name not in msi_band_names]
    if missing:
        raise ValueError(f"MHFU-former requiert les bandes Sentinel-2 {', '.join(missing)}.")

    available = np.flatnonzero(hsi_good)
    wavelengths = _wavelengths()
    if available.size >= wavelengths.size:
        distances = np.abs(wavelengths[:, None] - np.asarray(hsi_wavelengths_nm)[available])
        nearest = distances.argmin(axis=1)
        if (np.unique(nearest).size == wavelengths.size
                and np.all(distances[np.arange(wavelengths.size), nearest]
                           <= _WAVELENGTH_TOLERANCE_NM)):
            return available[nearest], np.array([msi_band_names.index(b) for b in S2_INPUT_BANDS])

    raise ValueError(f"MHFU-former requiert les {wavelengths.size} bandes EMIT natives du modèle.")


@cache
def _session(threads: int):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    return ort.InferenceSession(str(_DATA / f"{CHECKPOINT}.onnx"), options,
                                providers=["CPUExecutionProvider"])


def patch_starts(size: int) -> range:
    last = max(0, (size - PATCH + STRIDE - 1) // STRIDE) * STRIDE
    return range(0, last + 1, STRIDE)


def _reflect_indices(size: int, padded_size: int) -> np.ndarray:
    return np.pad(np.arange(size), (0, padded_size - size), mode="reflect")


def _fill_patch(patch: np.ndarray, valid: np.ndarray) -> np.ndarray:
    if not valid.all():
        rows, cols = distance_transform_edt(~valid, return_distances=False, return_indices=True)
        patch = patch[:, rows, cols]
    return np.ascontiguousarray(patch[None], dtype=np.float32)


def predict_rows(
    hsi_lr: np.ndarray, msi: np.ndarray, msi_indices: np.ndarray,
    output_groups: list[np.ndarray], threads: int,
) -> Iterator[tuple[int, np.ndarray]]:
    """Predict 72px patches, average overlaps and stream completed rows of the fused HSI.

    The 60 m HSI grid shares the 10 m MSI grid's origin. Both are reflected at the far edges
    for patch inference. Filled pixels supply context to the model and are masked in the output.
    The output buffer is reused when the iterator advances.
    """
    height, width = msi.shape[1:]
    row_starts, col_starts = patch_starts(height), patch_starts(width)
    padded_h, padded_w = row_starts[-1] + PATCH, col_starts[-1] + PATCH
    hr_rows, hr_cols = _reflect_indices(height, padded_h), _reflect_indices(width, padded_w)
    lr_rows = _reflect_indices(hsi_lr.shape[1], padded_h // RATIO)
    lr_cols = _reflect_indices(hsi_lr.shape[2], padded_w // RATIO)
    lr_patch_size = PATCH // RATIO
    overlap = PATCH - STRIDE

    session = _session(threads)
    sums = np.zeros((len(output_groups), PATCH, width), dtype=np.float32)
    counts = np.zeros((PATCH, width), dtype=np.uint8)
    has_overlap = False
    for y in row_starts:
        for x in col_starts:
            rows = hr_rows[y:y + PATCH]
            cols = hr_cols[x:x + PATCH]
            msi_patch = msi[msi_indices[:, None, None], rows[:, None], cols]
            coarse_y, coarse_x = y // RATIO, x // RATIO
            rows = lr_rows[coarse_y:coarse_y + lr_patch_size]
            cols = lr_cols[coarse_x:coarse_x + lr_patch_size]
            hsi_patch = hsi_lr[:, rows[:, None], cols]

            msi_valid = np.isfinite(msi_patch).all(axis=0)
            hsi_valid = np.isfinite(hsi_patch).all(axis=0)
            supported = msi_valid & hsi_valid.repeat(RATIO, axis=0).repeat(RATIO, axis=1)
            valid_width = min(PATCH, width - x)
            valid = supported[:, :valid_width]
            if not valid[:height - y].any():
                continue
            has_overlap = True

            (prediction,) = session.run(["fused_hsi"], {
                "lr_hsi": _fill_patch(hsi_patch, hsi_valid),
                "hr_msi": _fill_patch(msi_patch, msi_valid),
            })
            # Spectral averaging commutes with averaging overlapping predictions.
            prediction = prediction[0, :, :, :valid_width]
            for band, group in enumerate(output_groups):
                values = prediction[group[0]] if group.size == 1 else prediction[group].mean(0)
                sums[band, :, x:x + valid_width] += np.where(valid, values, 0)
            counts[:, x:x + valid_width] += valid

        rows_to_write = height - y if y == row_starts[-1] else STRIDE
        weights = counts[:rows_to_write]
        output = sums[:, :rows_to_write]
        np.divide(output, np.maximum(weights, 1), out=output)
        output[:, weights == 0] = np.nan
        yield y, output

        # The overlap still needs predictions from the next row of patches.
        sums[:, :overlap] = sums[:, STRIDE:]
        counts[:overlap] = counts[STRIDE:]
        sums[:, overlap:] = 0
        counts[overlap:] = 0

    if not has_overlap:
        raise ValueError("MHFU-former requiert des pixels valides communs à EMIT et Sentinel-2.")
