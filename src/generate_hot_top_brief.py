from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime
from difflib import SequenceMatcher
import math
from pathlib import Path
import re

from generate_refined_market_brief import classify_refined
from generate_wewe_daily_brief import Article, DB_PATH, fetch_articles, write_csv


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
CONTENT_CACHE_PATH = DATA_DIR / "wewe_article_content_cache.csv"


SOURCE_WEIGHT_OVERRIDES = {
    "半导体行业观察": 100,
    "半导体产业纵横": 98,
    "半导体行业联盟": 96,
    "半导体封测": 94,
    "芯片说 IC TIME": 92,
    "芯视点": 90,
    "白话IC": 88,
    "感存算一体": 88,
    "算力观察": 88,
    "讯石光通讯": 90,
    "光子盒": 88,
    "爱光学": 82,
    "调研纪要": 88,
    "调研纪要精选": 88,
    "DeepTech深科技": 82,
    "腾讯科技": 78,
    "AI科技评论": 78,
    "AI前线": 76,
    "DataFunTalk": 76,
    "机器之心": 76,
    "智源社区": 74,
    "深度学习与NLP": 72,
    "深度学习自然语言处理": 72,
}

BUSINESS_KEYWORDS = [
    "ai芯片",
    "gpu",
    "hbm",
    "xpu",
    "npu",
    "asic",
    "fpga",
    "cpu",
    "英伟达",
    "nvidia",
    "amd",
    "arm",
    "台积电",
    "三星",
    "sk海力士",
    "半导体",
    "芯片",
    "晶圆",
    "晶圆厂",
    "先进封装",
    "封装",
    "存储",
    "光刻",
    "覆铜板",
    "材料",
    "服务器",
    "数据中心",
    "算力",
    "算力租赁",
    "光模块",
    "光互连",
    "光连接",
    "硅光",
    "光通信",
    "光计算",
    "光子",
    "ai photonics",
    "大模型",
    "多模态",
    "agent",
    "机器人",
    "自动驾驶",
]

STRONG_ENTITIES = [
    "nvidia",
    "英伟达",
    "amd",
    "arm",
    "台积电",
    "三星",
    "sk海力士",
    "hbm",
    "xpu",
    "claude",
    "xai",
    "lumentum",
    "康宁",
    "光谷",
    "新思科技",
    "浪潮",
    "sam",
    "falcon",
    "llada",
    "dac",
    "dacon",
    "iso 26262",
]

EVENT_KEYWORDS = {
    "突发": 95,
    "曝光": 85,
    "发布": 80,
    "首发": 80,
    "量产": 85,
    "订单": 85,
    "融资": 80,
    "并购": 85,
    "收购": 85,
    "投资": 78,
    "扩产": 82,
    "新增": 76,
    "涨价": 85,
    "缺货": 88,
    "交期": 78,
    "制裁": 90,
    "禁令": 90,
    "财报": 75,
    "超预期": 85,
    "大增": 76,
    "暴跌": 82,
    "暴涨": 82,
    "突破": 80,
    "合作": 70,
    "联手": 74,
    "解散": 86,
    "失败": 75,
    "瓶颈": 72,
    "杀手": 72,
    "需求": 65,
    "销量": 65,
    "白皮书": 60,
    "报告": 56,
    "论坛": 52,
    "大会": 52,
    "会议": 48,
    "研讨会": 48,
    "活动": 42,
}

DEFAULT_BUCKET_QUOTAS = {
    "AI芯片/半导体核心": 10,
    "AI Infra/算力基础设施": 5,
    "AI算法/大模型": 4,
    "AI应用/Agent/下游": 4,
    "光互连/光计算/光模块": 3,
    "会议/报告/活动资讯": 3,
    "其他": 1,
}

COMPACT_BUCKET_QUOTAS = {
    "AI芯片/半导体核心": 7,
    "AI Infra/算力基础设施": 3,
    "AI算法/大模型": 3,
    "AI应用/Agent/下游": 2,
    "光互连/光计算/光模块": 2,
    "会议/报告/活动资讯": 2,
    "其他": 1,
}

