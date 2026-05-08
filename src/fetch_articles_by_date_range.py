from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime
from difflib import SequenceMatcher
from html import unescape
from pathlib import Path
import random
import re
import time
from urllib.parse import urljoin

import requests

from wechat_accounts import wechat_accounts


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"


@dataclass
class Article:
    account: str
    title: str
    summary: str
    original_link: str
    published_at: str
    matched_source: str
    status: str
    note: str


@dataclass
class Cluster:
    duplicate_count: int
    title: str
    summary: str
    accounts: str
    original_links: str
    published_times: str
    duplicate_titles: str
    bold: str


def strip_tags(value: str) -> str:
    value = re.sub(r"<!--.*?-->", "", value, flags=re.S)
    value = re.sub(r"<script.*?</script>", "", value, flags=re.S)
    value = re.sub(r"<.*?>", " ", value, flags=re.S)
    return re.sub(r"\s+", " ", unescape(value)).strip()


def parse_time(block: str) -> str:
    hit = re.search(r"timeConvert\('(\d+)'\)", block)
    if not hit:
        return ""
    return datetime.fromtimestamp(int(hit.group(1))).strftime("%Y-%m-%d %H:%M:%S")


def split_result_blocks(html: str) -> list[str]:
    start = html.find('<ul class="news-list"')
    if start < 0:
        return []
    end = html.find("</ul>", start)
    area = html[start:end] if end > start else html[start:]
    return re.findall(r'<li id="sogou_vr_11002601_box_\d+".*?</li>', area, flags=re.S)


def parse_block(block: str) -> dict[str, str]:
    title_hit = re.search(r"<h3>\s*<a[^>]+href=\"([^\"]+)\"[^>]*>(.*?)</a>\s*</h3>", block, flags=re.S)
    summary_hit = re.search(r'<p class="txt-info"[^>]*>(.*?)</p>', block, flags=re.S)
    source_hit = re.search(r'<span class="all-time-y2">(.*?)</span>', block, flags=re.S)
    href = unescape(title_hit.group(1)) if title_hit else ""
    return {
        "title": strip_tags(title_hit.group(2)) if title_hit else "",
        "summary": strip_tags(summary_hit.group(1)) if summary_hit else "",
        "matched_source": strip_tags(source_hit.group(1)) if source_hit else "",
        "original_link": urljoin("https://weixin.sogou.com/weixin", href) if href else "",
        "published_at": parse_time(block),
    }


def search_account_articles(account: str, start_date: str, end_date: str, session: requests.Session) -> list[Article]:
    params = {"type": 2, "query": account, "ie": "utf8"}
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36",
        "Referer": "https://weixin.sogou.com/",
    }
    resp = session.get("https://weixin.sogou.com/weixin", params=params, headers=headers, timeout=20)
    resp.raise_for_status()
    if "antispider" in resp.url or "请输入验证码" in resp.text:
        raise RuntimeError("sogou antispider/captcha")

    articles: list[Article] = []
    for block in split_result_blocks(resp.text):
        item = parse_block(block)
        if not item["title"]:
            continue
        if item["matched_source"] != account:
            continue
        published_date = item["published_at"][:10]
        if not (start_date <= published_date <= end_date):
            continue
        articles.append(
            Article(
                account=account,
                title=item["title"],
                summary=item["summary"],
                original_link=item["original_link"],
                published_at=item["published_at"],
                matched_source=item["matched_source"],
                status="ok",
                note="",
            )
        )
    return articles


def normalize_for_similarity(text: str) -> str:
    text = strip_tags(text).lower()
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", text)


def similarity(a: Article, b: Article) -> float:
    left = normalize_for_similarity(f"{a.title} {a.summary}")
    right = normalize_for_similarity(f"{b.title} {b.summary}")
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    return SequenceMatcher(None, left, right).ratio()


