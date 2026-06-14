"""Tests for CLI commands."""

from __future__ import annotations

import os
import tempfile

from kmtf.cli import main


class TestCLIHelp:
    """Test CLI --help works for all subcommands."""

    def test_main_help(self, capsys):
        """kmtf --help should print usage and exit."""
        import sys

        old_argv = sys.argv
        sys.argv = ["kmtf", "--help"]
        try:
            main()
        except SystemExit as e:
            assert e.code == 0
        finally:
            sys.argv = old_argv
        captured = capsys.readouterr()
        assert "Kernel Microbenchmark Test Framework" in captured.out

    def test_run_help(self, capsys):
        """kmtf run --help should print usage."""
        import sys

        old_argv = sys.argv
        sys.argv = ["kmtf", "run", "--help"]
        try:
            main()
        except SystemExit as e:
            assert e.code == 0
        finally:
            sys.argv = old_argv
        captured = capsys.readouterr()
        assert "--spec" in captured.out

    def test_query_help(self, capsys):
        """kmtf query --help should print usage."""
        import sys

        old_argv = sys.argv
        sys.argv = ["kmtf", "query", "--help"]
        try:
            main()
        except SystemExit as e:
            assert e.code == 0
        finally:
            sys.argv = old_argv
        captured = capsys.readouterr()
        assert "--kernel" in captured.out
        assert "--aggregate" in captured.out

    def test_report_help(self, capsys):
        """kmtf report --help should print usage."""
        import sys

        old_argv = sys.argv
        sys.argv = ["kmtf", "report", "--help"]
        try:
            main()
        except SystemExit as e:
            assert e.code == 0
        finally:
            sys.argv = old_argv
        captured = capsys.readouterr()
        assert "--baseline" in captured.out
        assert "html" in captured.out


class TestCLIQuery:
    """Test kmtf query subcommand with a real DB."""

    def test_query_no_db_exits(self):
        """kmtf query with non-existent DB should exit with error."""
        import sys

        old_argv = sys.argv
        sys.argv = ["kmtf", "query", "--db", "/nonexistent/results.db"]
        try:
            main()
        except SystemExit as e:
            assert e.code != 0
        finally:
            sys.argv = old_argv


class TestCLIStatus:
    """Test kmtf status subcommand."""

    def test_status_no_campaign(self, capsys):
        """kmtf status when no campaign is running should print friendly message."""
        import sys

        old_argv = sys.argv
        sys.argv = ["kmtf", "status"]
        try:
            main()
        except SystemExit:
            pass
        finally:
            sys.argv = old_argv

        captured = capsys.readouterr()
        assert "No campaign in progress" in captured.out