BUCKET_ORDER = list(DEFAULT_BUCKET_QUOTAS)

ENGAGEMENT_FIELDS = ["read_count", "like_count", "wow_count", "comment_count", "share_count"]
CONTENT_FIELDS = ["content_summary", "content_text", "content_html", "summary_source", "content_status"]

GENERIC_CLUSTER_TOKENS = {
    "ai",
    "aigc",
    "agent",
    "llm",
    "ml",
    "cs",
    "3d",
    "2d",
    "模型",
    "大模型",
    "算法",
    "人工智能",
    "芯片",
    "半导体",
    "gpu",
    "cpu",
    "hbm",
    "xpu",
    "npu",
}


@dataclass
class Candidate:
    source: str
    title: str
    summary: str
    keywords: str
    category: str
    original_link: str
    published_at: str
    section: str
    stage: str
    topic: str
    read_count: int = 0
    like_count: int = 0
    wow_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    content_summary: str = ""
    content_text: str = ""
    summary_source: str = ""
    content_status: str = ""


@dataclass
class HotCluster:
    heat_rank: int
    selected_rank: int
    selected: str
    heat_score: float
    duplicate_count: int
    unique_source_count: int
    bucket: str
    section: str
    stage: str
    topic: str
    title: str
    summary: str
    heat_reason: str
    sources: str
    source_weight_score: float
    relevance_score: float
    event_strength_score: float
    timeliness_score: float
    duplicate_score: float
    engagement_score: float
    read_count: int
    like_count: int
    wow_count: int
    comment_count: int
    share_count: int
    scoring_mode: str
    content_summary: str
    summary_source: str
    content_status: str
    original_link: str
    original_links: str
    published_times: str
    duplicate_titles: str
    keywords: str


def parse_dt(value: str) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def parse_count(value: object) -> int:
    text = str(value or "").strip().replace(",", "")
    if not text or text.lower() in {"nan", "none", "null", "-"}:
        return 0
    multiplier = 1
    if text.endswith("万"):
        multiplier = 10000
        text = text[:-1]
    elif text.endswith("k") or text.endswith("K"):
        multiplier = 1000
        text = text[:-1]
    try:
        return int(float(text) * multiplier)
    except ValueError:
        match = re.search(r"\d+(?:\.\d+)?", text)
        if not match:
            return 0
        return int(float(match.group()) * multiplier)


def article_id_from_link(link: str) -> str:
    match = re.search(r"/s/([^?#]+)", link or "")
    return match.group(1) if match else ""


def clean_content(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value or "")
    value = value.replace("\xa0", " ")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def extract_content_summary(content: str) -> str:
    text = clean_content(content)
    if not text:
        return ""

    sentences = re.split(r"(?<=[。！？!?])\s*", text)
    boilerplate_words = [
        "点击蓝字",
        "关注我们",
        "欢迎关注",
        "免责声明",
        "转载",
        "扫码",
        "阅读原文",
        "广告",
        "本文来源",
    ]
    useful = []
    for sentence in sentences:
        sentence = sentence.strip()
        if len(sentence) < 16:
            continue
        if any(word in sentence for word in boilerplate_words):
            continue
        useful.append(sentence)
        if len(useful) >= 2:
            break
    if not useful and text:
        useful = [text[:120]]
    return "".join(useful[:2])[:260]


