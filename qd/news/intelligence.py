"""Source-aware news event clustering and deterministic gold impact scoring."""

from __future__ import annotations

import asyncio
import hashlib
import math
import re
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Iterable

from qd.core.config import get_config
from qd.data.symbols import resolve
from qd.news.rss import NewsItem, fetch_news
from qd.news.sentiment import score_all
from qd.studio.models import (AuditEvent, NewsArticle, NewsDirection, NewsEvent,
                              NewsImpactAssessment)
from qd.studio.store import append_audit, save_article, save_news_event

CHANNELS: list[tuple[str, re.Pattern]] = [
    ("fed_rates", re.compile(r"\b(fed|fomc|powell|rate cut|rate hike|interest rate)\b", re.I)),
    ("inflation", re.compile(r"\b(cpi|ppi|pce|inflation|consumer prices)\b", re.I)),
    ("employment", re.compile(r"\b(nfp|payroll|employment|unemployment|jobs report)\b", re.I)),
    ("yields_dxy", re.compile(r"\b(dxy|dollar index|treasury|real yield|bond yield)\b", re.I)),
    ("geopolitics", re.compile(r"\b(war|attack|conflict|sanction|tariff|geopolit)\b", re.I)),
    ("etf_flows", re.compile(r"\b(etf|gld|inflow|outflow)\b", re.I)),
    ("central_banks", re.compile(r"\bcentral banks?|reserve purchases?|gold reserves?\b", re.I)),
]
CAUSAL = re.compile(r"\b(fed|rate|inflation|cpi|ppi|pce|payroll|yield|dollar|war|attack|"
                    r"sanction|tariff|etf|central bank|demand|supply)\b", re.I)
PRICE_REPORT = re.compile(r"\bgold (rises|falls|gains|drops|surges|slips|hits|trades)\b", re.I)


def channel_for(text: str) -> str:
    return next((name for name, pat in CHANNELS if pat.search(text)), "other")


