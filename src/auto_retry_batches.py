from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path
import random
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
RESULT_CSV = ROOT / "data" / "wechat_accounts_latest_articles_classified.csv"
FETCH_SCRIPT = ROOT / "src" / "fetch_and_classify_accounts.py"


def read_status() -> Counter[str]:
    if not RESULT_CSV.exists():
        return Counter()
    with RESULT_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        return Counter(row.get("status", "") for row in csv.DictReader(f))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Auto retry WeChat account fetch batches.")
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--sleep-min", type=float, default=45)
    parser.add_argument("--sleep-max", type=float, default=75)
    parser.add_argument("--cooldown-min", type=float, default=45)
    parser.add_argument("--cooldown-max", type=float, default=75)
    parser.add_argument("--max-rounds", type=int, default=20)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    for round_idx in range(1, args.max_rounds + 1):
        before = read_status()
        remaining = before.get("error", 0)
        print(f"\n=== round {round_idx}/{args.max_rounds} ===", flush=True)
        print(f"before: ok={before.get('ok', 0)} not_found={before.get('not_found', 0)} error={remaining}", flush=True)
        if remaining <= 0:
            print("all error accounts have been retried.", flush=True)
            return

        cmd = [
            sys.executable,
            str(FETCH_SCRIPT),
            "--only-error",
            "--limit",
            str(args.batch_size),
            "--sleep-min",
            str(args.sleep_min),
            "--sleep-max",
            str(args.sleep_max),
            "--stop-on-captcha",
        ]
        proc = subprocess.run(cmd, cwd=str(ROOT), check=False)
        after = read_status()
        print(
            f"after: ok={after.get('ok', 0)} not_found={after.get('not_found', 0)} error={after.get('error', 0)}",
            flush=True,
        )

        if after.get("error", 0) <= 0:
            print("done.", flush=True)
            return

        cooldown = random.uniform(args.cooldown_min * 60, args.cooldown_max * 60)
        print(f"cooldown: {cooldown / 60:.1f} minutes before next round", flush=True)
        time.sleep(cooldown)


if __name__ == "__main__":
    main()
