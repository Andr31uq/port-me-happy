"""YouTube collector against a fake client returning responses in the Data API v3 shape."""

import json
from datetime import datetime, timezone

import httplib2
import pytest
from googleapiclient.errors import HttpError

from collectors import youtube as yt
from collectors.base import CollectorUnavailable

SINCE = datetime(2026, 6, 1, tzinfo=timezone.utc)


def http_error(status: int, reason: str) -> HttpError:
    body = json.dumps({"error": {"code": status, "errors": [{"reason": reason}]}}).encode()
    return HttpError(httplib2.Response({"status": status}), body)


def search_item(video_id: str, title: str) -> dict:
    return {"kind": "youtube#searchResult", "id": {"kind": "youtube#video", "videoId": video_id},
            "snippet": {"title": title, "channelTitle": "x", "publishedAt": "2026-10-01T10:00:00Z"}}


def comment(cid: str, text: str, published: str, parent: str | None = None) -> dict:
    snippet = {
        "videoId": "v", "textDisplay": text, "textOriginal": text, "authorDisplayName": "Real Name",
        "authorProfileImageUrl": "https://example.invalid/a.jpg", "authorChannelUrl": "http://youtube.com/channel/UCx",
        "authorChannelId": {"value": "UCauthor1"}, "likeCount": 4, "publishedAt": published, "updatedAt": published,
    }
    if parent:
        snippet["parentId"] = parent
    return {"kind": "youtube#comment", "id": cid, "snippet": snippet}


def thread(cid: str, text: str, published: str, replies=()) -> dict:
    item = {"kind": "youtube#commentThread", "id": cid,
            "snippet": {"videoId": "v", "topLevelComment": comment(cid, text, published), "totalReplyCount": len(replies)}}
    if replies:
        item["replies"] = {"comments": [comment(r[0], r[1], r[2], parent=cid) for r in replies]}
    return item


class Req:
    def __init__(self, value):
        self.value = value

    def execute(self):
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class FakeYouTube:
    """search().list / commentThreads().list with scripted responses; records every call."""

    def __init__(self, searches, comments):
        self.searches, self.comments, self.calls = list(searches), comments, []

    def search(self):
        return self

    def commentThreads(self):
        return self

    def list(self, **kw):
        self.calls.append(kw)
        if "q" in kw:
            return Req(self.searches.pop(0))
        value = self.comments[kw["videoId"]]
        if isinstance(value, list):  # pages
            return Req(value.pop(0))
        return Req(value)


CONFIG = {"queries": ["orange romania", "digi mobil"], "max_comment_pages_per_video": 2, "results_per_page": 25}


def run(client, **over):
    collector = yt.YouTubeCollector({**CONFIG, **over}, client)
    return collector, list(collector.collect(SINCE, over.get("limit", 100)))


def test_search_to_comments_mapping_and_gdpr():
    client = FakeYouTube(
        searches=[{"items": [search_item("v1", "Orange Romania review abonament")]}, {"items": []}],
        comments={"v1": {"items": [
            thread("c1", "Merge bine reteaua in oras", "2026-11-01T10:00:00Z",
                   replies=[("c1.r1", "La mine nu merge deloc", "2026-11-02T10:00:00Z")]),
        ]}},
    )
    collector, mentions = run(client)
    assert [m.external_id for m in mentions] == ["c1", "c1.r1"]
    top, reply = mentions
    assert (top.source, top.likes, top.replies, top.author_id) == ("youtube", 4, 1, "UCauthor1")
    assert top.url == "https://www.youtube.com/watch?v=v1&lc=c1" and top.parent_title.startswith("Orange Romania")
    assert top.query == "orange romania" and top.brand_hint == "orange"  # video title names exactly one operator
    assert reply.replies is None
    assert top.created_at == datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)
    dumped = json.dumps(top.raw)
    for private in ("Real Name", "example.invalid", "UCx", "UCauthor1", "authorDisplayName"):
        assert private not in dumped
    # API parameters: Romania only, plain text, newest comments first
    search_call, comments_call = client.calls[0], client.calls[1]
    assert search_call["regionCode"] == "RO" and search_call["relevanceLanguage"] == "ro" and search_call["type"] == "video"
    assert comments_call["order"] == "time" and comments_call["textFormat"] == "plainText"
    assert collector.units_used == 100 + 1 + 100  # two searches, one comments page


def test_no_brand_hint_when_title_has_two_operators():
    client = FakeYouTube([{"items": [search_item("v1", "Orange vs Digi: care e mai bun")]}, {"items": []}],
                         {"v1": {"items": [thread("c1", "Digi are preturi bune", "2026-11-01T10:00:00Z")]}})
    _, mentions = run(client)
    assert mentions[0].brand_hint is None


def test_old_comments_stop_paging_and_are_dropped():
    client = FakeYouTube(
        [{"items": [search_item("v1", "Digi mobil")]}, {"items": []}],
        {"v1": [{"items": [thread("new", "Comentariu recent", "2026-11-01T10:00:00Z"),
                           thread("old", "Comentariu vechi", "2025-01-01T10:00:00Z")],
                 "nextPageToken": "T2"}]},
    )
    _, mentions = run(client)
    assert [m.external_id for m in mentions] == ["new"]
    assert sum("videoId" in c for c in client.calls) == 1  # did not ask for page 2


