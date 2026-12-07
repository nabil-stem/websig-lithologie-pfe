"""The shipped checkpoint fuses native bands on the MSI grid and preserves nodata."""

import json

import numpy as np
import pytest
import rasterio

from geocore.m3_coregistration import mhfu
from geocore.m3_coregistration.fusion import fuse_to_cog
from geocore.m3_coregistration.grid import CommonGrid
from geocore.m3_coregistration.model import ShiftModel
from geocore.m3_coregistration.synth_bands import S2_BANDS


def test_mhfu_cog_averages_native_predictions_and_keeps_nodata(tmp_path):
    # Two overlapping patches in each direction and partial 6 × 6 cells at the far edges.
    height, width = 79, 85
    rng = np.random.default_rng(21)
    names = list(mhfu.S2_INPUT_BANDS)
    msi = rng.uniform(0.1, 0.5, (len(names), height, width)).astype("float32")
    msi[0, 63:66, 64:67] = np.nan
    wl = np.r_[392.0, mhfu._wavelengths()]
    levels = np.linspace(0.12, 0.27, len(wl), dtype="float32")
    hsi = np.broadcast_to(levels[:, None, None], (len(wl), 15, 16)).copy()
    hsi[:, 3, 4] = np.nan
    transform = (10, 0, 500_003, 0, -10, 3_620_017)
    crs = "EPSG:32629"
    grid = CommonGrid(crs, 500_000, 3_620_040, 60, 16, 15)
    args = {
        "msi": msi, "msi_band_names": names, "msi_transform": transform, "msi_crs": crs,
        "msi_wavelengths_nm": np.array([S2_BANDS[b][0] for b in names]),
        "hsi": hsi, "hsi_transform": (60, 0, transform[2], 0, -60, transform[5]),
        "hsi_crs": crs, "hsi_wavelengths_nm": wl, "hsi_good": np.ones(len(wl), dtype=bool),
        "hsi_fwhm_nm": np.full(len(wl), 8.0), "grid60": grid,
        "model": ShiftModel("translation", np.zeros(1), np.zeros(1)),
        "sharpening": "mhfu",
    }
    native = fuse_to_cog(tmp_path / "native.tif", **args)
    # The network needs its training order even when the scene stores S2 bands in another order.
    args.update(msi=msi[::-1], msi_band_names=names[::-1],
                msi_wavelengths_nm=args["msi_wavelengths_nm"][::-1])
    binned = fuse_to_cog(tmp_path / "binned.tif", **args, mhfu_hsi_bin=2)
    assert native.hsi_band_count == 232 and binned.hsi_band_count == 117
    assert binned.sharpening["method"] == "mhfu"
    assert binned.sharpening["checkpoint"] == "mhfu_s0"
    metadata = json.loads(binned.bands_json_path.read_text())
    first_hsi_band = metadata["bands"][len(names)]
    assert first_hsi_band["name"] == "HSI_b002-003"
    assert first_hsi_band["wavelength_nm"] == pytest.approx(wl[1:3].mean())
    with rasterio.open(native.path) as before, rasterio.open(binned.path) as after:
        assert after.shape == (height, width) and tuple(after.transform)[:6] == transform
        assert after.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        np.testing.assert_array_equal(after.read(1),
                                      np.rint(msi[-1].astype(float) * 10_000).astype("int16"))
        prediction = after.read(len(names) + 1, masked=True)
        assert prediction.mask[18:24, 24:30].all()
        assert prediction.mask[63:66, 64:67].all()
        assert not prediction.mask[-1, -1]
        # HSI inputs are spatially constant. Only the model can transfer the S2 contrast.
        assert np.ptp(prediction.compressed()) > 10
        first_bands = before.read([len(names) + 1, len(names) + 2]).astype(float)
        np.testing.assert_allclose(prediction.compressed(),
                                   first_bands.mean(axis=0)[~prediction.mask], atol=1)
