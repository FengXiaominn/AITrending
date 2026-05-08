from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from difflib import SequenceMatcher
from html import unescape
from pathlib import Path
import random
import re
import time
from urllib.parse import urljoin

import requests


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
CONTENT_CACHE_PATH = DATA_DIR / "wewe_article_content_cache.csv"


@dataclass
class SogouHit:
    title: str
    summary: str
    source: str
    link: str
    published_at: str
    score: float


def strip_tags(value: str) -> str:
    value = re.sub(r"<!--.*?-->", "", value or "", flags=re.S)
    value = re.sub(r"<script.*?</script>", "", value, flags=re.S)
    value = re.sub(r"<.*?>", " ", value, flags=re.S)
    value = re.sub(r"\s+", " ", unescape(value))
    return value.strip()


def normalize_text(value: str) -> str:
    value = strip_tags(value).lower().replace("\xa0", " ")
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", value)


def similarity(left: str, right: str) -> float:
    a = normalize_text(left)
    b = normalize_text(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def article_id_from_link(link: str) -> str:
    match = re.search(r"/s/([^?#]+)", link or "")
    return match.group(1) if match else ""


def parse_time(block: str) -> str:
    hit = re.search(r"timeConvert\('(\d+)'\)", block)
    if not hit:
        return ""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(hit.group(1))))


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
        "source": strip_tags(source_hit.group(1)) if source_hit else "",
        "link": urljoin("https://weixin.sogou.com/weixin", href) if href else "",
        "published_at": parse_time(block),
    }


def compact_summary(value: str) -> str:
    text = strip_tags(value)
    if not text:
        return ""
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    text = re.sub(r"\s+([，。！？；：、,.!?;:])", r"\1", text)
    text = re.sub(r"([，。！？；：、,.!?;:])\s+", r"\1", text)
    text = re.split(r"不代表|如果有任何异议|如有异议|免责声明|版权声明|文章内容系", text)[0].strip(" ，,。.")
    if not text:
        return ""
    sentences = re.split(r"(?<=[。！？!?])\s*", text)
    boilerplate = ["点击蓝字", "关注我们", "扫码", "转载", "阅读原文"]
    chosen = [
        sentence.strip()
        for sentence in sentences
        if len(sentence.strip()) >= 12 and not any(word in sentence for word in boilerplate)
    ]
    if not chosen:
        return text[:180]
    return "".join(chosen[:2])[:220]


def search_once(query: str, title: str, source: str, session: requests.Session) -> tuple[SogouHit | None, str]:
    params = {"type": 2, "query": query, "ie": "utf8"}
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36",
        "Referer": "https://weixin.sogou.com/",
    }
    resp = session.get("https://weixin.sogou.com/weixin", params=params, headers=headers, timeout=20)
    resp.raise_for_status()
    if "antispider" in resp.url or "请输入验证码" in resp.text:
        return None, "captcha"

    hits: list[SogouHit] = []
    for block in split_result_blocks(resp.text):
        item = parse_block(block)
        if not item["title"]:
            continue
        title_score = similarity(title, item["title"])
        source_bonus = 0.12 if source and source in item["source"] else 0.0
        score = min(1.0, title_score + source_bonus)
        hits.append(
            SogouHit(
                title=item["title"],
                summary=compact_summary(item["summary"]),
                source=item["source"],
                link=item["link"],
                published_at=item["published_at"],
                score=score,
            )
        )

    if not hits:
        return None, "not_found"
    hits.sort(key=lambda item: (item.score, bool(item.summary), item.published_at), reverse=True)
    best = hits[0]
    if best.score < 0.55:
        return best, "low_confidence"
    return best, "ok" if best.summary else "no_summary"


def search_sogou(title: str, source: str, session: requests.Session) -> tuple[SogouHit | None, str]:
    queries = [f"{title} {source}".strip(), title]
    best_hit: SogouHit | None = None
    best_status = "not_found"
    for query in dict.fromkeys(q for q in queries if q):
        hit, status = search_once(query, title, source, session)
        if status == "captcha":
            return hit, status
        if hit and (not best_hit or hit.score > best_hit.score or (hit.summary and not best_hit.summary)):
            best_hit = hit
            best_status = status
        if hit and hit.summary and status in {"ok", "low_confidence"}:
            return hit, status
    return best_hit, best_status


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_existing_cache(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def merge_cache(existing: list[dict[str, str]], updates: list[dict[str, str]]) -> list[dict[str, str]]:
    merged: dict[str, dict[str, str]] = {}
    for row in existing:
        key = row.get("original_link", "") or row.get("id", "")
        if key:
            merged[key] = row
    for row in updates:
        key = row.get("original_link", "") or row.get("id", "")
        if key:
            merged[key] = row
    return list(merged.values())


def write_cache(path: Path, rows: list[dict[str, str]]) -> None:
    fieldnames = [
        "id",
        "original_link",
        "title",
        "source",
        "content_summary",
        "summary_source",
        "content_status",
        "sogou_title",
        "sogou_source",
        "sogou_link",
        "sogou_published_at",
        "match_score",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Use Sogou Weixin snippets to fill article content_summary cache.")
    parser.add_argument("--input", type=Path, required=True, help="Top brief CSV generated by generate_hot_top_brief.py.")
    parser.add_argument("--output", type=Path, default=CONTENT_CACHE_PATH)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--sleep-min", type=float, default=1.0)
    parser.add_argument("--sleep-max", type=float, default=2.5)
    parser.add_argument("--stop-on-captcha", action="store_true")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    rows = read_rows(args.input)
    if args.limit:
        rows = rows[: args.limit]

    updates: list[dict[str, str]] = []
    session = requests.Session()
    for index, row in enumerate(rows, start=1):
        title = row.get("title", "")
        source = (row.get("sources", "") or row.get("source", "")).split("；")[0]
        link = row.get("original_link", "")
        print(f"[{index}/{len(rows)}] {title}", flush=True)
        try:
            hit, status = search_sogou(title, source, session)
        except requests.RequestException as exc:
            hit, status = None, f"error:{exc.__class__.__name__}"

        if status == "captcha" and args.stop_on_captcha:
            print("captcha detected, stopping", flush=True)
            break

        updates.append(
            {
                "id": article_id_from_link(link),
                "original_link": link,
                "title": title,
                "source": source,
                "content_summary": hit.summary if hit and status in {"ok", "low_confidence", "no_summary"} else "",
                "summary_source": "sogou_weixin_snippet" if hit and hit.summary else "",
                "content_status": status if hit and hit.summary else status,
                "sogou_title": hit.title if hit else "",
                "sogou_source": hit.source if hit else "",
                "sogou_link": hit.link if hit else "",
                "sogou_published_at": hit.published_at if hit else "",
                "match_score": f"{hit.score:.3f}" if hit else "",
            }
        )
        time.sleep(random.uniform(args.sleep_min, args.sleep_max))

    merged = merge_cache(read_existing_cache(args.output), updates)
    write_cache(args.output, merged)
    ok_count = sum(1 for row in updates if row.get("content_summary"))
    print(f"updated={len(updates)}")
    print(f"summaries={ok_count}")
    print(f"cache={args.output}")


if __name__ == "__main__":
    main()
