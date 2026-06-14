"""CLI entry point for KMTF."""

from __future__ import annotations

import argparse
import datetime
import glob
import logging
import os
import platform
import sys

from typing import TYPE_CHECKING
from .campaign import install_systemd_unit, run_campaign
from .cgroup import create, destroy, enter, leave
from .config import load_campaign, load_state
from .report import generate_report
from .runner import run_workload
from .spec import load_spec
from .store import DEFAULT_DB_PATH, aggregate, get_all_kernels, get_all_workloads, insert, query
from .types import CampaignError, ConfigError, KMTFError, SpecError, StepType

if TYPE_CHECKING:
    pass

STATE_PATH = "/var/lib/kmtf/state.json"
CONTROLLER_UNIT = "kmtf-controller"


def _get_default_result_dir() -> str:
    """Return default result directory path."""
    return "./results"


def cmd_run(args: argparse.Namespace) -> None:
    """Execute `kmtf run` subcommand."""
    logger = logging.getLogger(__name__)

    spec = load_spec(args.spec)
    kernel_label = platform.uname().release

    logger.info("Running workload '%s' on kernel '%s'", spec.name, kernel_label)

    cgroup_def = spec.cgroup
    cgroup_ver = create(cgroup_def)

    try:
        enter(cgroup_ver)

        timestamp = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
        result_dir = os.path.join(args.result_dir, spec.name, timestamp)
        os.makedirs(result_dir, exist_ok=True)

        result = run_workload(spec, kernel_label, result_dir, cgroup_ver=cgroup_ver)
        db_path = os.path.join(args.result_dir, "results.db")
        insert(result, db_path=db_path, disk_dir=args.result_dir)

        _print_run_summary(result)

    except KMTFError:
        raise
    finally:
        leave(cgroup_ver)
        destroy(cgroup_ver)


def _print_run_summary(result: object) -> None:
    """Print a summary of a completed run."""
    # result is RunResult
    num_iterations = len(result.iterations)
    workload_iterations = [
        it for it in result.iterations
        if it.step_type is StepType.WORKLOAD
    ]
    num_workload = len(workload_iterations)

    print()
    print(f"Workload:  {result.workload}")
    print(f"Kernel:    {result.kernel_label} ({result.kernel})")
    print(f"Status:    {result.status.value}")
    print(f"Duration:  {result.duration_sec:.1f}s")
    print(f"Iterations: {num_workload}/{num_iterations}")
    if result.error_message:
        print(f"Error:     {result.error_message}")

    if workload_iterations:
        all_metrics: set[str] = set()
        for it in workload_iterations:
            all_metrics.update(it.metrics.keys())

        if all_metrics:
            print()
            print("Metrics:")
            for metric_name in sorted(all_metrics):
                raw_values = [
                    it.metrics[metric_name]
                    for it in workload_iterations
                    if metric_name in it.metrics
                ]
                # Flatten: aggregation=all produces lists per iteration
                flat: list[float] = []
                for v in raw_values:
                    if v is None:
                        continue
                    if isinstance(v, list):
                        flat.extend(v)
                    else:
                        flat.append(v)
                if not flat:
                    print(f"  {metric_name}: N/A  (no matches)")
                elif len(flat) == 1:
                    print(f"  {metric_name}: {flat[0]:.2f}")
                else:
                    mean_val = sum(flat) / len(flat)
                    print(f"  {metric_name}: {mean_val:.2f}  (mean of {len(flat)})")

    print()


def cmd_campaign(args: argparse.Namespace) -> None:
    """Execute `kmtf campaign` subcommand."""
    logger = logging.getLogger(__name__)

    config = load_campaign(args.config)

    # Collect spec file paths from --specs-dir and --spec
    spec_paths: set[str] = set()
    if args.specs_dir:
        dir_glob = os.path.join(args.specs_dir, "*.yaml")
        spec_paths.update(glob.glob(dir_glob))
    if args.spec:
        spec_paths.update(args.spec)

    spec_paths_list = sorted(spec_paths)
    if not spec_paths_list:
        print(
            "No spec files found. Provide --specs-dir, --spec, or both.",
            file=sys.stderr,
        )
        sys.exit(1)

    # Distinct spec names for duplicate detection
    seen_names: set[str] = set()
    specs: list[Spec] = []
    for sp in spec_paths_list:
        try:
            s = load_spec(sp)
            if s.name in seen_names:
                logger.warning(
                    "Spec name %r already loaded from another file, skipping %s",
                    s.name,
                    sp,
                )
                continue
            seen_names.add(s.name)
            specs.append(s)
        except SpecError as exc:
            logger.error("Failed to load spec %s: %s", sp, exc)
            raise

    if not specs:
        print("No valid spec files found.", file=sys.stderr)
        sys.exit(1)

    existing_state = load_state(STATE_PATH)
    if existing_state is not None:
        # Interactive: ask whether to restart. systemd: auto-resume.
        if sys.stdin.isatty():
            print(f"A campaign is already in progress (cycle {existing_state.cycle}).")
            print(f"Use 'kmtf status' to view progress.")
            answer = input("Do you want to restart the campaign? [y/N]: ").strip().lower()
            if answer not in ("y", "yes"):
                print("Aborted.")
                return
            try:
                os.remove(STATE_PATH)
            except FileNotFoundError:
                pass
        else:
            logger.info(
                "Resuming campaign (cycle %d, kernel_index=%d)",
                existing_state.cycle,
                existing_state.kernel_index,
            )

    logger.info("Installing systemd unit: %s", CONTROLLER_UNIT)
    import shutil
    kmtf_exec = shutil.which("kmtf") or "/usr/local/bin/kmtf"
    config_abs = os.path.abspath(args.config)
    install_systemd_unit(
        exec_path=kmtf_exec,
        config_path=config_abs,
        specs_dir=os.path.abspath(args.specs_dir),
    )
    run_campaign(config, specs)


