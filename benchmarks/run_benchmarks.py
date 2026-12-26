from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKLOAD_ROOT = Path(__file__).resolve().parent / "workloads"
DEFAULT_RUNS = 5
DEFAULT_WARMUPS = 1
DEFAULT_BUILD_RUNS = 2
PROCESS_TIMEOUT_SECONDS = 300


@dataclass(frozen=True, slots=True)
class Workload:
    name: str
    expected_output: str

    @property
    def sakust_source(self) -> Path:
        return WORKLOAD_ROOT / f"{self.name}.sak"

    @property
    def python_source(self) -> Path:
        return WORKLOAD_ROOT / f"{self.name}.py"

    @property
    def rust_source(self) -> Path:
        return WORKLOAD_ROOT / f"{self.name}.rs"


WORKLOADS = (
    Workload("sum_loop", "4999999950000000\n"),
    Workload("function_calls", "50000000\n"),
    Workload("branching", "-25000000\n"),
    Workload("array_sum", "499999500000\n"),
    Workload("string_bytes", "664500000\n"),
)


@dataclass(frozen=True, slots=True)
class Implementation:
    name: str
    executable: Path
    command: tuple[str, ...]


def _stats(samples: list[float]) -> dict[str, float | list[float]]:
    if not samples:
        raise ValueError("benchmark requires at least one sample")
    return {
        "samples_ms": [round(sample, 3) for sample in samples],
        "min_ms": round(min(samples), 3),
        "median_ms": round(statistics.median(samples), 3),
        "max_ms": round(max(samples), 3),
        "stdev_ms": round(statistics.pstdev(samples), 3),
    }


def _run(command: tuple[str, ...], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=PROCESS_TIMEOUT_SECONDS,
        creationflags=creation_flags,
    )


def _format_command(command: tuple[str, ...]) -> str:
    return subprocess.list2cmdline(list(command))


def _require_success(result: subprocess.CompletedProcess[str], command: tuple[str, ...]) -> None:
    if result.returncode == 0:
        return
    details = result.stderr.strip() or result.stdout.strip() or "no diagnostic output"
    raise RuntimeError(
        f"command failed with exit code {result.returncode}: "
        f"{_format_command(command)}\n{details}"
    )


def _find_rustc() -> tuple[Path, str]:
    candidates: list[Path] = []
    rustup_home = Path(os.environ.get("RUSTUP_HOME", Path.home() / ".rustup"))
    candidates.extend(
        sorted(
            rustup_home.glob("toolchains/stable-*/bin/rustc.exe"),
            reverse=True,
        )
    )
    candidates.extend(
        [
            Path.home() / ".cargo" / "bin" / "rustc.exe",
            Path(shutil.which("rustc") or "rustc"),
        ]
    )

    seen: set[Path] = set()
    failures: list[str] = []
    for candidate in candidates:
        # rustup dispatches by argv[0]. Resolving its rustc symlink invokes
        # the toolchain manager itself instead of the compiler on Linux.
        candidate = candidate.absolute() if candidate.exists() else candidate
        if candidate in seen:
            continue
        seen.add(candidate)
        if not candidate.is_file() and candidate.name != "rustc":
            continue
        command = (str(candidate), "--version")
        try:
            result = _run(command, cwd=PROJECT_ROOT)
        except OSError as error:
            failures.append(f"{candidate}: {error}")
            continue
        if result.returncode == 0 and result.stdout.strip():
            return candidate, result.stdout.strip()
        failures.append(f"{candidate}: exit {result.returncode}")

    detail = "; ".join(failures) if failures else "no rustc executable found"
    raise RuntimeError(f"Rust benchmark unavailable: {detail}")