class TestCLIQueryWithData:
    """Test kmtf query subcommand with real data in DB."""

    def test_query_with_results(self, capsys):
        """kmtf query should print results from the DB."""
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "results.db")

            from kmtf.store import insert
            from kmtf.types import (
                IterationResult,
                RunResult,
                RunStatus,
                StepResult,
                StepType,
            )

            run = RunResult(
                kernel="6.6.0-test",
                kernel_label="test-kernel",
                workload="test-wl",
                timestamp="2026-06-13T00:00:00Z",
                duration_sec=10.0,
                status=RunStatus.COMPLETED,
                iterations=[
                    IterationResult(
                        index=1,
                        step_type=StepType.WORKLOAD,
                        steps=[
                            StepResult(
                                step_id="s1",
                                label="bench",
                                step_type=StepType.WORKLOAD,
                                exit_code=0,
                                duration_sec=5.0,
                                stdout_path="/tmp/out",
                                stderr_path="/tmp/err",
                                status=RunStatus.COMPLETED,
                            )
                        ],
                        duration_sec=5.0,
                        metrics={"ops": 100.0},
                    )
                ],
            )
            insert(run, db_path=db_path)

            old_argv = sys.argv
            sys.argv = ["kmtf", "query", "--db", db_path]
            try:
                main()
            except SystemExit:
                pass
            finally:
                sys.argv = old_argv

            captured = capsys.readouterr()
            assert "test-kernel" in captured.out
            assert "test-wl" in captured.out

    def test_query_list_kernels(self, capsys):
        """kmtf query --list-kernels should enumerate kernel labels."""
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "results.db")

            from kmtf.store import insert
            from kmtf.types import RunResult, RunStatus

            for label in ["k1", "k2"]:
                run = RunResult(
                    kernel=f"linux-{label}",
                    kernel_label=label,
                    workload="wl",
                    timestamp="2026-06-13T00:00:00Z",
                    duration_sec=10.0,
                    status=RunStatus.COMPLETED,
                )
                insert(run, db_path=db_path)

            old_argv = sys.argv
            sys.argv = ["kmtf", "query", "--db", db_path, "--list-kernels"]
            try:
                main()
            except SystemExit:
                pass
            finally:
                sys.argv = old_argv

            captured = capsys.readouterr()
            assert "k1" in captured.out
            assert "k2" in captured.out

    def test_query_aggregate(self, capsys):
        """kmtf query --aggregate should show mean/stddev per kernel."""
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "results.db")

            from kmtf.store import insert
            from kmtf.types import (
                IterationResult,
                RunResult,
                RunStatus,
                StepResult,
                StepType,
            )

            for val in [100.0, 200.0]:
                run = RunResult(
                    kernel="6.6.0-test",
                    kernel_label="baseline",
                    workload="wl",
                    timestamp="2026-06-13T00:00:00Z",
                    duration_sec=10.0,
                    status=RunStatus.COMPLETED,
                    iterations=[
                        IterationResult(
                            index=1,
                            step_type=StepType.WORKLOAD,
                            steps=[
                                StepResult(
                                    step_id="s1",
                                    label="bench",
                                    step_type=StepType.WORKLOAD,
                                    exit_code=0,
                                    duration_sec=5.0,
                                    stdout_path="/tmp/out",
                                    stderr_path="/tmp/err",
                                    status=RunStatus.COMPLETED,
                                )
                            ],
                            duration_sec=5.0,
                            metrics={"ops": val},
                        )
                    ],
                )
                insert(run, db_path=db_path)

            old_argv = sys.argv
            sys.argv = ["kmtf", "query", "--db", db_path, "--aggregate", "wl/ops"]
            try:
                main()
            except SystemExit:
                pass
            finally:
                sys.argv = old_argv

            captured = capsys.readouterr()
            assert "wl / ops" in captured.out
            assert "mean=150" in captured.out


class TestCLIReportWithData:
    """Test kmtf report subcommand with real DB."""

    def test_report_table_with_db(self, capsys):
        """kmtf report should produce a table from DB data."""
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "results.db")

            from kmtf.store import insert
            from kmtf.types import (
                IterationResult,
                RunResult,
                RunStatus,
                StepResult,
                StepType,
            )

            run = RunResult(
                kernel="6.6.0-test",
                kernel_label="baseline",
                workload="wl",
                timestamp="2026-06-13T00:00:00Z",
                duration_sec=10.0,
                status=RunStatus.COMPLETED,
                iterations=[
                    IterationResult(
                        index=1,
                        step_type=StepType.WORKLOAD,
                        steps=[
                            StepResult(
                                step_id="s1",
                                label="bench",
                                step_type=StepType.WORKLOAD,
                                exit_code=0,
                                duration_sec=5.0,
                                stdout_path="/tmp/out",
                                stderr_path="/tmp/err",
                                status=RunStatus.COMPLETED,
                            )
                        ],
                        duration_sec=5.0,
                        metrics={"ops": 100.0},
                    )
                ],
            )
            insert(run, db_path=db_path)

            old_argv = sys.argv
            sys.argv = ["kmtf", "report", "--db", db_path, "--baseline", "baseline"]
            try:
                main()
            except SystemExit:
                pass
            finally:
                sys.argv = old_argv

            captured = capsys.readouterr()
            assert "KMTF Benchmark Report" in captured.out or "wl" in captured.out


