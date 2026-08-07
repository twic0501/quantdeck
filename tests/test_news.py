from __future__ import annotations

from datetime import datetime, timezone

from qd.news.intelligence import build_events, title_similarity
from qd.news.rss import NewsItem
from qd.news.study import event_study
from qd.studio.store import list_news_events, save_news_event


def item(title: str, source: str, sentiment_hint: str = "") -> NewsItem:
    return NewsItem(title=title, summary=sentiment_hint, source=source,
                    url=f"https://{source}/{title[:5]}", published=datetime.now(timezone.utc),
                    source_weight=1, relevance=1, impact="cao",
                    ingested_at=datetime.now(timezone.utc))


def test_duplicate_news_clusters_and_corroborates():
    items = [
        item("Fed signals rate cut as inflation cools", "Fed", "dovish lower rates"),
        item("Federal Reserve signals rate cut while inflation cools", "CNBC", "dovish"),
    ]
    _, events = build_events(items, use_embeddings=False, persist=False)
    assert len(events) == 1
    assert events[0].corroborations == 1
    assert events[0].impact.confidence >= .45


def test_price_reporting_is_not_causal_signal():
    articles, _ = build_events([item("Gold rises to record high", "Newswire")],
                               use_embeddings=False, persist=False)
    assert articles[0].sentiment == 0


def test_different_news_does_not_cluster():
    assert title_similarity("Fed cuts rates", "Mine output falls in Peru") < .2


def test_news_event_persistence(tmp_path):
    _, events = build_events([item("Fed signals rate cut", "Fed", "dovish")],
                             use_embeddings=False, persist=False)
    path = tmp_path / "journal.db"
    save_news_event(events[0], path)
    assert list_news_events(path=path)[0]["id"] == events[0].id


def test_event_study_uses_ingestion_time_not_publication_time():
    import pandas as pd
    idx = pd.date_range("2026-01-01", periods=20, freq="min", tz="UTC")
    prices = pd.DataFrame({"close": range(100, 120)}, index=idx)
    event = {"id": "e1", "published_at": idx[0].isoformat(),
             "first_ingested_at": idx[10].isoformat()}
    row = event_study(prices, [event], horizons=(1,))[0]
    assert row["base_price"] == 110
    assert row["return_1m_pct"] == round((111 / 110 - 1) * 100, 5)