def _build_commands(
    workload: Workload,
    artifact_root: Path,
    rustc: Path,
) -> tuple[
    list[Implementation],
    tuple[str, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    sakust_executable = artifact_root / f"{workload.name}-sakust.exe"
    python_executable = Path(sys.executable)
    rust_release_executable = artifact_root / f"{workload.name}-rust-release.exe"
    rust_checked_executable = artifact_root / f"{workload.name}-rust-checked.exe"

    sakust_command = (
        str(python_executable),
        "-m",
        "sakust",
        "build",
        str(workload.sakust_source),
        "-o",
        str(sakust_executable),
    )
    rust_base_command = (
        str(rustc),
        "--edition=2021",
        "-C",
        "opt-level=3",
        "-C",
        "codegen-units=1",
        str(workload.rust_source),
    )
    rust_release_command = (
        *rust_base_command,
        "-C",
        "overflow-checks=off",
        "-o",
        str(rust_release_executable),
    )
    rust_checked_command = (
        *rust_base_command,
        "-C",
        "overflow-checks=on",
        "-o",
        str(rust_checked_executable),
    )

    return (
        Implementation("Sakust", sakust_executable, (str(sakust_executable),)),
        Implementation(
            "Python", python_executable, (str(python_executable), str(workload.python_source))
        ),
        Implementation("Rust release", rust_release_executable, (str(rust_release_executable),)),
        Implementation("Rust checked", rust_checked_executable, (str(rust_checked_executable),)),
    ), sakust_command, rust_release_command, rust_checked_command


def _measure_build(
    command: tuple[str, ...], *, cwd: Path, runs: int
) -> dict[str, float | list[float]]:
    samples: list[float] = []
    for _ in range(runs):
        started = time.perf_counter()
        result = _run(command, cwd=cwd)
        elapsed_ms = (time.perf_counter() - started) * 1000
        _require_success(result, command)
        samples.append(elapsed_ms)
    return _stats(samples)


def _run_and_validate(implementation: Implementation, workload: Workload) -> None:
    result = _run(implementation.command, cwd=PROJECT_ROOT)
    _require_success(result, implementation.command)
    if result.stdout != workload.expected_output:
        raise RuntimeError(
            f"{implementation.name}/{workload.name} produced "
            f"{result.stdout!r}, expected {workload.expected_output!r}"
        )


def _measure_runtimes(
    implementations: list[Implementation],
    workload: Workload,
    *,
    warmups: int,
    runs: int,
) -> dict[str, dict[str, float | list[float]]]:
    for implementation in implementations:
        for _ in range(warmups):
            _run_and_validate(implementation, workload)

    samples: dict[str, list[float]] = {
        implementation.name: [] for implementation in implementations
    }
    for round_number in range(runs):
        for offset in range(len(implementations)):
            implementation = implementations[(round_number + offset) % len(implementations)]
            started = time.perf_counter()
            _run_and_validate(implementation, workload)
            samples[implementation.name].append((time.perf_counter() - started) * 1000)
    return {
        name: _stats(implementation_samples)
        for name, implementation_samples in samples.items()
    }


def _build_workload(
    workload: Workload,
    artifact_root: Path,
    rustc: Path,
    build_runs: int,
) -> tuple[list[Implementation], dict[str, dict[str, float | list[float]] | None]]:
    implementations, sakust_command, rust_release_command, rust_checked_command = _build_commands(
        workload, artifact_root, rustc
    )
    sakust, python, rust_release, rust_checked = implementations
    build_stats = {
        "Sakust": _measure_build(sakust_command, cwd=PROJECT_ROOT, runs=build_runs),
        "Python": None,
        "Rust release": _measure_build(rust_release_command, cwd=PROJECT_ROOT, runs=build_runs),
        "Rust checked": _measure_build(rust_checked_command, cwd=PROJECT_ROOT, runs=build_runs),
    }
    return [sakust, python, rust_release, rust_checked], build_stats


def _parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run reproducible Sakust/Python/Rust runtime benchmarks."
    )
    parser.add_argument(
        "--workload",
        choices=[workload.name for workload in WORKLOADS],
        action="append",
        help="benchmark only this workload; repeat to select several",
    )
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS)
    parser.add_argument("--warmups", type=int, default=DEFAULT_WARMUPS)
    parser.add_argument("--build-runs", type=int, default=DEFAULT_BUILD_RUNS)
    parser.add_argument("--output", type=Path, help="write the JSON report to this path")
    options = parser.parse_args()
    for option_name in ("runs", "warmups", "build_runs"):
        if getattr(options, option_name) < 0:
            parser.error(f"--{option_name.replace('_', '-')} cannot be negative")
    if options.runs == 0:
        parser.error("--runs must be greater than zero")
    if options.build_runs == 0:
        parser.error("--build-runs must be greater than zero")
    return options