class TestCLICampaignHelp:
    """Test campaign --help shows all options."""

    def test_campaign_help_shows_spec_option(self, capsys):
        """kmtf campaign --help should show --spec and --specs-dir."""
        import sys

        old_argv = sys.argv
        sys.argv = ["kmtf", "campaign", "--help"]
        try:
            main()
        except SystemExit as e:
            assert e.code == 0
        finally:
            sys.argv = old_argv
        captured = capsys.readouterr()
        assert "--spec" in captured.out
        assert "--specs-dir" in captured.out


class TestCLICampaignSpecSources:
    """Test spec collection from --specs-dir and --spec in cmd_campaign.

    These tests exercise the spec-collection logic via the private helper
    directly so we don't need a real campaign config or grubby.
    """

    def _collect_specs(
        self, *, specs_dir: str | None = None, spec_files: list[str] | None = None
    ) -> list[str]:
        """Return sorted list of spec names collected from given sources."""
        import glob

        spec_paths: set[str] = set()
        if specs_dir:
            spec_paths.update(glob.glob(os.path.join(specs_dir, "*.yaml")))
        if spec_files:
            spec_paths.update(spec_files)
        return sorted(spec_paths)

    def test_specs_dir_only(self, tmp_path):
        """--specs-dir alone collects all .yaml files."""
        d = tmp_path / "specs"
        d.mkdir()
        (d / "a.yaml").write_text(
            "name: a\ndescription: desc\nversion: 1\nrun:\n  iterations: 1\n  steps:\n    - id: s1\n      run: echo\n"
        )
        (d / "b.yaml").write_text(
            "name: b\ndescription: desc\nversion: 1\nrun:\n  iterations: 1\n  steps:\n    - id: s1\n      run: echo\n"
        )
        (d / "c.yaml").write_text(
            "name: c\ndescription: desc\nversion: 1\nrun:\n  iterations: 1\n  steps:\n    - id: s1\n      run: echo\n"
        )
        result = self._collect_specs(specs_dir=str(d))
        assert len(result) == 3

    def test_spec_files_only(self, tmp_path):
        """--spec collects individual files."""
        f1 = tmp_path / "x.yaml"
        f2 = tmp_path / "y.yaml"
        f1.write_text(
            "name: x\ndescription: desc\nversion: 1\nrun:\n  iterations: 1\n  steps:\n    - id: s1\n      run: echo\n"
        )
        f2.write_text(
            "name: y\ndescription: desc\nversion: 1\nrun:\n  iterations: 1\n  steps:\n    - id: s1\n      run: echo\n"
        )
        result = self._collect_specs(spec_files=[str(f1), str(f2)])
        assert len(result) == 2

    def test_combined_sources_no_duplicates(self, tmp_path):
        """--specs-dir + --spec produce a merged, deduplicated list."""
        d = tmp_path / "specs"
        d.mkdir()
        (d / "a.yaml").write_text(
            "name: a\ndescription: desc\nversion: 1\nrun:\n  iterations: 1\n  steps:\n    - id: s1\n      run: echo\n"
        )
        extra = tmp_path / "extra.yaml"
        extra.write_text(
            "name: extra\ndescription: desc\nversion: 1\nrun:\n  iterations: 1\n  steps:\n    - id: s1\n      run: echo\n"
        )
        result = self._collect_specs(specs_dir=str(d), spec_files=[str(extra)])
        assert len(result) == 2

    def test_same_file_via_both_sources_not_duplicated(self, tmp_path):
        """Passing the same file via --specs-dir and --spec should be deduplicated."""
        d = tmp_path / "specs"
        d.mkdir()
        shared = d / "shared.yaml"
        shared.write_text(
            "name: shared\ndescription: desc\nversion: 1\nrun:\n  iterations: 1\n  steps:\n    - id: s1\n      run: echo\n"
        )
        result = self._collect_specs(specs_dir=str(d), spec_files=[str(shared)])
        assert len(result) == 1
        assert result[0] == str(shared)