def cluster_articles(articles: list[Article], threshold: float) -> list[Cluster]:
    groups: list[list[Article]] = []
    for article in articles:
        for group in groups:
            if similarity(article, group[0]) >= threshold:
                group.append(article)
                break
        else:
            groups.append([article])

    clusters: list[Cluster] = []
    for group in groups:
        group.sort(key=lambda x: (x.published_at, x.account), reverse=True)
        head = group[0]
        title = f"**{head.title}**" if len(group) > 1 else head.title
        clusters.append(
            Cluster(
                duplicate_count=len(group),
                title=title,
                summary=head.summary,
                accounts="；".join(a.account for a in group),
                original_links="；".join(a.original_link for a in group),
                published_times="；".join(a.published_at for a in group),
                duplicate_titles="；".join(a.title for a in group),
                bold="yes" if len(group) > 1 else "no",
            )
        )
    clusters.sort(key=lambda x: (-x.duplicate_count, x.title))
    return clusters


def write_csv(path: Path, rows: list[dict[str, str | int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8-sig")
        return
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def escape_md(value: str | int) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def write_markdown_table(path: Path, clusters: list[Cluster], start_date: str, end_date: str) -> None:
    lines = [
        f"# {start_date} 至 {end_date} 公众号文章聚合结果",
        "",
        "| 重复数 | 标题 | 摘要 | 公众号 | 原文链接 | 发布时间 |",
        "|---:|---|---|---|---|---|",
    ]
    for row in clusters:
        lines.append(
            "| "
            + " | ".join(
                [
                    escape_md(row.duplicate_count),
                    escape_md(row.title),
                    escape_md(row.summary),
                    escape_md(row.accounts),
                    escape_md(row.original_links),
                    escape_md(row.published_times),
                ]
            )
            + " |"
        )
    path.write_text("\n".join(lines), encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fetch WeChat account articles for a date range.")
    parser.add_argument("--start-date", default="2026-05-01")
    parser.add_argument("--end-date", default="2026-05-05")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--sleep-min", type=float, default=0.3)
    parser.add_argument("--sleep-max", type=float, default=1.0)
    parser.add_argument("--stop-on-captcha", action="store_true")
    parser.add_argument("--similarity-threshold", type=float, default=0.82)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    accounts = wechat_accounts[: args.limit] if args.limit > 0 else list(wechat_accounts)
    session = requests.Session()
    raw_rows: list[Article] = []
    status_rows: list[dict[str, str]] = []

    for idx, account in enumerate(accounts, start=1):
        print(f"[{idx}/{len(accounts)}] {account}", flush=True)
        try:
            articles = search_account_articles(account, args.start_date, args.end_date, session)
            raw_rows.extend(articles)
            status_rows.append(
                {
                    "account": account,
                    "status": "ok" if articles else "no_article_in_range",
                    "article_count": str(len(articles)),
                    "note": "",
                }
            )
        except Exception as exc:
            note = str(exc)
            status_rows.append({"account": account, "status": "error", "article_count": "0", "note": note})
            if args.stop_on_captcha and ("captcha" in note or "antispider" in note):
                print("captcha detected, stop this batch.", flush=True)
                break
        if idx < len(accounts):
            time.sleep(random.uniform(args.sleep_min, args.sleep_max))

    raw_rows.sort(key=lambda x: (x.published_at, x.account), reverse=True)
    clusters = cluster_articles(raw_rows, args.similarity_threshold)
    stem = f"wechat_articles_{args.start_date}_to_{args.end_date}"
    raw_csv = DATA_DIR / f"{stem}_raw.csv"
    status_csv = DATA_DIR / f"{stem}_status.csv"
    cluster_csv = DATA_DIR / f"{stem}_clustered.csv"
    cluster_md = DATA_DIR / f"{stem}_clustered.md"

    write_csv(raw_csv, [asdict(row) for row in raw_rows])
    write_csv(status_csv, status_rows)
    write_csv(cluster_csv, [asdict(row) for row in clusters])
    write_markdown_table(cluster_md, clusters, args.start_date, args.end_date)

    print(f"accounts processed: {len(status_rows)}")
    print(f"articles found: {len(raw_rows)}")
    print(f"clusters: {len(clusters)}")
    print(f"saved: {raw_csv}")
    print(f"saved: {status_csv}")
    print(f"saved: {cluster_csv}")
    print(f"saved: {cluster_md}")


if __name__ == "__main__":
    main()