def cmd_query(args: argparse.Namespace) -> None:
    """Execute `kmtf query` subcommand."""
    logger = logging.getLogger(__name__)

    db_path = args.db if args.db is not None else DEFAULT_DB_PATH

    if not os.path.exists(db_path):
        logger.error("Database not found: %s", db_path)
        print(f"Error: database not found at {db_path}", file=sys.stderr)
        sys.exit(1)

    if args.list_kernels:
        kernels = get_all_kernels(db_path)
        for k in kernels:
            print(k)
        return

    if args.list_workloads:
        workloads = get_all_workloads(db_path)
        for w in workloads:
            print(w)
        return

    # Aggregate mode: show mean/stddev per kernel for a given workload + metric
    if args.aggregate:
        parts = args.aggregate.split("/")
        if len(parts) != 2:
            print(
                "Error: --aggregate format is <workload>/<metric>",
                file=sys.stderr,
            )
            sys.exit(1)
        wname, mname = parts
        result = aggregate(workload=wname, metric=mname, db_path=db_path)
        if not result:
            print(f"No data found for {wname}/{mname}")
            return
        print(f"{wname} / {mname}")
        print("-" * 50)
        for kl, (mean_val, stddev_val) in sorted(result.items()):
            print(f"  {kl:20s}  mean={mean_val:.2f}  stddev={stddev_val:.2f}")
        return

    # General query with optional filters
    results = query(
        kernel=args.kernel,
        workload=args.workload,
        since=args.since,
        until=args.until,
        db_path=db_path,
    )

    if not results:
        print("No results found.")
        return

    for run in results:
        status_marker = "✓" if run.status.value == "completed" else "✗"
        print(
            f"{status_marker} {run.timestamp}  "
            f"kernel={run.kernel_label}  workload={run.workload}  "
            f"duration={run.duration_sec:.1f}s  status={run.status.value}"
        )
        if run.error_message:
            print(f"    error: {run.error_message}")


def cmd_report(args: argparse.Namespace) -> None:
    """Execute `kmtf report` subcommand."""
    logger = logging.getLogger(__name__)

    db_path = args.db if args.db is not None else DEFAULT_DB_PATH

    if not os.path.exists(db_path):
        logger.error("Database not found: %s", db_path)
        print(f"Error: database not found at {db_path}", file=sys.stderr)
        sys.exit(1)

    generate_report(
        store_path=db_path,
        baseline_label=args.baseline,
        fmt=args.format,
        output=args.output,
        workload=args.workload,
    )


def cmd_status(args: argparse.Namespace) -> None:
    """Execute `kmtf status` subcommand."""
    logger = logging.getLogger(__name__)

    if not os.path.exists(STATE_PATH):
        print("No campaign in progress.")
        return

    state = load_state(STATE_PATH)
    if state is None:
        print("No campaign in progress.")
        return

    print("Campaign Status")
    print("===============")
    print(f"Config:     {state.campaign_file}")
    print(f"Updated:    {state.timestamp}")
    print(f"Cycle:      {state.cycle}")
    print(f"Next index: {state.kernel_index}")
    print()

    # Try to load the campaign config to show total cycles
    total_cycles: int | None = None
    kernel_order: list[str] = []
    try:
        cfg = load_campaign(state.campaign_file)
        total_cycles = cfg.cycles
        kernel_order = list(cfg.order)
    except (FileNotFoundError, ConfigError, CampaignError) as exc:
        logger.warning("Could not load campaign config for totals: %s", exc)

    print("Kernel Progress")
    print("---------------")
    for label, completed in state.completed_kernels.items():
        if total_cycles is not None:
            print(f"  {label:20s}  {completed}/{total_cycles} cycles")
        else:
            print(f"  {label:20s}  {completed} cycles completed")

    if kernel_order and state.kernel_index < len(kernel_order):
        current_label = kernel_order[state.kernel_index]
        print()
        print(f"Current kernel: {current_label}")

    print()


