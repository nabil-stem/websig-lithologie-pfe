import pytest

from geocore.m4_segmentation.calibration import TARGET_OVERALL_ACCURACY, wilson_ci


def test_wilson_interval_reference_values():
    # Reference values (Newcombe 1998 / standard tables): 9/10 → [0.596, 0.982]; 0/10 → [0, 0.278].
    lo, hi = wilson_ci(9, 10)
    assert lo == pytest.approx(0.596, abs=0.002) and hi == pytest.approx(0.982, abs=0.002)
    lo, hi = wilson_ci(0, 10)
    assert lo == 0.0 and hi == pytest.approx(0.278, abs=0.002)
    assert wilson_ci(0, 0) is None
    lo, hi = wilson_ci(450, 500)            # large n: close to the normal interval
    assert lo < 0.9 < hi and hi - lo < 0.06


def test_target_is_the_adr003_criterion():
    assert TARGET_OVERALL_ACCURACY == 0.85