def _report_environment(rust_version: str) -> dict[str, str | int]:
    processor = platform.processor() or platform.uname().processor or "unknown"
    return {
        "os": platform.platform(),
        "cpu": processor,
        "logical_cpus": os.cpu_count() or 0,
        "python": platform.python_version(),
        "sakust": _sakust_version(),
        "rust": rust_version,
        "native_backend": ("MSVC x64 /O2 /GL /MT" if os.name == "nt" else
                           f"{os.environ.get('CC', 'cc')} -std=c11 -O2 -lm"),
    }


def _sakust_version() -> str:
    command = (sys.executable, "-m", "sakust", "--version")
    result = _run(command, cwd=PROJECT_ROOT)
    _require_success(result, command)
    return result.stdout.strip()


def _print_report(report: dict[str, object]) -> None:
    print(f"Environment: {json.dumps(report['environment'], ensure_ascii=False)}")
    print(
        f"Samples: warmups={report['settings']['warmups']} "
        f"runtime_runs={report['settings']['runs']} "
        f"build_runs={report['settings']['build_runs']}"
    )
    for workload in report["workloads"]:
        print(f"\n{workload['name']} (expected {workload['expected_output'].strip()}):")
        print("implementation  build median (ms)  runtime median (ms)  runtime stdev (ms)  exe bytes")
        for result in workload["results"]:
            build = result["build"]
            build_median = "n/a" if build is None else f"{build['median_ms']:.3f}"
            runtime = result["runtime"]
            executable_size = result["executable_bytes"]
            print(
                f"{result['implementation']:<14} {build_median:>18} "
                f"{runtime['median_ms']:>19.3f} {runtime['stdev_ms']:>19.3f} "
                f"{executable_size if executable_size is not None else 'n/a':>10}"
            )


def main() -> int:
    options = _parse_arguments()
    selected_names = set(options.workload or [workload.name for workload in WORKLOADS])
    selected_workloads = [
        workload for workload in WORKLOADS if workload.name in selected_names
    ]
    rustc, rust_version = _find_rustc()
    report: dict[str, object] = {
        "schema": 2,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "environment": _report_environment(rust_version),
        "settings": {
            "runs": options.runs,
            "warmups": options.warmups,
            "build_runs": options.build_runs,
            "runtime_timeout_seconds": PROCESS_TIMEOUT_SECONDS,
        },
        "workloads": [],
    }

    with tempfile.TemporaryDirectory(prefix="sakust-bench-") as temporary_directory:
        artifact_root = Path(temporary_directory)
        for workload in selected_workloads:
            implementations, build_stats = _build_workload(
                workload,
                artifact_root,
                rustc,
                options.build_runs,
            )
            runtime_stats = _measure_runtimes(
                implementations,
                workload,
                warmups=options.warmups,
                runs=options.runs,
            )
            results = []
            for implementation in implementations:
                executable_bytes = (
                    implementation.executable.stat().st_size
                    if implementation.name != "Python"
                    else None
                )
                results.append(
                    {
                        "implementation": implementation.name,
                        "build": build_stats[implementation.name],
                        "runtime": runtime_stats[implementation.name],
                        "executable_bytes": executable_bytes,
                    }
                )
            report["workloads"].append(
                {
                    "name": workload.name,
                    "expected_output": workload.expected_output,
                    "source_sha256": {
                        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                        for path in (workload.sakust_source, workload.python_source, workload.rust_source)
                    },
                    "results": results,
                }
            )

    _print_report(report)
    if options.output is not None:
        options.output.parent.mkdir(parents=True, exist_ok=True)
        options.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"\nJSON report: {options.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
