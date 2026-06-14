"""Tests for report generation."""

from __future__ import annotations

from kmtf.report import _compute_stats, _format_mean_std, _format_pct


class TestComputeStats:
    """Test _compute_stats helper."""

    def test_empty_values(self):
        s = _compute_stats([])
        assert s["mean"] == 0.0
        assert s["stddev"] is None
        assert s["cv"] is None
        assert s["outlier_indices"] == []

    def test_single_value(self):
        s = _compute_stats([42.0])
        assert s["mean"] == 42.0
        assert s["stddev"] is None
        assert s["cv"] is None
        assert s["outlier_indices"] == []

    def test_two_values(self):
        s = _compute_stats([10.0, 20.0])
        assert s["mean"] == 15.0
        assert s["stddev"] is not None
        assert s["cv"] is not None
        assert s["outlier_indices"] == []

    def test_outlier_detection(self):
        # Many normal values + one extreme outlier
        # Normal values around 10, outlier at 1000
        values = [10.0] * 20 + [1000.0]
        s = _compute_stats(values)
        assert len(s["outlier_indices"]) == 1
        assert 20 in s["outlier_indices"]

    def test_no_outliers(self):
        values = [10.0, 11.0, 10.5, 10.2, 9.8]
        s = _compute_stats(values)
        assert s["outlier_indices"] == []

    def test_cv_calculation(self):
        # For [0, 10, 20]: mean=10, cv = stddev/mean * 100
        s = _compute_stats([0.0, 10.0, 20.0])
        assert s["cv"] is not None
        assert s["cv"] > 0

    def test_cv_zero_mean(self):
        # When mean=0, cv should be None
        s = _compute_stats([-1.0, 0.0, 1.0])
        # mean=0, cv cannot be computed
        assert s["cv"] is None


class TestFormatMeanStd:
    """Test _format_mean_std helper."""

    def test_no_stddev(self):
        assert _format_mean_std(42.0, None) == "42.0"

    def test_with_stddev(self):
        result = _format_mean_std(100.0, 5.0)
        assert "100.0" in result
        assert "5.0" in result

    def test_with_cv(self):
        result = _format_mean_std(100.0, 5.0, cv_val=5.0)
        assert "CV" in result
        assert "5.0%" in result


class TestFormatPct:
    """Test _format_pct helper."""

    def test_positive(self):
        assert _format_pct(10.5) == "+10.5%"

    def test_negative(self):
        assert _format_pct(-5.2) == "-5.2%"

    def test_zero(self):
        assert _format_pct(0.0) == "0.0%"
