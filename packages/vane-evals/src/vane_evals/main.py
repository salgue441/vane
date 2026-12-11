"""Command line of the evaluation harness.

``snapshot`` builds the frozen data, ``verify`` checks the golden cases against
it, ``run`` measures a model and ``selftest`` measures the harness itself with
a scripted model on the committed fixture.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from vane_agent.adapters.snapshot_catalog import load_catalog
from vane_agent.domain.guard import guard
from vane_evals.adapters.agent_under_test import AgentSetup, ModelChoice, open_agent
from vane_evals.adapters.dataset_files import LOCK_NAME, load_cases, read_lock, write_lock
from vane_evals.adapters.duckdb_reference import DuckDbReference
from vane_evals.adapters.oracle import PROVIDER, oracle_classifiers, oracle_registry
from vane_evals.adapters.snapshot_builder import (
    SnapshotBuildError,
    build_snapshot,
    snapshot_digest,
)
from vane_evals.app.run import run_cases
from vane_evals.app.verify import verify_cases
from vane_evals.domain.cases import Behaviour, Case, CaseError, Split
from vane_evals.domain.outcomes import CaseResult
from vane_evals.domain.report import to_document, to_markdown
from vane_evals.ports.reference import ReferenceQueryError
from vane_models.app.registry import ProviderRegistry
from vane_models.providers import default_registry
from vane_snapshots import SnapshotError, resolve_current

_GOLDEN = "evals/golden"
_FIXTURE = "services/replayer/tests/fixtures/weekend"
_TRAINING = "services/analytics-agent/training"
_MAX_ROWS = 100
_CLASSIFIERS = "\n## Classifiers\n\nOn held-out training examples.\n\n```text\n{report}\n```\n"
_EXPECTED_ERRORS = (OSError, CaseError, SnapshotBuildError, SnapshotError, ReferenceQueryError)


def build_parser() -> argparse.ArgumentParser:
    """Build the command line parser."""
    parser = argparse.ArgumentParser(prog="vane-eval", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    snapshot = commands.add_parser("snapshot", help="build the frozen snapshot from a dump")
    snapshot.add_argument("--dump", type=Path, required=True, help="Jolpica CSV directory")
    snapshot.add_argument("--out", type=Path, default=Path("var/evals/snapshot"))
    snapshot.add_argument("--warehouse", type=Path, default=Path("warehouse"))

    verify = commands.add_parser("verify", help="check the reference queries on a snapshot")
    verify.add_argument("--snapshot", type=Path, default=Path("var/evals/snapshot"))
    verify.add_argument("--record", action="store_true", help="record the results as expected")

    run_ = commands.add_parser("run", help="measure a model")
    run_.add_argument("--snapshot", type=Path, default=Path("var/evals/snapshot"))
    run_.add_argument("--provider", help="chat provider; default: the configured one")
    run_.add_argument("--model", help="chat model; default: the configured one")
    run_.add_argument("--embedder", help="embedding provider replacing the configured one")
    run_.add_argument("--training", type=Path, default=Path(_TRAINING))
    run_.add_argument("--out", type=Path, default=Path("var/evals/results"))

    selftest = commands.add_parser("selftest", help="test the harness with a scripted model")
    selftest.add_argument("--dump", type=Path, default=Path(_FIXTURE))
    selftest.add_argument("--warehouse", type=Path, default=Path("warehouse"))
    selftest.add_argument("--out", type=Path, default=Path("var/evals/results"))

    for command in (run_, selftest):
        command.add_argument("--split", choices=("dev", "holdout"))
        command.add_argument("--tier", type=int, choices=(1, 2, 3))
    for command in (verify, run_, selftest):
        command.add_argument("--cases", type=Path, default=Path(_GOLDEN))
        command.add_argument("--config", type=Path, default=Path("config"))
    return parser


def _snapshot(args: argparse.Namespace) -> int:
    ref = build_snapshot(args.dump, args.out, args.warehouse)
    print(f"published {ref.database_path}")
    return 0


def _verify(args: argparse.Namespace) -> int:
    cases = load_cases(args.cases)
    ref = resolve_current(args.snapshot)
    catalog = load_catalog(ref)
    lock = args.cases / LOCK_NAME
    digest = snapshot_digest(args.snapshot)
    expected = None
    if not args.record:
        recorded_digest, expected = read_lock(lock)
        if recorded_digest != digest:
            print(
                "note: this is not the dump the results were recorded on"
                f" ({digest[:12]} here, {recorded_digest[:12]} recorded)"
            )

    def refusal(sql: str) -> str | None:
        verdict = guard(sql, catalog, default_limit=_MAX_ROWS, max_limit=1000, max_nodes=2000)
        return None if verdict.allowed else ", ".join(v.value for v in verdict.violations)

    report = verify_cases(
        cases,
        DuckDbReference(ref.database_path),
        guard=refusal,
        max_rows=_MAX_ROWS,
        expected=expected,
    )
    for problem in report.problems:
        print(problem)
    print(f"{len(report.fingerprints)} reference queries, {len(report.problems)} problems")
    if args.record and not report.problems:
        write_lock(lock, digest, report.fingerprints)
        print(f"recorded in {lock}")
    return 1 if report.problems else 0


def _selected(args: argparse.Namespace) -> list[Case]:
    return [
        case
        for case in load_cases(args.cases)
        if args.split in (None, case.split.value) and args.tier in (None, case.tier)
    ]


def _progress(total: int) -> Callable[[CaseResult], None]:
    done = 0

    def show(result: CaseResult) -> None:
        nonlocal done
        done += 1
        # Held-out cases are counted but not named, so watching a run does not
        # reveal which of them fail.
        name, verdict = "(held out)", "done"
        if result.split is Split.DEV:
            name, verdict = result.id, "pass" if result.passed else "FAIL"
        print(f"{done:>3}/{total} {verdict} {result.latency_ms / 1000:6.1f}s {name}", flush=True)

    return show


def _measure(  # noqa: PLR0913 - the parts of one run
    cases: Sequence[Case],
    setup: AgentSetup,
    env: Mapping[str, str],
    registry: ProviderRegistry,
    out: Path,
    *,
    name: str | None = None,
    classifiers: bool = True,
) -> list[CaseResult]:
    ref = resolve_current(setup.snapshot_dir)
    with open_agent(setup, env, registry) as agent:
        report = agent.classifier_report() if classifiers else ""
        agent.warm_up()
        started = datetime.now(UTC)
        results = run_cases(
            cases, agent.service, DuckDbReference(ref.database_path), progress=_progress(len(cases))
        )
        meta = {
            "model": agent.model,
            "embedder": agent.embedder,
            "date": f"{started:%Y-%m-%d %H:%M} UTC",
            "dump": snapshot_digest(setup.snapshot_dir)[:12],
            "cases": f"{len(cases)} ({_digest(cases)})",
        }
        stem = name or re.sub(r"[^A-Za-z0-9.-]+", "_", agent.model.partition("/")[2])
    document = to_document(results, meta)
    markdown = to_markdown(results, meta)
    if report:
        document["classifiers"] = report
        markdown += _CLASSIFIERS.format(report=report)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{stem}.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    (out / f"{stem}.md").write_text(markdown, encoding="utf-8")
    print(f"\n{markdown}\nwritten to {out / stem}.json and .md")
    return results


def _digest(cases: Sequence[Case]) -> str:
    content = "".join(case.model_dump_json() for case in cases)
    return hashlib.sha256(content.encode()).hexdigest()[:12]


def _run(args: argparse.Namespace, env: Mapping[str, str], registry: ProviderRegistry) -> int:
    models = ModelChoice(args.provider, args.model, args.embedder)
    setup = AgentSetup(args.config, args.snapshot, args.training, models)
    _measure(_selected(args), setup, env, registry, args.out)
    return 0


def _selftest(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    cases = _selected(args)
    with tempfile.TemporaryDirectory(prefix="vane-eval-selftest-") as scratch:
        build_snapshot(args.dump, Path(scratch), args.warehouse)
        setup = AgentSetup(
            args.config,
            Path(scratch),
            Path(_TRAINING),
            ModelChoice(PROVIDER, "oracle", "hashing"),
            classifiers=oracle_classifiers(cases),
        )
        results = _measure(
            cases,
            setup,
            env,
            oracle_registry(cases),
            args.out,
            name="selftest",
            classifiers=False,
        )
    # Asking back is decided by the glossary, which is under test in the
    # benchmark, not here; everything else must come out right.
    broken = [
        r.id
        for r in results
        if r.sql_ok is False or (r.expect is not Behaviour.CLARIFY and not r.behaviour_ok)
    ]
    if broken:
        print(f"selftest failed: {', '.join(broken)}", file=sys.stderr)
    return 1 if broken else 0


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    *,
    registry_factory: Callable[[], ProviderRegistry] = default_registry,
) -> int:
    """Run the harness.

    Args:
        argv: Arguments after the program name; defaults to ``sys.argv``.
        env: Environment variables; defaults to ``os.environ``.
        registry_factory: Provides the model providers of ``run``.

    Returns:
        The process exit status.

    """
    args = build_parser().parse_args(argv)
    variables = os.environ if env is None else env
    try:
        if args.command == "snapshot":
            return _snapshot(args)
        if args.command == "verify":
            return _verify(args)
        if args.command == "run":
            return _run(args, variables, registry_factory())
        return _selftest(args, variables)
    except _EXPECTED_ERRORS as error:
        print(f"vane-eval: {error}", file=sys.stderr)
        return 1


def run() -> None:
    """Console script entry point."""
    raise SystemExit(main())
