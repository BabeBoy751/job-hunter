"""CLI: python -m jobhunter.main run [--force] [--limit N] | weekly | check-sources | validate-companies"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
from pathlib import Path

from jobhunter import config
from jobhunter.mail import sender
from jobhunter.mail.composer import compose_report
from jobhunter.pipeline import build_sources, fetch_all, format_summary, run_hunt
from jobhunter.report.health import build_health
from jobhunter.report.weekly import build_weekly

log = logging.getLogger("jobhunter")


def cmd_run(args, settings: dict, root: Path) -> int:
    from jobhunter.tailoring.llm import default_llm
    from jobhunter.tailoring.tailor import tailor_cv

    summary = run_hunt(settings, root=root, llm=default_llm(), tailor=tailor_cv,
                       force=args.force, limit=args.limit)
    if summary is None:
        print("outside active hours")
        return 0
    print(format_summary(summary))
    return 1 if summary["errors"] else 0


def _with_health(html: str, text: str, root: Path) -> tuple[str, str]:
    """Append the health section; a broken runs.json must not block the weekly report."""
    try:
        runs = json.loads((root / "state" / "runs.json").read_text(encoding="utf-8"))
        h_html, h_text = build_health(runs if isinstance(runs, list) else [], config.cairo_now())
    except Exception:  # noqa: BLE001
        log.exception("health section failed")
        return html, text
    return html + h_html, text + "\n\n" + h_text


def cmd_weekly(args, settings: dict, root: Path) -> int:
    subject, html, text = build_weekly(root / "state" / "weekly_stats.json")
    html, text = _with_health(html, text, root)
    from_addr, to_addr = sender.addresses()
    mid = sender.send(compose_report(subject, html, text, from_addr=from_addr, to_addr=to_addr))
    print(f"weekly report sent: {subject} {mid}")
    return 0


def cmd_check_sources(args, settings: dict, root: Path) -> int:
    """Fetch every source once and print counts. Sends nothing, writes no state."""
    from jobhunter.sources.base import make_client
    from jobhunter.tailoring.llm import default_llm

    with tempfile.TemporaryDirectory() as tmp:  # careers snapshots go to a throwaway dir
        sources = build_sources(settings, default_llm(), Path(tmp), include_careers_html=False)
        with make_client() as client:
            for src in sources:
                jobs, rep = fetch_all([src], client)
                r = rep[src.name]
                status = "BLOCKED" if r["blocked"] else "ERROR" if r["errors"] else "ok"
                print(f"{src.name}: {r['fetched']} jobs ({status})")
                for j in jobs[:3]:
                    print(f"   - {j.title} | {j.company} | {j.location}")
    html = [c for c in config.load_companies(settings) if c.get("ats") == "html" and c.get("careers_url")]
    print(f"careers (html+LLM): {len(html)} pages, not fetched here (first visit only stores a snapshot)")
    return 0


def cmd_validate_companies(args, settings: dict, root: Path) -> int:
    """One request per company (0.5 s apart, stop an ATS on 429). Writes nothing."""
    from jobhunter.sources.base import make_client
    from jobhunter.validate import validate_companies

    with make_client() as client:
        rows = validate_companies(config.load_companies(settings), client)
    bad = [r for r in rows if r.get("status") != 200]
    print(f"{len(rows)} checked, {len(bad)} not 200")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="jobhunter")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="one hunt run")
    r.add_argument("--force", action="store_true", help="ignore active hours")
    r.add_argument("--limit", type=int, default=None, help="process at most N new jobs")
    sub.add_parser("weekly", help="send the weekly market report")
    sub.add_parser("check-sources", help="fetch each source and print counts")
    sub.add_parser("validate-companies", help="check every ATS slug / careers URL once")
    args = p.parse_args(argv)
    settings = config.load_settings()
    root = config.repo_root()
    handler = {"run": cmd_run, "weekly": cmd_weekly, "check-sources": cmd_check_sources,
               "validate-companies": cmd_validate_companies}[args.cmd]
    return handler(args, settings, root)


def cli() -> None:
    sys.exit(main())


if __name__ == "__main__":
    cli()
