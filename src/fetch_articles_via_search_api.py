from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
import os
from pathlib import Path
import random
import re
import time
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import requests

from fetch_articles_by_date_range import Article, cluster_articles, strip_tags, write_csv, write_markdown_table
from wechat_accounts import wechat_accounts


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"

BRAVE_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
SERPAPI_ENDPOINT = "https://serpapi.com/search.json"
GOOGLE_CSE_ENDPOINT = "https://customsearch.googleapis.com/customsearch/v1"


@dataclass
class SearchHit:
    account: str
    query: str
    provider: str
    title: str
    snippet: str
    url: str
    published_at: str
    score_note: str


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", strip_tags(value or "")).strip()


def next_day(date_text: str) -> str:
    return (datetime.strptime(date_text, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")


def build_queries(account: str, start_date: str, end_date: str, provider: str, link_scope: str) -> list[str]:
    if link_scope == "any":
        base = f'"{account}" 微信公众号'
    else:
        base = f'site:mp.weixin.qq.com/s "{account}"'
    if provider in {"google", "serpapi"}:
        return [
            f"{base} after:{start_date} before:{next_day(end_date)}",
            f'{base} "{start_date[:7]}"',
        ]
    return [
        f"{base} {start_date} {end_date}",
        f'{base} "{start_date[:7]}"',
    ]


def canonical_mp_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""

    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    for key in ("url", "u", "q"):
        if key in query and query[key]:
            nested = unquote(query[key][0])
            if "mp.weixin.qq.com" in nested:
                return canonical_mp_url(nested)

    host = parsed.netloc.lower()
    if host != "mp.weixin.qq.com":
        return ""
    if not (parsed.path.startswith("/s/") or parsed.path == "/s" or parsed.path.startswith("/mp/")):
        return ""

    # Drop volatile tracking fragments, but keep query params because some /s links need __biz/mid/idx/sn.
    return parsed._replace(fragment="").geturl()


def canonical_any_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""

    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    for key in ("url", "u", "q"):
        if key in query and query[key]:
            nested = unquote(query[key][0])
            if nested.startswith(("http://", "https://")):
                return canonical_any_url(nested)

    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return parsed._replace(fragment="").geturl()


def parse_possible_date(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(value, pattern).strftime("%Y-%m-%d")
        except ValueError:
            pass
    try:
        return parsedate_to_datetime(value).strftime("%Y-%m-%d")
    except Exception:
        return value


def brave_search(query: str, count: int) -> list[dict[str, Any]]:
    api_key = os.environ.get("BRAVE_SEARCH_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("缺少 BRAVE_SEARCH_API_KEY 环境变量")

    resp = requests.get(
        BRAVE_ENDPOINT,
        headers={
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": api_key,
        },
        params={
            "q": query,
            "count": min(count, 20),
            "country": "cn",
            "search_lang": "zh-hans",
            "safesearch": "off",
        },
        timeout=30,
    )
    resp.raise_for_status()
    payload = resp.json()
    return payload.get("web", {}).get("results", []) or []


def serpapi_search(query: str, count: int) -> list[dict[str, Any]]:
    api_key = os.environ.get("SERPAPI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("缺少 SERPAPI_API_KEY 环境变量")

    resp = requests.get(
        SERPAPI_ENDPOINT,
        params={
            "engine": "google",
            "q": query,
            "api_key": api_key,
            "num": min(count, 20),
            "hl": "zh-cn",
            "gl": "cn",
            "output": "json",
        },
        timeout=45,
    )
    try:
        payload = resp.json()
    except ValueError:
        payload = {}
    if not resp.ok:
        message = payload.get("error") if isinstance(payload, dict) else resp.text[:300]
        raise RuntimeError(f"SerpApi 请求失败 {resp.status_code}: {message}")
    if payload.get("error"):
        if "hasn't returned any results" in str(payload["error"]):
            return []
        raise RuntimeError(payload["error"])
    return payload.get("organic_results", []) or []


def google_search(query: str, count: int) -> list[dict[str, Any]]:
    api_key = os.environ.get("GOOGLE_API_KEY", "").strip()
    cse_id = os.environ.get("GOOGLE_CSE_ID", "").strip()
    if not api_key:
        raise RuntimeError("缺少 GOOGLE_API_KEY 环境变量")
    if not cse_id:
        raise RuntimeError("缺少 GOOGLE_CSE_ID 环境变量")

    resp = requests.get(
        GOOGLE_CSE_ENDPOINT,
        params={
            "key": api_key,
            "cx": cse_id,
            "q": query,
            "num": min(count, 10),
            "hl": "zh-CN",
            "safe": "off",
            "filter": "0",
        },
        timeout=45,
    )
    try:
        payload = resp.json()
    except ValueError:
        payload = {}
    if not resp.ok:
        error = payload.get("error") if isinstance(payload, dict) else {}
        message = error.get("message") if isinstance(error, dict) else resp.text[:300]
        raise RuntimeError(f"Google CSE API 请求失败 {resp.status_code}: {message}")
    if payload.get("error"):
        message = payload["error"].get("message") if isinstance(payload["error"], dict) else str(payload["error"])
        raise RuntimeError(message)
    return payload.get("items", []) or []


def google_item_date(item: dict[str, Any]) -> str:
    metatags = item.get("pagemap", {}).get("metatags", [])
    if not metatags:
        return ""

    date_keys = [
        "article:published_time",
        "og:article:published_time",
        "publishdate",
        "pubdate",
        "date",
        "dc.date",
        "dc.date.issued",
    ]
    for tags in metatags:
        for key in date_keys:
            if tags.get(key):
                return parse_possible_date(str(tags[key]))
    return ""


def normalize_provider_hit(account: str, query: str, provider: str, item: dict[str, Any], link_scope: str) -> SearchHit | None:
    if provider == "brave":
        raw_url = item.get("url") or ""
        title = item.get("title") or ""
        snippet = item.get("description") or item.get("extra_snippets", [""])[0] if item.get("extra_snippets") else item.get("description") or ""
        date = parse_possible_date(item.get("page_age") or item.get("age") or "")
    elif provider == "serpapi":
        raw_url = item.get("link") or item.get("redirect_link") or ""
        title = item.get("title") or ""
        snippet = item.get("snippet") or ""
        date = parse_possible_date(item.get("date") or "")
    else:
        raw_url = item.get("link") or ""
        title = item.get("title") or ""
        snippet = item.get("snippet") or ""
        date = google_item_date(item)

    url = canonical_any_url(raw_url) if link_scope == "any" else canonical_mp_url(raw_url)
    if not url:
        return None

    return SearchHit(
        account=account,
        query=query,
        provider=provider,
        title=normalize_space(title),
        snippet=normalize_space(snippet),
        url=url,
        published_at=date,
        score_note="search_result",
    )


def fetch_article_meta(url: str, session: requests.Session) -> dict[str, str]:
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36",
        "Referer": "https://mp.weixin.qq.com/",
    }
    resp = session.get(url, headers=headers, timeout=30)
    resp.raise_for_status()
    html = resp.text

    def first(patterns: list[str]) -> str:
        for pattern in patterns:
            hit = re.search(pattern, html, flags=re.S)
            if hit:
                return normalize_space(hit.group(1).replace("\\x26", "&"))
        return ""

    title = first(
        [
            r'var\s+msg_title\s*=\s*"([^"]+)"',
            r'<meta\s+property="og:title"\s+content="([^"]+)"',
            r"<title>(.*?)</title>",
        ]
    )
    summary = first(
        [
            r'var\s+msg_desc\s*=\s*"([^"]*)"',
            r'<meta\s+property="og:description"\s+content="([^"]*)"',
            r'<meta\s+name="description"\s+content="([^"]*)"',
        ]
    )
    account = first(
        [
            r'var\s+nickname\s*=\s*"([^"]+)"',
            r'<strong\s+class="profile_nickname"[^>]*>(.*?)</strong>',
        ]
    )
    publish_time = first(
        [
            r'var\s+publish_time\s*=\s*"([^"]+)"',
            r'id="publish_time"[^>]*>(.*?)</',
        ]
    )

    if not publish_time:
        ct = first([r'var\s+ct\s*=\s*"(\d+)"'])
        if ct:
            publish_time = datetime.fromtimestamp(int(ct)).strftime("%Y-%m-%d %H:%M:%S")

    return {
        "title": title,
        "summary": summary,
        "matched_source": account,
        "published_at": publish_time,
    }


def in_date_range(date_text: str, start_date: str, end_date: str) -> bool:
    if not date_text:
        return True
    hit = re.search(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", date_text)
    if not hit:
        return True
    date = hit.group(0).replace("/", "-")
    try:
        date = datetime.strptime(date, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return True
    return start_date <= date <= end_date


def search_account(
    account: str,
    provider: str,
    start_date: str,
    end_date: str,
    results_per_query: int,
    enrich: bool,
    link_scope: str,
    session: requests.Session,
) -> tuple[list[Article], list[dict[str, str]]]:
    articles: list[Article] = []
    debug_rows: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for query in build_queries(account, start_date, end_date, provider, link_scope):
        if provider == "brave":
            raw_results = brave_search(query, results_per_query)
        elif provider == "serpapi":
            raw_results = serpapi_search(query, results_per_query)
        else:
            raw_results = google_search(query, results_per_query)
        for item in raw_results:
            hit = normalize_provider_hit(account, query, provider, item, link_scope)
            if not hit or hit.url in seen_urls:
                continue
            seen_urls.add(hit.url)

            title = hit.title
            summary = hit.snippet
            matched_source = ""
            published_at = hit.published_at
            note = "来自搜索结果"

            if enrich:
                try:
                    meta = fetch_article_meta(hit.url, session)
                    title = meta["title"] or title
                    summary = meta["summary"] or summary
                    matched_source = meta["matched_source"] or matched_source
                    published_at = meta["published_at"] or published_at
                    note = "来自搜索结果，已读取微信文章元信息"
                except Exception as exc:
                    note = f"来自搜索结果；读取微信文章元信息失败：{exc}"

            if not in_date_range(published_at, start_date, end_date):
                debug_rows.append(
                    {
                        "account": account,
                        "query": query,
                        "status": "skip_out_of_range",
                        "title": title,
                        "url": hit.url,
                        "published_at": published_at,
                        "note": note,
                    }
                )
                continue

            articles.append(
                Article(
                    account=account,
                    title=title,
                    summary=summary,
                    original_link=hit.url,
                    published_at=published_at,
                    matched_source=matched_source,
                    status="ok",
                    note=note,
                )
            )
            debug_rows.append(
                {
                    "account": account,
                    "query": query,
                    "status": "ok",
                    "title": title,
                    "url": hit.url,
                    "published_at": published_at,
                    "note": note,
                }
            )

    return articles, debug_rows


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="通过搜索 API 查找公众号文章真实 mp.weixin.qq.com 链接。")
    parser.add_argument("--provider", choices=["google", "brave", "serpapi"], default="google")
    parser.add_argument("--start-date", default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--end-date", default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--results-per-query", type=int, default=10)
    parser.add_argument("--link-scope", choices=["mp", "any"], default="mp", help="mp 只保留微信原文；any 允许外部转载/镜像网页。")
    parser.add_argument("--sleep-min", type=float, default=0.5)
    parser.add_argument("--sleep-max", type=float, default=1.5)
    parser.add_argument("--similarity-threshold", type=float, default=0.82)
    parser.add_argument("--enrich", action="store_true", help="尝试打开微信文章页读取标题、摘要、公众号名和发布时间。")
    parser.add_argument("--stop-on-error", action="store_true")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    accounts = wechat_accounts[args.offset : args.offset + args.limit] if args.limit else wechat_accounts[args.offset :]
    session = requests.Session()

    raw_rows: list[Article] = []
    status_rows: list[dict[str, str]] = []
    debug_rows: list[dict[str, str]] = []

    for index, account in enumerate(accounts, start=args.offset + 1):
        print(f"[{index}] {account}", flush=True)
        try:
            articles, debug = search_account(
                account=account,
                provider=args.provider,
                start_date=args.start_date,
                end_date=args.end_date,
                results_per_query=args.results_per_query,
                enrich=args.enrich,
                link_scope=args.link_scope,
                session=session,
            )
            raw_rows.extend(articles)
            debug_rows.extend(debug)
            status_rows.append(
                {
                    "account": account,
                    "status": "ok" if articles else "no_mp_article_found",
                    "article_count": str(len(articles)),
                    "note": "",
                }
            )
            print(f"  found={len(articles)}", flush=True)
        except Exception as exc:
            note = str(exc)
            status_rows.append({"account": account, "status": "error", "article_count": "0", "note": note})
            print(f"  error={note}", flush=True)
            if args.stop_on_error:
                break

        time.sleep(random.uniform(args.sleep_min, args.sleep_max))

    raw_rows.sort(key=lambda x: (x.published_at, x.account, x.title), reverse=True)
    clusters = cluster_articles(raw_rows, args.similarity_threshold)

    stem = f"search_api_{args.provider}_{args.link_scope}_{args.start_date}_to_{args.end_date}"
    raw_csv = DATA_DIR / f"{stem}_raw.csv"
    status_csv = DATA_DIR / f"{stem}_status.csv"
    debug_csv = DATA_DIR / f"{stem}_debug.csv"
    cluster_csv = DATA_DIR / f"{stem}_clustered.csv"
    cluster_md = DATA_DIR / f"{stem}_clustered.md"

    write_csv(raw_csv, [asdict(row) for row in raw_rows])
    write_csv(status_csv, status_rows)
    write_csv(debug_csv, debug_rows)
    write_csv(cluster_csv, [asdict(row) for row in clusters])
    write_markdown_table(cluster_md, clusters, args.start_date, args.end_date)

    print(f"done accounts={len(accounts)} articles={len(raw_rows)} clusters={len(clusters)}")
    print(f"raw_csv={raw_csv}")
    print(f"cluster_md={cluster_md}")


if __name__ == "__main__":
    main()