def read_content_cache(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    cache: dict[str, dict[str, str]] = {}
    for row in rows:
        keys = [
            row.get("original_link", ""),
            row.get("url", ""),
            row.get("link", ""),
            row.get("id", ""),
            article_id_from_link(row.get("original_link", "") or row.get("url", "") or row.get("link", "")),
        ]
        normalized = {
            "content_summary": row.get("content_summary", "") or row.get("article_summary", "") or row.get("summary", ""),
            "content_text": row.get("content_text", "") or row.get("content", "") or row.get("text", ""),
            "content_html": row.get("content_html", ""),
            "summary_source": row.get("summary_source", "") or row.get("source", ""),
            "content_status": row.get("content_status", "") or row.get("status", ""),
        }
        for key in keys:
            if key:
                cache[key] = normalized
    return cache


def attach_content_cache(articles: list[Article], cache_path: Path) -> None:
    cache = read_content_cache(cache_path)
    for article in articles:
        article_id = article_id_from_link(article.original_link)
        cached = cache.get(article.original_link) or cache.get(article_id) or {}
        for field in CONTENT_FIELDS:
            setattr(article, field, cached.get(field, getattr(article, field, "")))


def normalize_text(value: str) -> str:
    value = (value or "").lower().replace("\xa0", " ")
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", value)


def contains_any(text: str, words: list[str]) -> bool:
    low = text.lower()
    return any(word.lower() in low for word in words)


def source_weight(source: str) -> float:
    if source in SOURCE_WEIGHT_OVERRIDES:
        return float(SOURCE_WEIGHT_OVERRIDES[source])

    text = source.lower()
    if contains_any(text, ["半导体", "芯片", "集成电路", "ic", "封测", "晶圆"]):
        return 86.0
    if contains_any(text, ["光通讯", "光通信", "光子", "光学", "光模块"]):
        return 82.0
    if contains_any(text, ["算力", "数据中心", "云原生", "infra"]):
        return 80.0
    if contains_any(text, ["调研", "纪要", "研报"]):
        return 78.0
    if contains_any(text, ["ai", "人工智能", "机器学习", "深度学习", "nlp", "data"]):
        return 70.0
    if contains_any(text, ["科技", "产业", "财经"]):
        return 64.0
    return 52.0


def extract_feature_tokens(title: str) -> set[str]:
    text = title.lower().replace("\xa0", " ")
    tokens = set(re.findall(r"[a-zA-Z][a-zA-Z0-9.+-]*|[0-9]+%?", text))
    for keyword in BUSINESS_KEYWORDS + STRONG_ENTITIES:
        if keyword.lower() in text:
            tokens.add(keyword.lower())
    return {token for token in tokens if len(token) > 1}


def extract_strong_entities(title: str) -> set[str]:
    text = title.lower().replace("\xa0", " ")
    return {entity.lower() for entity in STRONG_ENTITIES if entity.lower() in text}


def jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def char_bigram_jaccard(left: str, right: str) -> float:
    def bigrams(value: str) -> set[str]:
        return {value[i : i + 2] for i in range(max(0, len(value) - 1))}

    return jaccard(bigrams(left), bigrams(right))


def event_strength(title: str) -> float:
    text = title.lower().replace("\xa0", " ")
    hits = [score for word, score in EVENT_KEYWORDS.items() if word.lower() in text]
    if not hits:
        return 35.0
    return min(100.0, max(hits) + min(12.0, (len(hits) - 1) * 4.0))


def cluster_similarity(left: Candidate, right: Candidate) -> float:
    a = normalize_text(left.title)
    b = normalize_text(right.title)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0

    sequence_score = SequenceMatcher(None, a, b).ratio()
    bigram_score = char_bigram_jaccard(a, b)
    left_tokens = extract_feature_tokens(left.title)
    right_tokens = extract_feature_tokens(right.title)
    shared_tokens = left_tokens & right_tokens
    informative_shared_tokens = shared_tokens - GENERIC_CLUSTER_TOKENS
    token_score_raw = jaccard(left_tokens, right_tokens)
    token_score = 0.0
    if len(informative_shared_tokens) >= 2 or informative_shared_tokens & extract_strong_entities(left.title):
        token_score = token_score_raw

    left_entities = extract_strong_entities(left.title)
    right_entities = extract_strong_entities(right.title)
    shared_entities = left_entities & right_entities
    entity_score = 0.0
    if len(shared_entities) >= 2:
        entity_score = 0.86
    elif (
        len(shared_entities) == 1
        and max(sequence_score, bigram_score, token_score_raw) >= 0.35
        and event_strength(left.title) >= 70
        and event_strength(right.title) >= 55
    ):
        entity_score = 0.78

    return max(sequence_score, bigram_score, token_score, entity_score)


def load_articles(path: Path) -> list[Article]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    articles = []
    article_fields = set(Article.__dataclass_fields__)
    for row in rows:
        article = Article(**{field: row.get(field, "") for field in article_fields})
        for field in ENGAGEMENT_FIELDS:
            setattr(article, field, parse_count(row.get(field, 0)))
        for field in CONTENT_FIELDS:
            setattr(article, field, row.get(field, ""))
        articles.append(article)
    return articles


def articles_for_day(day: str, input_path: Path | None, db_path: Path) -> list[Article]:
    default_raw = DATA_DIR / f"wewe_daily_brief_{day}_raw.csv"
    if input_path:
        return load_articles(input_path)
    if default_raw.exists():
        return load_articles(default_raw)
    articles = fetch_articles(day, db_path)
    write_csv(default_raw, [asdict(article) for article in articles], list(Article.__dataclass_fields__.keys()))
    return articles


def to_candidate(article: Article) -> Candidate:
    row = asdict(article)
    section, stage, topic = classify_refined(row)
    return Candidate(
        source=article.source,
        title=article.title,
        summary=article.summary,
        keywords=article.keywords,
        category=article.category,
        original_link=article.original_link,
        published_at=article.published_at,
        section=section,
        stage=stage,
        topic=topic,
        read_count=getattr(article, "read_count", 0),
        like_count=getattr(article, "like_count", 0),
        wow_count=getattr(article, "wow_count", 0),
        comment_count=getattr(article, "comment_count", 0),
        share_count=getattr(article, "share_count", 0),
        content_summary=getattr(article, "content_summary", ""),
        content_text=getattr(article, "content_text", "") or getattr(article, "content_html", ""),
        summary_source=getattr(article, "summary_source", ""),
        content_status=getattr(article, "content_status", ""),
    )


def cluster_candidates(candidates: list[Candidate], threshold: float) -> list[list[Candidate]]:
    groups: list[list[Candidate]] = []
    for candidate in candidates:
        for group in groups:
            if cluster_similarity(candidate, group[0]) >= threshold:
                group.append(candidate)
                break
        else:
            groups.append([candidate])
    return groups


def duplicate_score(count: int, source_count: int) -> float:
    if count <= 1:
        return 35.0
    if count == 2:
        return 72.0 if source_count > 1 else 64.0
    if count == 3:
        return 88.0
    return 100.0


def relevance_score(candidate: Candidate) -> float:
    text = f"{candidate.title} {candidate.source} {candidate.topic}".lower()
    keyword_hits = sum(1 for word in BUSINESS_KEYWORDS if word.lower() in text)
    keyword_bonus = min(18.0, keyword_hits * 3.0)

    if candidate.section == "光互连/光计算/光模块":
        base = 88.0
    elif candidate.section == "会议/报告/活动资讯":
        base = 48.0
        if contains_any(text, ["ai", "算力", "光", "芯片", "半导体", "自动驾驶", "agent"]):
            base += 20.0
    elif candidate.stage.startswith("上游"):
        base = 88.0
    elif candidate.stage.startswith("中游"):
        base = 82.0
    elif candidate.stage.startswith("模型层"):
        base = 72.0
    elif candidate.stage.startswith("下游"):
        base = 66.0
    elif candidate.section == "AI产业链":
        base = 64.0
    else:
        base = 24.0

    return min(100.0, base + keyword_bonus)


def bucket_for(candidate: Candidate) -> str:
    if candidate.section == "会议/报告/活动资讯":
        return "会议/报告/活动资讯"
    if candidate.section == "光互连/光计算/光模块":
        return "光互连/光计算/光模块"
    if candidate.stage.startswith("上游"):
        return "AI芯片/半导体核心"
    if candidate.stage.startswith("中游"):
        return "AI Infra/算力基础设施"
    if candidate.stage.startswith("模型层"):
        return "AI算法/大模型"
    if candidate.stage.startswith("下游") or candidate.stage.startswith("待细分"):
        return "AI应用/Agent/下游"
    return "其他"


def timeliness(candidate: Candidate, earliest: datetime | None, latest: datetime | None) -> float:
    published_at = parse_dt(candidate.published_at)
    if not published_at or not earliest or not latest:
        return 80.0
    total = (latest - earliest).total_seconds()
    if total <= 0:
        return 100.0
    offset = (published_at - earliest).total_seconds()
    return max(70.0, min(100.0, 70.0 + 30.0 * offset / total))


def raw_engagement(group: list[Candidate]) -> int:
    return sum(
        item.read_count
        + item.like_count * 8
        + item.wow_count * 10
        + item.comment_count * 5
        + item.share_count * 3
        for item in group
    )


def engagement_totals(group: list[Candidate]) -> dict[str, int]:
    return {
        "read_count": sum(item.read_count for item in group),
        "like_count": sum(item.like_count for item in group),
        "wow_count": sum(item.wow_count for item in group),
        "comment_count": sum(item.comment_count for item in group),
        "share_count": sum(item.share_count for item in group),
    }


def normalized_engagement_score(raw_value: int, max_raw_value: int) -> float:
    if raw_value <= 0 or max_raw_value <= 0:
        return 0.0
    return 40.0 + 60.0 * math.log1p(raw_value) / math.log1p(max_raw_value)


def pick_representative(group: list[Candidate]) -> Candidate:
    return max(
        group,
        key=lambda item: (
            source_weight(item.source),
            relevance_score(item),
            event_strength(item.title),
            item.published_at,
        ),
    )


def summarize_from_group(group: list[Candidate], representative: Candidate) -> tuple[str, str, str]:
    for item in [representative, *group]:
        if item.content_summary.strip():
            return item.content_summary.strip(), item.summary_source or "content_summary", item.content_status or "ok"
        extracted = extract_content_summary(item.content_text)
        if extracted:
            return extracted, "content_text_extractive", item.content_status or "ok"
    return "未获取正文，暂不生成内容摘要。", "missing_content", "missing"


def build_heat_reason(
    duplicate_count_value: int,
    unique_source_count: int,
    source_weight_value: float,
    relevance_value: float,
    event_value: float,
    representative: Candidate,
    engagement_value: float,
    totals: dict[str, int],
) -> str:
    reasons = []
    if engagement_value > 0:
        reasons.append(
            f"互动数据可用：阅读{totals['read_count']} / 点赞{totals['like_count']} / 在看{totals['wow_count']}"
        )
    if duplicate_count_value > 1:
        reasons.append(f"{duplicate_count_value}篇相似报道/{unique_source_count}个来源")
    if source_weight_value >= 88:
        reasons.append("高权重产业源")
    elif source_weight_value >= 76:
        reasons.append("较高权重来源")
    if relevance_value >= 90:
        reasons.append("核心产业链关键词")
    elif relevance_value >= 76:
        reasons.append("高业务相关")
    if event_value >= 78:
        reasons.append("强事件信号")
    elif event_value >= 60:
        reasons.append("中等事件信号")
    if representative.section == "光互连/光计算/光模块":
        reasons.append("光互连/光模块重点观察")
    if representative.section == "会议/报告/活动资讯":
        reasons.append("会议/报告/活动资料池")
    if not reasons:
        reasons.append("基础相关资讯")
    return "；".join(reasons)


def score_groups(groups: list[list[Candidate]]) -> list[HotCluster]:
    all_dates = [parse_dt(item.published_at) for group in groups for item in group]
    known_dates = [item for item in all_dates if item is not None]
    earliest = min(known_dates) if known_dates else None
    latest = max(known_dates) if known_dates else None
    engagement_values = [raw_engagement(group) for group in groups]
    max_engagement = max(engagement_values, default=0)

    clusters: list[HotCluster] = []
    for group, raw_engagement_value in zip(groups, engagement_values):
        representative = pick_representative(group)
        unique_sources = sorted({item.source for item in group if item.source})
        source_score = min(100.0, max(source_weight(item.source) for item in group) + min(10.0, 3.0 * (len(unique_sources) - 1)))
        relevance = max(relevance_score(item) for item in group)
        event = max(event_strength(item.title) for item in group)
        time_score = max(timeliness(item, earliest, latest) for item in group)
        dupe_score = duplicate_score(len(group), len(unique_sources))
        engagement_score = normalized_engagement_score(raw_engagement_value, max_engagement)
        totals = engagement_totals(group)
        content_summary, summary_source, content_status = summarize_from_group(group, representative)
        if max_engagement > 0:
            scoring_mode = "engagement_plus_editorial"
            heat_score = round(
                engagement_score * 0.30
                + dupe_score * 0.20
                + source_score * 0.15
                + relevance * 0.20
                + event * 0.10
                + time_score * 0.05,
                1,
            )
        else:
            scoring_mode = "editorial_proxy"
            heat_score = round(dupe_score * 0.35 + source_score * 0.20 + relevance * 0.25 + event * 0.15 + time_score * 0.05, 1)

        keywords = []
        for item in group:
            for keyword in re.split(r"[、,，;；\s]+", item.keywords or ""):
                if keyword and keyword not in keywords:
                    keywords.append(keyword)
            for keyword in BUSINESS_KEYWORDS:
                if keyword.lower() in item.title.lower() and keyword not in keywords:
                    keywords.append(keyword)

        sorted_group = sorted(group, key=lambda item: item.published_at, reverse=True)
        clusters.append(
            HotCluster(
                heat_rank=0,
                selected_rank=0,
                selected="no",
                heat_score=heat_score,
                duplicate_count=len(group),
                unique_source_count=len(unique_sources),
                bucket=bucket_for(representative),
                section=representative.section,
                stage=representative.stage,
                topic=representative.topic,
                title=representative.title,
                summary=representative.summary,
                heat_reason=build_heat_reason(
                    len(group),
                    len(unique_sources),
                    source_score,
                    relevance,
                    event,
                    representative,
                    engagement_score,
                    totals,
                ),
                sources="；".join(unique_sources),
                source_weight_score=round(source_score, 1),
                relevance_score=round(relevance, 1),
                event_strength_score=round(event, 1),
                timeliness_score=round(time_score, 1),
                duplicate_score=round(dupe_score, 1),
                engagement_score=round(engagement_score, 1),
                read_count=totals["read_count"],
                like_count=totals["like_count"],
                wow_count=totals["wow_count"],
                comment_count=totals["comment_count"],
                share_count=totals["share_count"],
                scoring_mode=scoring_mode,
                content_summary=content_summary,
                summary_source=summary_source,
                content_status=content_status,
                original_link=representative.original_link,
                original_links="；".join(item.original_link for item in sorted_group),
                published_times="；".join(item.published_at for item in sorted_group),
                duplicate_titles="；".join(item.title for item in sorted_group),
                keywords="、".join(keywords[:12]),
            )
        )

    clusters.sort(key=lambda item: (-item.heat_score, -item.duplicate_count, BUCKET_ORDER.index(item.bucket) if item.bucket in BUCKET_ORDER else 99, item.title))
    for index, cluster in enumerate(clusters, start=1):
        cluster.heat_rank = index
    return clusters


def quotas_for(max_items: int) -> dict[str, int]:
    if max_items <= 20:
        return COMPACT_BUCKET_QUOTAS
    return DEFAULT_BUCKET_QUOTAS


def select_top(clusters: list[HotCluster], max_items: int) -> list[HotCluster]:
    selected: list[HotCluster] = []
    selected_ids: set[int] = set()
    quota_map = quotas_for(max_items)

    for bucket in BUCKET_ORDER:
        quota = quota_map[bucket]
        bucket_rows = [cluster for cluster in clusters if cluster.bucket == bucket]
        for cluster in bucket_rows[:quota]:
            if len(selected) >= max_items:
                break
            selected.append(cluster)
            selected_ids.add(id(cluster))

    for cluster in clusters:
        if len(selected) >= max_items:
            break
        if id(cluster) not in selected_ids:
            selected.append(cluster)
            selected_ids.add(id(cluster))

    selected.sort(key=lambda item: (-item.heat_score, -item.duplicate_count, BUCKET_ORDER.index(item.bucket) if item.bucket in BUCKET_ORDER else 99, item.title))
    for index, cluster in enumerate(selected, start=1):
        cluster.selected = "yes"
        cluster.selected_rank = index
    return selected


def escape_md(value: object) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def write_markdown(path: Path, clusters: list[HotCluster], selected: list[HotCluster], day: str, raw_count: int) -> None:
    bucket_counts = {bucket: sum(1 for item in selected if item.bucket == bucket) for bucket in BUCKET_ORDER}
    duplicate_topics = sum(1 for item in clusters if item.duplicate_count > 1)
    has_engagement = any(item.engagement_score > 0 for item in clusters)
    lines = [
        f"# {day} 高热度公众号情报 Top {len(selected)}",
        "",
        "## MVP 功能",
        "",
        f"本版本从 WeWe RSS 读取当天公众号文章，先按标题相似度和核心实体做事件聚合，再计算热度分，最后按分类配额筛出 {len(selected)} 条以内的高热度资讯。脚本已预留阅读、点赞、在看、评论、分享字段；当这些字段有数据时会自动进入评分。",
        "",
        "## 评分规则",
        "",
    ]
    if has_engagement:
        lines.extend(
            [
                "- 互动数据：30%",
                "- 重复报道数：20%",
                "- 来源权重：15%",
                "- 业务相关度：20%",
                "- 事件强度：10%",
                "- 时效性：5%",
            ]
        )
    else:
        lines.extend(
            [
                "- 当前未检测到阅读/点赞字段，使用替代热度模型。",
                "- 重复报道数：35%",
                "- 来源权重：20%",
                "- 业务相关度：25%",
                "- 事件强度：15%",
                "- 时效性：5%",
            ]
        )
    lines.extend(
        [
        "",
        "## 今日概览",
        "",
        f"- 原始文章数：{raw_count}",
        f"- 聚合主题数：{len(clusters)}",
        f"- 重复主题数：{duplicate_topics}",
        f"- 入选主题数：{len(selected)}",
        ]
    )
    for bucket in BUCKET_ORDER:
        lines.append(f"- {bucket}：{bucket_counts.get(bucket, 0)}")

    lines.extend(
        [
            "",
            f"## Top {len(selected)} 总表",
            "",
            "| 排名 | 热度分 | 类别 | 重复数 | 互动 | 标题 | 热度原因 | 来源 | 链接 |",
            "|---:|---:|---|---:|---|---|---|---|---|",
        ]
    )
    for item in selected:
        engagement_text = f"读{item.read_count}/赞{item.like_count}/在看{item.wow_count}"
        lines.append(
            "| "
            + " | ".join(
                [
                    escape_md(item.selected_rank),
                    escape_md(item.heat_score),
                    escape_md(item.bucket),
                    escape_md(item.duplicate_count),
                    escape_md(engagement_text),
                    escape_md(item.title),
                    escape_md(item.heat_reason),
                    escape_md(item.sources),
                    escape_md(item.original_link),
                ]
            )
            + " |"
        )

    for bucket in BUCKET_ORDER:
        bucket_rows = [item for item in selected if item.bucket == bucket]
        lines.extend(["", f"## {bucket}", ""])
        if not bucket_rows:
            lines.append("无。")
            continue
        for item in bucket_rows:
            lines.extend(
                [
                    f"### {item.selected_rank}. {item.title}",
                    "",
                    f"- 热度分：{item.heat_score}",
                    f"- 热度原因：{item.heat_reason}",
                    f"- 互动数据：阅读 {item.read_count} / 点赞 {item.like_count} / 在看 {item.wow_count} / 评论 {item.comment_count} / 分享 {item.share_count}",
                    f"- 来源：{item.sources}",
                    f"- 产业链位置：{item.stage}",
                    f"- 原文：{item.original_link}",
                    "",
                ]
            )

    path.write_text("\n".join(lines), encoding="utf-8")


def write_wecom(path: Path, selected: list[HotCluster], day: str, raw_count: int, cluster_count: int) -> None:
    has_engagement = any(item.engagement_score > 0 for item in selected)
    lines = [
        f"【AI芯片产业情报｜{day}】",
        "",
    ]

    section_titles = {
        "AI芯片/半导体核心": "一、AI芯片 / 半导体核心",
        "AI Infra/算力基础设施": "二、AI Infra / 算力基础设施",
        "AI算法/大模型": "三、AI算法 / 大模型",
        "AI应用/Agent/下游": "四、AI应用 / Agent / 下游",
        "光互连/光计算/光模块": "五、光互连 / 光计算 / 光模块",
        "会议/报告/活动资讯": "六、会议 / 报告 / 活动资讯",
        "其他": "七、其他",
    }
    for bucket in BUCKET_ORDER:
        bucket_rows = [item for item in selected if item.bucket == bucket]
        if not bucket_rows:
            continue
        lines.extend([section_titles[bucket] + f"（{len(bucket_rows)}条）", ""])
        for item in bucket_rows:
            lines.extend([item.title, f"来源：{item.sources}"])
            if item.content_status == "ok" and item.content_summary.strip():
                lines.append(f"摘要：{item.content_summary}")
            if has_engagement:
                lines.append(f"互动：阅读{item.read_count} / 点赞{item.like_count} / 在看{item.wow_count}")
            lines.extend([f"链接：{item.original_link}", ""])

    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")

def write_outputs(clusters: list[HotCluster], selected: list[HotCluster], day: str, raw_count: int) -> dict[str, Path]:
    stem = f"wewe_daily_brief_{day}"
    top_label = f"hot_top{len(selected)}"
    all_csv = DATA_DIR / f"{stem}_hot_scored_all.csv"
    top_csv = DATA_DIR / f"{stem}_{top_label}.csv"
    md = DATA_DIR / f"{stem}_{top_label}.md"
    wecom = DATA_DIR / f"{stem}_{top_label}_wecom.txt"
    missing_content_csv = DATA_DIR / f"{stem}_{top_label}_missing_content_for_summary.csv"

    fieldnames = list(HotCluster.__dataclass_fields__.keys())
    write_csv(all_csv, [asdict(item) for item in clusters], fieldnames)
    write_csv(top_csv, [asdict(item) for item in selected], fieldnames)
    write_markdown(md, clusters, selected, day, raw_count)
    write_wecom(wecom, selected, day, raw_count, len(clusters))
    missing_rows = [
        {
            "selected_rank": item.selected_rank,
            "source": item.sources,
            "title": item.title,
            "original_link": item.original_link,
            "content_status": item.content_status,
            "note": "需要先获取正文或人工补充 content_summary，才能生成基于文章内容的摘要。",
        }
        for item in selected
        if item.content_status != "ok"
    ]
    write_csv(
        missing_content_csv,
        missing_rows,
        ["selected_rank", "source", "title", "original_link", "content_status", "note"],
    )
    return {"all_csv": all_csv, "top_csv": top_csv, "md": md, "wecom": wecom, "missing_content_csv": missing_content_csv}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate a hotness-ranked WeWe RSS brief.")
    parser.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument("--input", type=Path, default=None, help="Optional daily raw CSV.")
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--max-items", type=int, default=20)
    parser.add_argument("--content-cache", type=Path, default=CONTENT_CACHE_PATH)
    parser.add_argument("--similarity-threshold", type=float, default=0.76)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    articles = articles_for_day(args.date, args.input, args.db)
    attach_content_cache(articles, args.content_cache)
    candidates = [to_candidate(article) for article in articles]
    groups = cluster_candidates(candidates, args.similarity_threshold)
    clusters = score_groups(groups)
    selected = select_top(clusters, args.max_items)
    outputs = write_outputs(clusters, selected, args.date, len(articles))

    print(f"date={args.date}")
    print(f"raw_articles={len(articles)}")
    print(f"clusters={len(clusters)}")
    print(f"selected={len(selected)}")
    for bucket in BUCKET_ORDER:
        print(f"{bucket}={sum(1 for item in selected if item.bucket == bucket)}")
    for name, path in outputs.items():
        print(f"{name}={path}")


if __name__ == "__main__":
    main()