def cmd_cancel(args: argparse.Namespace) -> None:
    """Execute `kmtf cancel` subcommand."""
    logger = logging.getLogger(__name__)

    removed_state = False
    if os.path.exists(STATE_PATH):
        try:
            os.remove(STATE_PATH)
            logger.info("Removed state file: %s", STATE_PATH)
            removed_state = True
        except OSError as exc:
            logger.error("Failed to remove state file: %s", exc)
            print(f"Error: cannot remove {STATE_PATH}: {exc}", file=sys.stderr)
            sys.exit(1)

    # Disable the systemd unit
    import subprocess

    try:
        result = subprocess.run(
            ["systemctl", "disable", CONTROLLER_UNIT],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            stderr = result.stderr.strip()
            logger.warning("systemctl disable returned non-zero: %s", stderr)
            if "not loaded" in stderr or "No such file" in stderr:
                logger.info("Unit not installed, nothing to disable.")
            else:
                print(f"Warning: systemctl disable failed: {stderr}")
        else:
            logger.info("Disabled systemd unit: %s", CONTROLLER_UNIT)
    except FileNotFoundError:
        logger.warning("systemctl not found; cannot disable unit.")
    except subprocess.TimeoutExpired:
        logger.warning("systemctl disable timed out.")

    if removed_state:
        print("Campaign cancelled. State file removed.")
    else:
        print("No active campaign to cancel.")


def main() -> None:
    """KMTF CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="kmtf",
        description="Kernel Microbenchmark Test Framework",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable debug logging",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # kmtf run
    run_parser = subparsers.add_parser("run", help="Run a single workload")
    run_parser.add_argument(
        "--spec", required=True,
        help="Path to workload spec YAML",
    )
    run_parser.add_argument(
        "--result-dir",
        default=_get_default_result_dir(),
        help="Result output directory (default: ./results)",
    )

    # kmtf campaign
    campaign_parser = subparsers.add_parser(
        "campaign",
        help="Start a multi-kernel campaign",
    )
    campaign_parser.add_argument(
        "--config", required=True,
        help="Path to kernels.yaml",
    )
    campaign_parser.add_argument(
        "--specs-dir",
        default="./specs",
        help="Directory with spec YAML files (default: ./specs)",
    )

    campaign_parser.add_argument(
        "--spec",
        action="append",
        default=None,
        help="Path to a single spec YAML file (may be given multiple times)",
    )

    # kmtf report
    report_parser = subparsers.add_parser(
        "report",
        help="Generate comparison report",
    )
    report_parser.add_argument(
        "--baseline", required=True,
        help="Baseline kernel label",
    )
    report_parser.add_argument(
        "--format",
        choices=["table", "json", "html"],
        default="table",
        help="Output format (default: table)",
    )
    report_parser.add_argument(
        "--output", default=None,
        help="Output file path (default: stdout)",
    )
    report_parser.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help="SQLite database path",
    )
    report_parser.add_argument(
        "--workload", default=None,
        help="Filter by workload name (default: all workloads)",
    )

    # kmtf query
    query_parser = subparsers.add_parser(
        "query",
        help="Query historical results",
    )
    query_parser.add_argument(
        "--kernel",
        default=None,
        help="Filter by kernel label",
    )
    query_parser.add_argument(
        "--workload",
        default=None,
        help="Filter by workload name",
    )
    query_parser.add_argument(
        "--since",
        default=None,
        help="ISO 8601 lower bound on timestamp (inclusive)",
    )
    query_parser.add_argument(
        "--until",
        default=None,
        help="ISO 8601 upper bound on timestamp (inclusive)",
    )
    query_parser.add_argument(
        "--aggregate",
        default=None,
        help="Aggregate stats: <workload>/<metric>",
    )
    query_parser.add_argument(
        "--list-kernels",
        action="store_true",
        help="List all kernel labels in the database",
    )
    query_parser.add_argument(
        "--list-workloads",
        action="store_true",
        help="List all workload names in the database",
    )
    query_parser.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help="SQLite database path",
    )

    # kmtf status
    subparsers.add_parser("status", help="Show campaign progress")

    # kmtf cancel
    subparsers.add_parser("cancel", help="Cancel running campaign")

    args = parser.parse_args()

    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    try:
        if args.command == "run":
            cmd_run(args)
        elif args.command == "campaign":
            cmd_campaign(args)
        elif args.command == "report":
            cmd_report(args)
        elif args.command == "query":
            cmd_query(args)
        elif args.command == "status":
            cmd_status(args)
        elif args.command == "cancel":
            cmd_cancel(args)
        else:
            parser.print_help()
            sys.exit(1)
    except (SpecError, ConfigError) as exc:
        logging.getLogger(__name__).error("%s", exc)
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    except CampaignError as exc:
        logging.getLogger(__name__).error("%s", exc)
        print(f"Campaign error: {exc}", file=sys.stderr)
        sys.exit(2)
    except KMTFError as exc:
        logging.getLogger(__name__).error("%s", exc)
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    main()