def tokens(text: str) -> set[str]:
    stop = {"the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "as", "with"}
    return {x for x in re.findall(r"[a-z0-9]+", text.lower()) if len(x) > 2 and x not in stop}


def title_similarity(a: str, b: str) -> float:
    aa, bb = tokens(a), tokens(b)
    return len(aa & bb) / len(aa | bb) if aa and bb else 0.0


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    den = math.sqrt(sum(x*x for x in a) * sum(x*x for x in b))
    return dot / den if den else 0.0


def to_article(item: NewsItem, index: int = 0) -> NewsArticle:
    key = f"{item.source}|{item.url}|{item.title}|{item.ingested_at.isoformat()}"
    text = item.text
    sentiment = item.sentiment
    # A headline reporting the price itself is not an independent causal signal.
    if PRICE_REPORT.search(text) and not CAUSAL.search(text):
        sentiment = 0.0
    return NewsArticle(
        id=hashlib.sha256(key.encode()).hexdigest()[:24], title=item.title,
        summary=item.summary, source=item.source, url=item.url,
        published_at=item.published, ingested_at=item.ingested_at,
        source_weight=item.source_weight, relevance=item.relevance,
        impact=item.impact, sentiment=sentiment, channel=channel_for(text),
    )


def cluster_articles(articles: list[NewsArticle], use_embeddings: bool = True) -> list[list[NewsArticle]]:
    embeddings: list[list[float]] = []
    if use_embeddings and articles:
        try:
            from qd.llm.ollama import embed
            embeddings = embed([a.title for a in articles])
        except Exception:
            embeddings = []
    groups: list[list[int]] = []
    for i, article in enumerate(articles):
        best_group = None
        best = 0.0
        for gi, group in enumerate(groups):
            for j in group:
                sim = title_similarity(article.title, articles[j].title)
                if len(embeddings) == len(articles):
                    sim = max(sim, _cosine(embeddings[i], embeddings[j]))
                if sim > best:
                    best, best_group = sim, gi
        threshold = .86 if len(embeddings) == len(articles) else .48
        if best_group is not None and best >= threshold:
            groups[best_group].append(i)
        else:
            groups.append([i])
    return [[articles[i] for i in group] for group in groups]


def assess_event(group: list[NewsArticle]) -> NewsEvent:
    ordered = sorted(group, key=lambda a: a.ingested_at)
    weights = [a.source_weight * a.relevance for a in group]
    weighted = sum(a.sentiment * w for a, w in zip(group, weights)) / max(sum(weights), 1e-9)
    positive = sum(1 for a in group if a.sentiment > .15)
    negative = sum(1 for a in group if a.sentiment < -.15)
    contradictions = min(positive, negative)
    sources = sorted(set(a.source for a in group))
    corroborations = max(0, len(sources) - 1)
    impact_bonus = max({"thap": 0, "vua": 12, "cao": 25}.get(a.impact, 0) for a in group)
    signed_bonus = 0 if abs(weighted) < .05 else (impact_bonus if weighted > 0 else -impact_bonus)
    score = max(-100.0, min(100.0, weighted * 75 + signed_bonus))
    confidence = min(1.0, .25 + max(weights, default=0) * .35 + corroborations * .16)
    confidence *= max(.25, 1 - contradictions * .3)
    if confidence < .45 or (len(sources) == 1 and abs(score) >= 55):
        direction = NewsDirection.UNCONFIRMED
    elif positive and negative:
        direction = NewsDirection.MIXED
    elif score > 8:
        direction = NewsDirection.POSITIVE
    elif score < -8:
        direction = NewsDirection.NEGATIVE
    else:
        direction = NewsDirection.MIXED
    channel_counts: dict[str, int] = defaultdict(int)
    for a in group:
        channel_counts[a.channel] += 1
    channel = max(channel_counts, key=channel_counts.get)
    reasons = [f"{len(group)} bài từ {len(sources)} nguồn độc lập",
               f"Sắc thái nhân trọng số {weighted:+.2f}"]
    if contradictions:
        reasons.append(f"Có {contradictions} cặp báo cáo trái hướng")
    eid = hashlib.sha256("|".join(sorted(a.fingerprint for a in group)).encode()).hexdigest()[:24]
    return NewsEvent(
        id=eid, title=ordered[0].title, article_ids=[a.id for a in ordered], sources=sources,
        first_published_at=min((a.published_at for a in group if a.published_at), default=None),
        first_ingested_at=ordered[0].ingested_at,
        impact=NewsImpactAssessment(direction, round(score, 1), round(confidence, 2),
                                    240 if channel in {"fed_rates", "inflation", "employment"} else 60,
                                    channel, reasons),
        corroborations=corroborations, contradictions=contradictions,
        price_reaction={"1m": None, "5m": None, "15m": None},
    )


def build_events(items: list[NewsItem], use_embeddings: bool | None = None,
                 persist: bool = True) -> tuple[list[NewsArticle], list[NewsEvent]]:
    _, scored = score_all(items, "XAUUSD")
    articles = [to_article(item, i) for i, item in enumerate(scored)]
    groups = cluster_articles(articles, get_config().news.use_embeddings
                              if use_embeddings is None else use_embeddings)
    events = sorted((assess_event(g) for g in groups),
                    key=lambda e: e.first_ingested_at, reverse=True)
    if persist:
        for article in articles:
            save_article(article)
        for event in events:
            save_news_event(event)
        append_audit(AuditEvent("news.refresh", {
            "articles": len(articles), "events": len(events),
            "high_impact": sum(abs(e.impact.score) >= 65 for e in events),
        }, actor="news-intelligence"))
    return articles, events


class NewsService:
    def __init__(self):
        self.articles: list[NewsArticle] = []
        self.events: list[NewsEvent] = []
        self.last_refresh: datetime | None = None
        self.error = ""
        self.task: asyncio.Task | None = None
        self.running = False

    async def refresh(self) -> None:
        try:
            items = await asyncio.to_thread(fetch_news, resolve("XAUUSD"), 60)
            self.articles, self.events = await asyncio.to_thread(build_events, items)
            self.last_refresh = datetime.now(timezone.utc)
            self.error = ""
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            append_audit(AuditEvent("news.error", {"error": self.error}, actor="news-intelligence"))

    async def run(self) -> None:
        self.running = True
        while self.running:
            await self.refresh()
            await asyncio.sleep(get_config().news.poll_seconds)

    def start(self) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.run(), name="news-intelligence")

    async def stop(self) -> None:
        self.running = False
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
            self.task = None
