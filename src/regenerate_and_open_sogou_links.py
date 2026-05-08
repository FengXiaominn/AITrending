from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
import random
import subprocess
import time
from urllib.parse import quote

import requests

from fetch_and_classify_accounts import search_latest_article
from wechat_accounts import wechat_accounts


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
OUTPUT_CSV = DATA_DIR / "fresh_sogou_links_latest.csv"
OUTPUT_TXT = DATA_DIR / "fresh_sogou_links_latest.txt"
OUTPUT_SEARCH_TXT = DATA_DIR / "fresh_sogou_search_pages_latest.txt"


@dataclass
class FreshLink:
    index: int
    account: str
    status: str
    title: str
    published_at: str
    matched_source: str
    sogou_link: str
    search_url: str
    generated_at: str
    note: str


def build_search_url(account: str) -> str:
    return f"https://weixin.sogou.com/weixin?type=2&ie=utf8&query={quote(account)}"


def open_url(url: str) -> None:
    subprocess.run(["open", url], check=False)


def write_outputs(rows: list[FreshLink]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    with OUTPUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(asdict(rows[0]).keys()) if rows else FreshLink.__dataclass_fields__.keys())
        writer.writeheader()
        writer.writerows(asdict(row) for row in rows)

    fresh_links = [row.sogou_link for row in rows if row.sogou_link]
    OUTPUT_TXT.write_text("\n".join(fresh_links) + ("\n" if fresh_links else ""), encoding="utf-8")

    search_urls = [row.search_url for row in rows]
    OUTPUT_SEARCH_TXT.write_text("\n".join(search_urls) + ("\n" if search_urls else ""), encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="重新生成搜狗微信文章临时链接，并可立刻打开。")
    parser.add_argument("--offset", type=int, default=0, help="从公众号列表第几个开始，0 表示第一个。")
    parser.add_argument("--limit", type=int, default=10, help="本次处理多少个公众号。")
    parser.add_argument("--sleep-min", type=float, default=1.0, help="每个公众号请求之间最短等待秒数。")
    parser.add_argument("--sleep-max", type=float, default=2.5, help="每个公众号请求之间最长等待秒数。")
    parser.add_argument("--open-articles", action="store_true", help="生成后立刻打开文章跳转链接。")
    parser.add_argument("--open-search-pages", action="store_true", help="同时打开公众号搜狗搜索页，便于用浏览器 Cookie 直接点击。")
    parser.add_argument("--stop-on-captcha", action="store_true", help="遇到验证码/反爬时停止。")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    accounts = wechat_accounts[args.offset : args.offset + args.limit]
    session = requests.Session()
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    rows: list[FreshLink] = []
    for index, account in enumerate(accounts, start=args.offset + 1):
        search_url = build_search_url(account)
        print(f"[{index}] searching {account} ...", flush=True)
        try:
            item = search_latest_article(account, session)
            if item:
                status = "ok"
                note = "" if item.get("source") == account else f"未找到完全同名来源，采用搜索最匹配来源：{item.get('source', '')}"
                row = FreshLink(
                    index=index,
                    account=account,
                    status=status,
                    title=item.get("title", ""),
                    published_at=item.get("published_at", ""),
                    matched_source=item.get("source", ""),
                    sogou_link=item.get("link", ""),
                    search_url=search_url,
                    generated_at=generated_at,
                    note=note,
                )
            else:
                row = FreshLink(
                    index=index,
                    account=account,
                    status="not_found",
                    title="",
                    published_at="",
                    matched_source="",
                    sogou_link="",
                    search_url=search_url,
                    generated_at=generated_at,
                    note="搜狗搜索结果为空",
                )
        except Exception as exc:
            message = str(exc)
            row = FreshLink(
                index=index,
                account=account,
                status="error",
                title="",
                published_at="",
                matched_source="",
                sogou_link="",
                search_url=search_url,
                generated_at=generated_at,
                note=message,
            )
            rows.append(row)
            print(f"  error: {message}", flush=True)
            if args.stop_on_captcha and ("captcha" in message.lower() or "antispider" in message.lower() or "验证码" in message):
                break
            time.sleep(random.uniform(args.sleep_min, args.sleep_max))
            continue

        rows.append(row)
        print(f"  {row.status}: {row.title[:60]} {row.sogou_link}", flush=True)

        if args.open_search_pages:
            open_url(row.search_url)
            time.sleep(0.2)
        if args.open_articles and row.sogou_link:
            open_url(row.sogou_link)

        time.sleep(random.uniform(args.sleep_min, args.sleep_max))

    write_outputs(rows)
    ok_count = sum(1 for row in rows if row.status == "ok")
    print(f"done rows={len(rows)} ok={ok_count}")
    print(f"csv={OUTPUT_CSV}")
    print(f"links={OUTPUT_TXT}")
    print(f"search_pages={OUTPUT_SEARCH_TXT}")


if __name__ == "__main__":
    main()
