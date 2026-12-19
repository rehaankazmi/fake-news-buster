"""Command line: python -m buster {scan,check-url,check-claim}"""
from __future__ import annotations

import argparse
import json
import logging

from . import pipeline


def main() -> None:
    p = argparse.ArgumentParser(prog="buster", description="Fake News Buster")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="Daily scan of all configured sources")
    s.add_argument("--dry-run", action="store_true", help="List new items without calling Claude")
    u = sub.add_parser("check-url", help="Check one YouTube video or article")
    u.add_argument("url")
    c = sub.add_parser("check-claim", help="Fact-check one claim you type in")
    c.add_argument("text")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if a.cmd == "scan":
        out = pipeline.run_daily(dry_run=a.dry_run)
    elif a.cmd == "check-url":
        out = pipeline.check_url(a.url)
    else:
        out = pipeline.check_claim(a.text)
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
