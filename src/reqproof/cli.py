"""Command-line interface: ``reqproof <command>``.

Exit codes: 0 success · 1 quality/verification gate failed · 2 usage or configuration error.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import shlex
import shutil
import sys
from importlib import resources
from pathlib import Path

import yaml
from pydantic import ValidationError

from . import __version__
from .config import CONFIG_FILENAME, find_root, load_config, write_template
from .handoff import handoff
from .models import Approval, GateVerdict, Spec
from .pipeline import TEXT_SUFFIXES, IntakeError, read_source, run_analysis
from .quality import RULES
from .report import evidence_markdown, gherkin_features, sarif, spec_markdown, trace_csv
from .store import Store
from .trust import is_trusted, trust
from .verify import VerificationError, spec_digest, verify

_COLORS = {"pass": "\033[32m", "warn": "\033[33m", "fail": "\033[31m"}  # nosec B105 - verdict names, not passwords


def _c(verdict: str) -> str:
    if not sys.stdout.isatty():
        return verdict.upper()
    return f"{_COLORS.get(verdict, '')}{verdict.upper()}\033[0m"


def _gate_exit(verdict: GateVerdict, fail_on: str) -> int:
    if fail_on == "never":
        return 0
    if verdict is GateVerdict.FAIL:
        return 1
    if verdict is GateVerdict.WARN and fail_on == "warn":
        return 1
    return 0


def _expand(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            files += sorted(
                f
                for f in p.rglob("*")
                if f.is_file()
                and f.suffix.lower() in TEXT_SUFFIXES
                and not any(part.startswith(".") for part in f.relative_to(p).parts)
            )
        else:
            files.append(p)
    return files


def _require_spec(store: Store) -> Spec:
    spec = store.load_spec()
    if spec is None:
        raise SystemExit("No specification found. Run `reqproof analyze <files>` first.")
    return spec


# --------------------------------------------------------------------------- commands


def cmd_init(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    cfg_path = root / CONFIG_FILENAME
    if cfg_path.exists() and not args.force:
        print(f"{cfg_path} already exists (use --force to overwrite).")
    else:
        write_template(root, args.project or root.name)
        print(f"Created {cfg_path}")
    Store(root).ensure()
    print("Created .reqproof/  — next: reqproof analyze <requirements files or folder>")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    root = find_root(Path.cwd())
    cfg = load_config(root)
    store = Store(root)
    sources = []
    for f in _expand(args.paths):
        try:
            display = str(f.resolve().relative_to(root)) if f.resolve().is_relative_to(root) else str(f)
            src = read_source(f, display)
        except IntakeError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.format != "auto":
            src.format = args.format
        sources.append(src)
    if not sources:
        print("error: no input files found", file=sys.stderr)
        return 2
    use_llm = {"auto": None, "on": True, "off": False}[args.llm]
    result = run_analysis(sources, cfg, previous=store.load_spec(), use_llm=use_llm)
    spec = result.spec
    run_id = store.save_spec(spec)
    for w in result.warnings:
        print(f"warning: {w}", file=sys.stderr)
    q = spec.quality
    if q is None:  # pragma: no cover - run_analysis always sets quality
        raise RuntimeError("analysis produced no quality report")
    if args.sarif:
        Path(args.sarif).write_text(json.dumps(sarif(spec), indent=2), encoding="utf-8")
    if args.json:
        print(spec.model_dump_json(indent=2))
    else:
        print(
            f"Analyzed {len(sources)} source(s): {len(spec.requirements)} requirements, {len(spec.stories)} stories, "
            f"{len(spec.acceptance_criteria)} acceptance criteria."
        )
        print(
            f"Quality gate: {_c(q.verdict.value)}  score {q.score:g}/100  "
            f"errors {q.counts['error']}  warnings {q.counts['warning']}  info {q.counts['info']}"
        )
        for finding in [x for x in q.findings if x.severity.value != "info"][: args.show]:
            ids = ",".join(finding.requirement_ids) or "doc"
            print(f"  {finding.severity.value:<7} {finding.rule_id} {ids:<16} {finding.message}")
        hidden = len([f for f in q.findings if f.severity.value != "info"]) - args.show
        if hidden > 0:
            print(f"  … {hidden} more. See .reqproof/SPEC.md")
        if spec.usage:
            print(
                f"LLM tokens: {sum(u.input_tokens for u in spec.usage)} in / "
                f"{sum(u.output_tokens for u in spec.usage)} out"
            )
        print(f"Saved .reqproof/spec.json and .reqproof/SPEC.md (run {run_id}).")
    return _gate_exit(q.verdict, args.fail_on)


def cmd_show(args: argparse.Namespace) -> int:
    spec = _require_spec(Store(find_root()))
    print(spec.model_dump_json(indent=2) if args.json else spec_markdown(spec))
    return 0


def cmd_handoff(args: argparse.Namespace) -> int:
    root = find_root()
    spec = _require_spec(Store(root))
    targets = tuple(t.strip() for t in args.targets.split(",") if t.strip())
    for path, status in handoff(spec, root, targets).items():
        print(f"{status:>9}  {path}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    root = find_root()
    cfg = load_config(root)
    store = Store(root)
    spec = _require_spec(store)
    if not args.junit and not is_trusted(root, cfg.verify.command):
        if args.trust or _confirm_command(cfg.verify.command):
            trust(root, cfg.verify.command)
        else:
            command = shlex.join(cfg.verify.command)
            print(
                f"error: the test command has not been approved for this workspace:\n  {command}\n"
                "Run `reqproof trust` after reviewing it, or pass --trust.",
                file=sys.stderr,
            )
            return 2
    try:
        ev = verify(spec, cfg, root, junit_file=Path(args.junit) if args.junit else None)
    except VerificationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    run_id = store.save_evidence(ev)
    if args.json:
        print(ev.model_dump_json(indent=2))
    else:
        s = ev.summary
        print(
            f"Verification: {_c(ev.verdict.value)}  tests {s['tests']} (passed {s['passed']}, failed {s['failed']}, "
            f"skipped {s['skipped']}, linked {s['linked_tests']})"
        )
        print(
            f"  requirements verified {s['requirements_verified']}/{s['requirements']} · "
            f"criteria verified {s['criteria_verified']}/{s['criteria']}"
        )
        for r in ev.reasons[: args.show]:
            print(f"  - {r}")
        print(f"Saved .reqproof/evidence.json and .reqproof/EVIDENCE.md (run {run_id}).")
    return _gate_exit(ev.verdict, args.fail_on)


def _confirm_command(command: list[str]) -> bool:
    if not sys.stdin.isatty():
        return False
    print(f"reqproof will run this test command from reqproof.yaml:\n  {shlex.join(command)}")
    return input("Trust it for this workspace? [y/N] ").strip().lower() in {"y", "yes"}


def cmd_trust(args: argparse.Namespace) -> int:
    root = find_root()
    cfg = load_config(root)
    command = cfg.verify.command
    print(f"Workspace: {root}\nTest command: {shlex.join(command)}")
    if is_trusted(root, command):
        print("Already trusted.")
        return 0
    if not args.yes and not _confirm_command(command):
        print("Not trusted. Re-run in a terminal, or with --yes after reviewing the command.", file=sys.stderr)
        return 2
    path = trust(root, command)
    print(f"Trusted. Recorded in {path}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    root = find_root()
    store = Store(root)
    spec = _require_spec(store)
    if args.format == "md":
        out = spec_markdown(spec)
    elif args.format == "sarif":
        out = json.dumps(sarif(spec), indent=2)
    elif args.format in ("evidence", "csv"):
        ev = store.load_evidence()
        if ev is None:
            print("error: no evidence yet; run `reqproof verify`", file=sys.stderr)
            return 2
        out = evidence_markdown(ev) if args.format == "evidence" else trace_csv(ev)
    else:
        out = "\n".join(f"# --- {name}\n{body}" for name, body in gherkin_features(spec).items())
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
        print(f"Wrote {args.output}")
    else:
        print(out)
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    store = Store(find_root())
    spec = _require_spec(store)
    spec.approvals.append(Approval(approver=args.by, spec_sha256=spec_digest(spec), note=args.note))
    store.save_spec(spec, kind="approve")
    print(f"Recorded approval by {args.by} for spec {spec_digest(spec)[:12]}…")
    return 0


def cmd_rules(args: argparse.Namespace) -> int:
    for r in RULES.values():
        print(f"{r.id}  {r.severity.value:<7} {r.name:<30} [{r.characteristic}] {r.description}")
    return 0


def cmd_hook(args: argparse.Namespace) -> int:
    from .hooks import session_start_hook, stop_hook

    stdin_text = sys.stdin.read() if not sys.stdin.isatty() else ""
    handler = stop_hook if args.event == "stop" else session_start_hook
    try:
        code, out = handler(stdin_text)
    except Exception as exc:  # an internal bug must not wedge the session
        if args.event == "stop":  # but it must not silently approve "done" either
            print(json.dumps({"systemMessage": f"reqproof hook error ({exc}); evidence was NOT checked."}))
        else:
            print(f"reqproof hook error: {exc}", file=sys.stderr)
        return 0
    if out:
        print(out)
    return code


def cmd_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn

        from .server import create_app
    except ImportError:
        print("The web UI needs extras: pip install 'reqproof[server]'", file=sys.stderr)
        return 2
    root = find_root()
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(
            "warning: the v0.1 server has no authentication; only bind to non-local addresses on a trusted network.",
            file=sys.stderr,
        )
    print(f"reqproof UI for {root} → http://{args.host}:{args.port}")
    extra = () if args.host in ("127.0.0.1", "localhost", "::1") or _is_wildcard(args.host) else (args.host,)
    uvicorn.run(create_app(root, extra), host=args.host, port=args.port, log_level="warning")
    return 0


def _is_wildcard(host: str) -> bool:
    """A wildcard bind address keeps the local-only Host allow-list (remote browsers are refused)."""
    try:
        return ipaddress.ip_address(host).is_unspecified
    except ValueError:
        return False


def cmd_mcp(args: argparse.Namespace) -> int:
    try:
        from .mcp_server import main as mcp_main
    except ImportError:
        print("The MCP server needs extras: pip install 'reqproof[mcp]'", file=sys.stderr)
        return 2
    mcp_main()
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    target = Path(args.dir).resolve()
    if target.exists() and any(target.iterdir()):
        print(f"error: {target} exists and is not empty", file=sys.stderr)
        return 2
    demo = resources.files("reqproof") / "demo"
    with resources.as_file(demo) as demo_path:
        shutil.copytree(demo_path, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    print(f"Created a synthetic demo project in {target}")
    print(f"Next:\n  cd {target}\n  reqproof analyze notes/\n  reqproof handoff\n  reqproof verify")
    return 0


# --------------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="reqproof", description="Requirements quality gates and test evidence for AI coding agents."
    )
    p.add_argument("--version", action="version", version=f"reqproof {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="create reqproof.yaml and .reqproof/")
    s.add_argument("dir", nargs="?", default=".")
    s.add_argument("--project")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("analyze", help="extract requirements, run quality gates, draft stories and criteria")
    s.add_argument(
        "paths",
        nargs="+",
        help="files or folders (Markdown, text, transcripts, Spec Kit, OpenSpec, .feature)",
    )
    s.add_argument("--format", choices=["auto", "text", "speckit", "openspec", "gherkin"], default="auto")
    s.add_argument(
        "--llm",
        choices=["auto", "on", "off"],
        default="auto",
        help="auto uses the configured provider; offline is deterministic",
    )
    s.add_argument("--sarif", help="also write SARIF 2.1.0 findings to this path")
    s.add_argument("--json", action="store_true")
    s.add_argument("--show", type=int, default=15, help="max findings to print")
    s.add_argument("--fail-on", choices=["fail", "warn", "never"], default="fail")
    s.set_defaults(func=cmd_analyze)

    s = sub.add_parser("show", help="print the current specification")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("handoff", help="write CLAUDE.md / AGENTS.md instructions, task plan and .feature files")
    s.add_argument("--targets", default="CLAUDE.md,AGENTS.md")
    s.set_defaults(func=cmd_handoff)

    s = sub.add_parser("verify", help="run tests (or import JUnit XML) and produce traceable evidence")
    s.add_argument("--junit", help="use an existing JUnit XML file instead of running verify.command")
    s.add_argument("--trust", action="store_true", help="approve verify.command for this workspace and run it")
    s.add_argument("--json", action="store_true")
    s.add_argument("--show", type=int, default=10)
    s.add_argument("--fail-on", choices=["fail", "warn", "never"], default="fail")
    s.set_defaults(func=cmd_verify)

    s = sub.add_parser("trust", help="approve the test command in reqproof.yaml for this workspace")
    s.add_argument("--yes", action="store_true", help="approve without an interactive prompt")
    s.set_defaults(func=cmd_trust)

    s = sub.add_parser("report", help="export the spec or evidence")
    s.add_argument("--format", choices=["md", "sarif", "evidence", "csv", "features"], default="md")
    s.add_argument("--output", "-o")
    s.set_defaults(func=cmd_report)

    s = sub.add_parser("approve", help="record a human approval of the current spec")
    s.add_argument("--by", required=True)
    s.add_argument("--note")
    s.set_defaults(func=cmd_approve)

    s = sub.add_parser("rules", help="list quality rules")
    s.set_defaults(func=cmd_rules)

    s = sub.add_parser("hook", help="Claude Code hook entry point (reads hook JSON on stdin)")
    s.add_argument("event", choices=["stop", "session-start"])
    s.set_defaults(func=cmd_hook)

    s = sub.add_parser("serve", help="start the local web UI and REST API")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("mcp", help="run the MCP server on stdio")
    s.set_defaults(func=cmd_mcp)

    s = sub.add_parser("demo", help="create a synthetic demo project")
    s.add_argument("dir", nargs="?", default="reqproof-demo")
    s.set_defaults(func=cmd_demo)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print(f"error: {exc.code}", file=sys.stderr)
            return 2
        raise
    except (ValueError, OSError, yaml.YAMLError, ValidationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