def test_comment_paging_is_capped():
    page = {"items": [thread("a", "text", "2026-11-01T10:00:00Z")], "nextPageToken": "more"}
    client = FakeYouTube([{"items": [search_item("v1", "t")]}, {"items": []}], {"v1": [dict(page), dict(page), dict(page)]})
    run(client)
    assert sum("videoId" in c for c in client.calls) == 2  # max_comment_pages_per_video


def test_disabled_comments_skip_only_that_video():
    client = FakeYouTube(
        [{"items": [search_item("v1", "a"), search_item("v2", "b")]}, {"items": []}],
        {"v1": http_error(403, "commentsDisabled"), "v2": {"items": [thread("ok", "text", "2026-11-01T10:00:00Z")]}},
    )
    _, mentions = run(client)
    assert [m.external_id for m in mentions] == ["ok"]


def test_quota_exceeded_stops_cleanly_and_keeps_what_was_collected():
    client = FakeYouTube(
        [{"items": [search_item("v1", "a")]}, http_error(403, "quotaExceeded")],
        {"v1": {"items": [thread("ok", "text", "2026-11-01T10:00:00Z")]}},
    )
    _, mentions = run(client)
    assert [m.external_id for m in mentions] == ["ok"]


def test_local_quota_budget_limits_searches():
    client = FakeYouTube([{"items": []}] * 5, {})
    collector, _ = run(client, queries=["a", "b", "c", "d", "e"], daily_quota_units=300, quota_reserve_units=0)
    assert collector.units_used == 300 and sum("q" in c for c in client.calls) == 3


def test_failed_search_does_not_stop_other_queries():
    client = FakeYouTube([http_error(500, "backendError"), {"items": [search_item("v1", "x")]}],
                         {"v1": {"items": [thread("ok", "text", "2026-11-01T10:00:00Z")]}})
    _, mentions = run(client)
    assert [m.external_id for m in mentions] == ["ok"]


def test_limit_and_duplicate_videos():
    items = [thread(f"c{i}", "text", "2026-11-01T10:00:00Z") for i in range(5)]
    client = FakeYouTube([{"items": [search_item("v1", "x")]}, {"items": [search_item("v1", "x")]}], {"v1": {"items": items}})
    _, mentions = run(client, limit=3)
    assert len(mentions) == 3


def test_build_without_key_raises_a_clear_error(monkeypatch):
    from settings import settings

    monkeypatch.setattr(settings, "youtube_api_key", None)
    with pytest.raises(CollectorUnavailable, match="YOUTUBE_API_KEY is not set"):
        yt.build({})


# Found on the first live run (2026-12-09): "yoxo orange" returned Orange Morocco videos with Arabic comments,
# and replies start with the @handle of the person they answer.
def test_videos_titled_in_a_non_latin_script_are_skipped_without_reading_their_comments():
    arabic = "\u0643\u064a\u0641\u0627\u0634 Yoxo"
    client = FakeYouTube(
        [{"items": [search_item("vAR", arabic), search_item("vRO", "Oferta Orange &quot;PrePay&quot;")]}, {"items": []}],
        {"vRO": {"items": [thread("c1", "Orange are semnal bun la mine", "2026-11-01T10:00:00Z")]}},
    )
    _, mentions = run(client)
    assert [m.external_id for m in mentions] == ["c1"]
    assert mentions[0].parent_title == 'Oferta Orange "PrePay"'  # search titles arrive HTML-escaped
    assert not any(call.get("videoId") == "vAR" for call in client.calls)
    assert yt.is_foreign_title(arabic) and not yt.is_foreign_title("Orange TVC Xmas 2026")


def test_leading_reply_handles_are_removed_from_the_text():
    zw = "\u200b"
    assert yt.clean_comment_text(zw + "@SomeUser26 la mine merge bine") == "la mine merge bine"
    assert yt.clean_comment_text("@a.b-c @second salut") == "salut"
    assert yt.clean_comment_text("@user5235Eu nordul tarii") == "nordul tarii"  # glued handle: the first word goes too
    # personal data in the middle of a comment is masked, as for Facebook and Instagram (found in the snapshot check)
    assert yt.clean_comment_text("scrieti la contact@exemplu.ro") == "scrieti la [email]"
    assert yt.clean_comment_text("cum zice @RealHandle77, Digi e ok") == "cum zice @utilizator, Digi e ok"
    assert yt.clean_comment_text("sunati la 0722 123 456") == "sunati la [telefon]"
    assert yt.clean_comment_text("intrebati la @orangeromania") == "intrebati la @orangeromania"
    client = FakeYouTube(
        [{"items": [search_item("v1", "Digi mobil pareri")]}, {"items": []}],
        {"v1": {"items": [thread("c1", "Digi merge bine", "2026-11-01T10:00:00Z",
                                 replies=[("c1.r1", zw + "@RealHandle77 la mine Digi nu are semnal", "2026-11-02T10:00:00Z"),
                                          ("c1.r2", "@OnlyHandle", "2026-11-02T11:00:00Z")])]}},
    )
    _, mentions = run(client)
    assert [m.text for m in mentions] == ["Digi merge bine", "la mine Digi nu are semnal"]  # a bare handle is dropped
