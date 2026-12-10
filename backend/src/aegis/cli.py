"""``aegis`` command-line entrypoint.

aegis api            run the HTTP API
aegis worker         run the investigation orchestrator
aegis warden         run the remediation executor
aegis sentinel       run the anomaly detector
aegis migrate        apply database migrations
aegis bootstrap      create the four demo users (password from AEGIS_BOOTSTRAP_ADMIN_PASSWORD)
aegis create-user    create one user
aegis verify-audit   verify the audit hash chain
aegis openapi        write the OpenAPI document to a file
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
from pathlib import Path


def _run_api(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("aegis.main:app", host=args.host, port=args.port, proxy_headers=True, log_config=None)


def _migrate(_: argparse.Namespace) -> None:
    from alembic import command
    from alembic.config import Config

    here = Path(__file__).resolve().parents[2]
    cfg = Config(str(here / "alembic.ini"))
    cfg.set_main_option("script_location", str(here / "migrations"))
    command.upgrade(cfg, "head")
    print("migrations applied")


async def _create_user(username: str, display: str, role: str, password: str, *, exist_ok: bool) -> bool:
    from sqlalchemy import select

    from aegis.audit.chain import append_audit
    from aegis.db.models import User
    from aegis.db.session import dispose_engine, session_scope
    from aegis.security.passwords import hash_password

    try:
        async with session_scope() as s:
            if (await s.execute(select(User).where(User.username == username))).scalar_one_or_none():
                if exist_ok:
                    return False
                raise SystemExit(f"user {username} already exists")
            s.add(
                User(
                    username=username, display_name=display, role=role, password_hash=hash_password(password)
                )
            )
            await append_audit(s, actor="cli", action="user.create", subject=username, payload={"role": role})
        return True
    finally:
        await dispose_engine()


def _bootstrap(_: argparse.Namespace) -> None:
    from aegis.core.config import get_settings

    secret = get_settings().bootstrap_admin_password
    if secret is None or len(secret.get_secret_value()) < 12:
        raise SystemExit("Set AEGIS_BOOTSTRAP_ADMIN_PASSWORD (12+ characters) before running bootstrap.")
    pw = secret.get_secret_value()
    for username, display, role in [
        ("admin", "Admin", "admin"),
        ("approver", "Approver", "approver"),
        ("responder", "On-call Responder", "responder"),
        ("viewer", "Viewer", "viewer"),
    ]:
        made = asyncio.run(_create_user(username, display, role, pw, exist_ok=True))
        print(f"{'created' if made else 'exists '} {username:10} role={role}")


def _create_user_cmd(args: argparse.Namespace) -> None:
    pw = os.environ.get("AEGIS_NEW_USER_PASSWORD") or getpass.getpass("Password (12+ chars): ")
    if len(pw) < 12:
        raise SystemExit("password must be at least 12 characters")
    asyncio.run(
        _create_user(args.username, args.display_name or args.username, args.role, pw, exist_ok=False)
    )
    print(f"created {args.username}")


def _verify_audit(_: argparse.Namespace) -> None:
    from aegis.audit.chain import verify_chain
    from aegis.db.session import dispose_engine, session_scope

    async def run() -> int:
        async with session_scope() as s:
            rep = await verify_chain(s)
        await dispose_engine()
        print(json.dumps(rep.__dict__, indent=2))
        return 0 if rep.ok else 1

    sys.exit(asyncio.run(run()))


def _openapi(args: argparse.Namespace) -> None:
    from aegis.api.app import create_app

    Path(args.out).write_text(json.dumps(create_app().openapi(), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")


def _healthcheck(args: argparse.Namespace) -> None:
    """Container liveness: an HTTP probe, or the age of the heartbeat file for loop processes."""
    if args.heartbeat:
        from aegis.core.heartbeat import age_s

        age = age_s()
        sys.exit(0 if age is not None and age < args.heartbeat else 1)
    import urllib.request

    try:
        urllib.request.urlopen(args.url, timeout=2)  # noqa: S310 - fixed local URL
    except OSError:
        sys.exit(1)


def _demo(args: argparse.Namespace) -> None:
    from aegis import demo

    if args.demo_cmd == "inject":
        print(demo.inject(args.service, args.fault))
    else:
        services = demo.SERVICES if args.service == "all" else (args.service,)
        for svc in services:
            print(svc, demo.reset(svc))


def _worker(_: argparse.Namespace) -> None:
    from aegis.orchestration.worker import run_worker

    asyncio.run(run_worker())


def _warden(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("aegis.warden.app:app", host=args.host, port=args.port, log_config=None)


def _sentinel(_: argparse.Namespace) -> None:
    from aegis.sentinel.service import run_sentinel

    asyncio.run(run_sentinel())


def _knowledge_ingest(args: argparse.Namespace) -> None:
    import asyncio
    import json

    from aegis.knowledge.ingest import ingest

    print(json.dumps(asyncio.run(ingest(args.dir)), indent=2))


def _runbooks_compile(args: argparse.Namespace) -> None:
    import json

    from aegis.core.config import get_settings
    from aegis.knowledge.runbook_compiler import compile_corpus

    books = compile_corpus(args.dir or get_settings().knowledge_dir)
    if args.json:
        print(json.dumps([b.as_dict() for b in books], indent=2))
    else:
        for b in books:
            mark = "ok " if b.ok else "ERR"
            print(f"{mark} {b.id:<34} {len(b.steps)} step(s)  {b.path}")
            for st in b.steps:
                gate = st.required_role or "automatic"
                print(
                    f"      {st.order}. {st.id}: {st.action} {st.params or ''} [{st.tier}, {gate}] when {st.when}"
                )
            for e in b.errors:
                print(f"      error: {e}")
            for n in b.notes:
                print(f"      note: {n}")
    bad = [b.id for b in books if not b.ok]
    if bad:
        raise SystemExit(f"{len(bad)} runbook(s) failed to compile: {', '.join(bad)}")


def _prove(args: argparse.Namespace) -> None:
    from aegis.core.config import get_settings
    from aegis.core.logging import configure_logging
    from aegis.proving.runner import check_work_db, load_catalogue, run, to_markdown

    configure_logging()
    work_db = args.work_db or os.environ.get("AEGIS_PROVING_DATABASE_URL")
    if not work_db:
        raise SystemExit(
            "Set --work-db or AEGIS_PROVING_DATABASE_URL (a database whose name ends in _proving)."
        )
    main_db = os.environ.get("AEGIS_DATABASE_URL")
    work_redis = args.work_redis or os.environ.get("AEGIS_PROVING_REDIS_URL") or "redis://localhost:6379/14"
    catalogue = load_catalogue(args.catalogue)
    check_work_db(work_db, main_db)
    # Migrate the work database first (Alembic runs its own event loop), then restore the main URL.
    os.environ["AEGIS_DATABASE_URL"] = work_db
    get_settings.cache_clear()
    _migrate(args)
    if main_db:
        os.environ["AEGIS_DATABASE_URL"] = main_db
    get_settings.cache_clear()
    report = asyncio.run(
        run(
            catalogue,
            work_db=work_db,
            work_redis=work_redis,
            main_db=main_db,
            only=set(args.only) if args.only else None,
            publish=args.publish,
        )
    )
    md = to_markdown(report)
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    if args.markdown:
        Path(args.markdown).write_text(md, encoding="utf-8")
    print(md)


def _eval_retrieval(args: argparse.Namespace) -> None:
    import asyncio
    import json
    from pathlib import Path

    from aegis.core.config import get_settings
    from aegis.knowledge.evaluate import evaluate, load_queries, to_markdown
    from aegis.knowledge.retriever import KnowledgeIndex
    from aegis.knowledge.store import InMemoryStore

    async def run() -> dict[str, object]:
        root = args.dir or get_settings().knowledge_dir
        store = InMemoryStore() if args.in_memory else None
        index = await KnowledgeIndex.open(root, store=store)
        queries = load_queries(args.queries or Path(root) / "eval" / "retrieval-queries.yaml")
        return await evaluate(index, queries, k=args.k)

    r = asyncio.run(run())
    if args.json:
        Path(args.json).write_text(json.dumps(r, indent=2), encoding="utf-8")
    print(to_markdown(r))


def _eval_anomaly(args: argparse.Namespace) -> None:
    import json
    from pathlib import Path

    from aegis.core.logging import configure_logging
    from aegis.sentinel.datasets import NAB_FILES, NAB_SUBSET, nab, synthetic
    from aegis.sentinel.evaluate import evaluate, log_to_mlflow, stl_parity, to_markdown

    configure_logging()
    datasets = {"synthetic": synthetic(seed=args.seed)}
    if args.nab or args.full_nab or args.stl_parity:
        files = NAB_FILES if args.full_nab else NAB_SUBSET
        try:
            datasets["nab" if args.full_nab else "nab-subset"] = nab(files)
        except Exception as e:  # offline: report it rather than silently dropping the dataset
            print(f"NAB unavailable ({type(e).__name__}: {e}); evaluating the synthetic set only.")
    if args.stl_parity:
        series = [s for v in datasets.values() for s in v if s.period]
        print(json.dumps(stl_parity(series, args.threshold, args.persistence), indent=2))
        return
    r = evaluate(
        datasets,
        threshold=args.threshold,
        persistence=args.persistence,
        checkpoint=args.checkpoint,
        budget_s=args.budget_minutes * 60 if args.budget_minutes else None,
        progress=True,
    )
    uri = log_to_mlflow(r) if r["complete"] else None
    if args.promote:
        if not uri:
            print("--promote needs a complete evaluation and MLFLOW_TRACKING_URI.")
        else:
            from aegis.sentinel.registry import register_and_promote

            print(json.dumps(register_and_promote(r), indent=2))
    if args.json:
        Path(args.json).write_text(json.dumps(r, indent=2), encoding="utf-8")
    print(to_markdown(r))
    if not r["complete"]:
        print("Partial results are not logged to MLflow.")
    else:
        print(
            f"Logged to MLflow at {uri}."
            if uri
            else "MLflow not configured (set MLFLOW_TRACKING_URI to log runs)."
        )


def _freeze(args: argparse.Namespace) -> None:
    from aegis.core.logging import configure_logging
    from aegis.proving.regression import NotConfirmed, freeze

    configure_logging()
    try:
        path = asyncio.run(freeze(args.incident, Path(args.out)))
    except (LookupError, NotConfirmed, ValueError) as e:
        raise SystemExit(str(e)) from e
    print(f"Frozen {args.incident.upper()} into {path}. Replay: aegis prove --catalogue {path}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="aegis", description="AEGIS command line")
    sub = p.add_subparsers(dest="cmd", required=True)

    api = sub.add_parser("api", help="run the HTTP API")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8000)
    api.set_defaults(func=_run_api)

    sub.add_parser("worker", help="run the investigation orchestrator").set_defaults(func=_worker)

    w = sub.add_parser("warden", help="run the remediation executor")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--port", type=int, default=8100)
    w.set_defaults(func=_warden)

    sub.add_parser("sentinel", help="run the anomaly detector").set_defaults(func=_sentinel)
    dm = sub.add_parser("demo", help="Meridian demo faults (Compose, local simulation)").add_subparsers(
        dest="demo_cmd", required=True
    )
    di = dm.add_parser("inject", help="inject a fault into a Meridian service")
    di.add_argument("service")
    di.add_argument("fault", help="db_pool_leak | error_burst | latency | cpu | memory_leak")
    di.set_defaults(func=_demo)
    dr = dm.add_parser("reset", help="clear faults and soft-restart (default: all services)")
    dr.add_argument("service", nargs="?", default="all")
    dr.set_defaults(func=_demo)
    hc = sub.add_parser("healthcheck", help="container liveness probe")
    hc.add_argument("--heartbeat", type=float, help="healthy if the heartbeat file is younger than this (s)")
    hc.add_argument("--url", default="http://127.0.0.1:8000/healthz")
    hc.set_defaults(func=_healthcheck)
    sub.add_parser("migrate", help="apply database migrations").set_defaults(func=_migrate)
    sub.add_parser("bootstrap", help="create demo users").set_defaults(func=_bootstrap)

    cu = sub.add_parser("create-user", help="create a user")
    cu.add_argument("username")
    cu.add_argument("--role", choices=["viewer", "responder", "approver", "admin"], required=True)
    cu.add_argument("--display-name")
    cu.set_defaults(func=_create_user_cmd)

    sub.add_parser("verify-audit", help="verify the audit hash chain").set_defaults(func=_verify_audit)
    o = sub.add_parser("openapi", help="export the OpenAPI document")
    o.add_argument("--out", default="openapi.json")
    o.set_defaults(func=_openapi)

    kn = sub.add_parser("knowledge", help="knowledge corpus").add_subparsers(
        dest="knowledge_cmd", required=True
    )
    ki = kn.add_parser("ingest", help="index the knowledge corpus and register its documents")
    ki.add_argument("--dir", help="corpus directory (default: AEGIS_KNOWLEDGE_DIR)")
    ki.set_defaults(func=_knowledge_ingest)
    kc = kn.add_parser("compile", help="compile runbooks' aegis-action blocks; non-zero exit on any error")
    kc.add_argument("--dir", help="corpus directory (default: AEGIS_KNOWLEDGE_DIR)")
    kc.add_argument("--json", action="store_true", help="print the compiled plans as JSON")
    kc.set_defaults(func=_runbooks_compile)

    ev = sub.add_parser("eval", help="evaluation harnesses").add_subparsers(dest="eval_cmd", required=True)
    er = ev.add_parser("retrieval", help="Recall@k, MRR and nDCG@k per retrieval mode")
    er.add_argument("--dir", help="corpus directory (default: AEGIS_KNOWLEDGE_DIR)")
    er.add_argument("--queries", help="labelled queries YAML (default: <dir>/eval/retrieval-queries.yaml)")
    er.add_argument("-k", type=int, default=5)
    er.add_argument("--in-memory", action="store_true", help="use the in-process vector store, not Qdrant")
    er.add_argument("--json", help="also write the full result as JSON to this path")
    er.set_defaults(func=_eval_retrieval)
    ea = ev.add_parser("anomaly", help="precision, recall, F1 and delay for each Sentinel detector")
    ea.add_argument(
        "--nab", action="store_true", help="add a representative NAB subset (downloaded, AGPL-3.0 data)"
    )
    ea.add_argument(
        "--full-nab", action="store_true", help="all 24 selected NAB series (slow; use --checkpoint)"
    )
    ea.add_argument("--checkpoint", help="JSONL file of per-series results; re-running with it resumes")
    ea.add_argument("--budget-minutes", type=float, default=15.0, help="stop starting new series after this")
    ea.add_argument(
        "--stl-parity", action="store_true", help="compare robust and fast STL on seasonal series"
    )
    ea.add_argument("--threshold", type=float, default=4.0)
    ea.add_argument("--persistence", type=int, default=2)
    ea.add_argument("--seed", type=int, default=42)
    ea.add_argument(
        "--promote",
        action="store_true",
        help="register the configuration in MLflow and make it champion if it beats the current one",
    )
    ea.add_argument("--json", help="also write the full result as JSON to this path")
    ea.set_defaults(func=_eval_anomaly)

    pg = sub.add_parser("prove", help="Proving Ground: run fault scenarios and score the investigations")
    pg.add_argument("--catalogue", default="scenarios/proving-ground.yaml")
    pg.add_argument("--work-db", help="isolated database (name must end in _proving); it is truncated")
    pg.add_argument("--work-redis", help="isolated Redis URL (default redis://localhost:6379/14)")
    pg.add_argument("--only", nargs="*", help="scenario ids to run")
    pg.add_argument("--publish", action="store_true", help="store the batch in the main database for the UI")
    pg.add_argument("--json", help="write the full report as JSON")
    pg.add_argument("--markdown", help="write the report as Markdown")
    pg.set_defaults(func=_prove)

    fz = sub.add_parser(
        "freeze", help="Postmortem-to-Regression: turn a confirmed incident into a Proving Ground scenario"
    )
    fz.add_argument(
        "incident", help="incident key, e.g. INC-0028 (its root cause must be confirmed by a person)"
    )
    fz.add_argument("--out", default="scenarios/regression", help="directory for the scenario and fixtures")
    fz.set_defaults(func=_freeze)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
