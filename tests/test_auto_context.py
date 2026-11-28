import json
import sqlite3
import unittest
from app import auto_context as context


class NewsTests(unittest.TestCase):
    def test_received_later_never_available_to_earlier_decision(self):
        with sqlite3.connect(":memory:") as conn:
            conn.executescript(context.NEWS_SCHEMA)
            conn.execute("INSERT INTO auto_news VALUES ('n','News','https://example.com','Test',1000,3000)")
            self.assertEqual(context.news_asof(conn, 2000), [])
            self.assertEqual(len(context.news_asof(conn, 3000)), 1)

    def test_unsafe_xml_is_rejected(self):
        with self.assertRaises(ValueError):
            context.parse_feed(b'<!DOCTYPE root [<!ENTITY x "hi">]><rss/>', 'Test', 1)

    def test_unknown_news_or_candidate_rejected(self):
        candidates = [{"id": "a"}]
        for row in [{"id": "b", "action": "allow"}, {"id": "a", "action": "allow", "news_ids": ["invented"]}]:
            with self.assertRaises(ValueError):
                context.parse_review(json.dumps({"decisions": [row]}), candidates, [])

    def test_missing_ai_decisions_and_invalid_output_wait(self):
        c = [{"id": "a"}]
        r = context.parse_review('{"decisions":[]}', c, [])
        self.assertEqual(r["decisions"][0]["action"], "wait")
        r = context.review_candidates(c, [], 1, reviewer=lambda _: 'Buy everything')
        self.assertEqual(r["state"], "unavailable")
        self.assertEqual(r["decisions"][0]["action"], "wait")

    def test_future_and_undated_articles_are_excluded(self):
        body = b'<rss><channel><item><title>Future</title><link>https://example.com</link><pubDate>Fri, 01 Jan 2100 12:00:00 GMT</pubDate></item><item><title>Undated</title><link>https://example.com</link></item></channel></rss>'
        self.assertEqual(context.parse_feed(body, 'Test', 1795850000000), [])
