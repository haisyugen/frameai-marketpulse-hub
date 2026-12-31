#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
프레임AI × 마켓펄스 × 슈겐 AI(네이버) 통합 허브 v2 자동 동기화 스크립트
- 표준 라이브러리만 사용 (외부 패키지 불필요)
- 3개 블로그 피드 수집:
  1) 프레임AI Blogger (syugen-ai.blogspot.com) — JSON 피드 전체 페이지네이션 + Atom 폴백
  2) 마켓펄스 Blogger (marketpulse-kr.blogspot.com) — JSON 피드 전체 페이지네이션 + Atom 폴백
  3) 슈겐 AI 네이버 블로그 (blog.naver.com/syugen) — 공식 RSS (rss.blog.naver.com/syugen.xml)
- 오류 격리: 특정 블로그 피드 수집 실패 시 기존 posts.json의 해당 소스 글을 보존
- 원자적 파일 쓰기 (임시 파일 기록 후 os.replace)
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import html as html_lib
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

KST = dt.timezone(dt.timedelta(hours=9))

USER_AGENT = (
    "Mozilla/5.0 (compatible; SyugenUnifiedHubBot/2.0; "
    "+https://syugen-ai.blogspot.com)"
)

SOURCES_CONFIG: Dict[str, Dict[str, Any]] = {
    "frameai": {
        "key": "frameai",
        "name": "프레임AI",
        "short_name": "프레임AI",
        "platform": "blogger",
        "channel_group": "ai",
        "blog_url": "https://syugen-ai.blogspot.com",
        "feed_json_base": "https://syugen-ai.blogspot.com/feeds/posts/default",
        "feed_atom_url": "https://syugen-ai.blogspot.com/feeds/posts/default?max-results=150",
        "default_author": "슈겐Lab",
    },
    "marketpulse": {
        "key": "marketpulse",
        "name": "마켓펄스",
        "short_name": "마켓펄스",
        "platform": "blogger",
        "channel_group": "market",
        "blog_url": "https://marketpulse-kr.blogspot.com",
        "feed_json_base": "https://marketpulse-kr.blogspot.com/feeds/posts/default",
        "feed_atom_url": "https://marketpulse-kr.blogspot.com/feeds/posts/default?max-results=150",
        "default_author": "슈겐Lab",
    },
    "naver_syugen": {
        "key": "naver_syugen",
        "name": "슈겐 AI (네이버)",
        "short_name": "네이버 슈겐AI",
        "platform": "naver_rss",
        "channel_group": "ai",
        "blog_url": "https://blog.naver.com/syugen",
        "rss_url": "https://rss.blog.naver.com/syugen.xml",
        "default_author": "슈겐 AI",
    },
}

SITE_INFO: Dict[str, Any] = {
    "name": "프레임AI × 마켓펄스 통합 허브",
    "version": "v2",
    "subtitle": "AI 뉴스·실전 워크플로우(프레임AI·네이버 슈겐 AI)와 미국·국내 증시 브리핑(마켓펄스)을 한 화면에서 읽고 영상까지 바로 보는 통합 아카이브.",
    "blogs": [
        {
            "key": "frameai",
            "name": "프레임AI",
            "platform": "Blogger",
            "url": "https://syugen-ai.blogspot.com",
            "desc": "AI 뉴스·에이전트·로컬 AI·ComfyUI 아카이브",
        },
        {
            "key": "marketpulse",
            "name": "마켓펄스",
            "platform": "Blogger",
            "url": "https://marketpulse-kr.blogspot.com",
            "desc": "미국·국내 증시 데일리 & 주간 브리핑",
        },
        {
            "key": "naver_syugen",
            "name": "슈겐 AI",
            "platform": "Naver Blog",
            "url": "https://blog.naver.com/syugen",
            "desc": "네이버 슈겐 AI 블로그 연동 피드",
        },
    ],
    "channels": {
        "frameai_youtube": "https://www.youtube.com/@frame_ai_kr",
        "marketpulse_youtube": "https://www.youtube.com/@Marketpulse-1851",
        "marketpulse_tiktok": "https://www.tiktok.com/@syugen18",
        "ebook_upaper": "https://syugen.upaper.kr/content/1229951",
    },
}

# Mojibake sequences (UTF-8 bytes mistakenly decoded as Latin-1/Windows-1252)
MOJIBAKE_PATTERN = re.compile(r"(?:[\xc2-\xf4][\x80-\xbf]{1,3})+")

YOUTUBE_PATTERNS = [
    re.compile(r"https?://(?:www\.|m\.)?youtube\.com/shorts/([A-Za-z0-9_-]{11})"),
    re.compile(r"https?://(?:www\.|m\.)?youtube\.com/watch\?[^\"'\s<>]*v=([A-Za-z0-9_-]{11})"),
    re.compile(r"https?://youtu\.be/([A-Za-z0-9_-]{11})"),
    re.compile(r"https?://(?:www\.)?youtube(?:-nocookie)?\.com/embed/([A-Za-z0-9_-]{11})"),
]

GOOGLE_REDIRECT_RE = re.compile(
    r"https?://www\.google\.com/url\?([^\"'\s<>]+)"
)
IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
ATTR_SRC_RE = re.compile(r"""\bsrc\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s>]+))""", re.IGNORECASE)
ATTR_ALT_RE = re.compile(r"""\balt\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
HASHTAG_RE = re.compile(r"#([0-9A-Za-z가-힣_]{1,30})")
TAG_STRIP_RE = re.compile(r"<[^>]+>")
SCRIPT_STYLE_RE = re.compile(r"<(?:script|style|iframe)\b[^>]*>.*?</(?:script|style|iframe)>", re.IGNORECASE | re.DOTALL)


def default_http_fetch(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, application/xml, text/xml, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fix_utf8_mojibake(text: str) -> str:
    """Fix common UTF-8-as-Latin-1 mojibake (e.g. 'ð\\x9f\\x94\\x94' -> '🔔') safely."""
    if not text:
        return text

    def _replace(match: re.Match) -> str:
        chunk = match.group(0)
        try:
            fixed = chunk.encode("latin-1").decode("utf-8")
            return fixed
        except (UnicodeEncodeError, UnicodeDecodeError):
            return chunk

    return MOJIBAKE_PATTERN.sub(_replace, text)


def unwrap_google_redirects(html_text: str) -> str:
    """Unwrap Gmail/Google redirect links (https://www.google.com/url?q=...) into direct URLs."""
    if not html_text or "www.google.com/url?" not in html_text:
        return html_text

    def _unwrap(match: re.Match) -> str:
        raw_qs = html_lib.unescape(match.group(1))
        parsed = urllib.parse.parse_qs(raw_qs)
        target = parsed.get("q", [None])[0] or parsed.get("url", [None])[0]
        if target and target.startswith(("http://", "https://")):
            return html_lib.escape(target, quote=True)
        return match.group(0)

    return GOOGLE_REDIRECT_RE.sub(_unwrap, html_text)


def sanitize_content_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    cleaned = fix_utf8_mojibake(raw_html)
    cleaned = unwrap_google_redirects(cleaned)
    # Remove unsafe <script> tags if any ever appear in feeds
    cleaned = re.sub(r"<script\b[^>]*>.*?</script>", "", cleaned, flags=re.IGNORECASE | re.DOTALL)
    return cleaned.strip()


def html_to_plain_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    no_blocks = SCRIPT_STYLE_RE.sub(" ", raw_html)
    no_tags = TAG_STRIP_RE.sub(" ", no_blocks)
    unescaped = html_lib.unescape(no_tags)
    unescaped = fix_utf8_mojibake(unescaped)
    return re.sub(r"\s+", " ", unescaped).strip()


def build_summary(plain_text: str, max_len: int = 210) -> str:
    if not plain_text:
        return ""
    if len(plain_text) <= max_len:
        return plain_text
    cut = plain_text[:max_len].rsplit(" ", 1)[0]
    if len(cut) < max_len * 0.6:
        cut = plain_text[:max_len]
    return cut.rstrip(".,;:·- ") + "…"


def estimate_reading_minutes(plain_text: str) -> int:
    if not plain_text:
        return 1
    chars = len(re.sub(r"\s+", "", plain_text))
    return max(1, round(chars / 420))


def extract_images_and_first_alt(html_text: str) -> Tuple[List[str], Optional[str]]:
    images: List[str] = []
    seen = set()
    first_alt: Optional[str] = None
    for match in IMG_TAG_RE.finditer(html_text or ""):
        tag = match.group(0)
        src_m = ATTR_SRC_RE.search(tag)
        if not src_m:
            continue
        src = html_lib.unescape(src_m.group(1) or src_m.group(2) or src_m.group(3) or "").strip()
        if not src or src.startswith("data:"):
            continue
        if src.startswith("//"):
            src = "https:" + src
        # Skip tiny tracking pixels
        if "blogger.googleusercontent.com/tracker" in src or "feeds.feedburner.com" in src:
            continue
        if src not in seen:
            seen.add(src)
            images.append(src)
        if first_alt is None:
            alt_m = ATTR_ALT_RE.search(tag)
            if alt_m:
                alt_val = html_lib.unescape((alt_m.group(1) or alt_m.group(2) or "")).strip()
                if alt_val and len(alt_val) >= 4:
                    first_alt = alt_val
    return images, first_alt


def upgrade_thumbnail(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    if "lh3.googleusercontent.com/d/" in url and "=" not in url.split("/")[-1]:
        return url + "=s1000"
    return url


def extract_youtube_id(text: str) -> Optional[str]:
    if not text:
        return None
    unescaped = urllib.parse.unquote(html_lib.unescape(text))
    for pat in YOUTUBE_PATTERNS:
        m = pat.search(unescaped)
        if m:
            return m.group(1)
    return None


def extract_hashtags(title: str) -> List[str]:
    tags: List[str] = []
    for m in HASHTAG_RE.finditer(title or ""):
        tag = m.group(1).strip()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def parse_iso_to_kst(raw_ts: str) -> Tuple[str, str]:
    """Parse ISO-8601 or RFC-2822 date string into (KST ISO string, YYYY-MM-DD)."""
    if not raw_ts:
        now = dt.datetime.now(KST)
        return now.isoformat(timespec="seconds"), now.strftime("%Y-%m-%d")
    raw_ts = raw_ts.strip()
    # Try ISO-8601 first
    try:
        iso_norm = raw_ts.replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(iso_norm)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=KST)
        kst_dt = parsed.astimezone(KST)
        return kst_dt.isoformat(timespec="seconds"), kst_dt.strftime("%Y-%m-%d")
    except ValueError:
        pass
    # Try RFC-2822 (RSS pubDate)
    try:
        parsed = email.utils.parsedate_to_datetime(raw_ts)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=KST)
        kst_dt = parsed.astimezone(KST)
        return kst_dt.isoformat(timespec="seconds"), kst_dt.strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        pass
    now = dt.datetime.now(KST)
    return now.isoformat(timespec="seconds"), now.strftime("%Y-%m-%d")


def classify_frameai_category(title: str, labels: List[str], plain: str) -> str:
    label_set = {lb.lower() for lb in labels}
    hay = f"{title} {' '.join(labels)}".lower()
    if any(k in hay for k in ["영상", "오디오", "음성", "비디오", "wan2", "sora", "veo", "kling", "seedance", "voxtral", "suno", "음악"]):
        if "ai뉴스" not in label_set or any(k in label_set for k in ["ai영상제작", "영상생성", "ai음성"]):
            return "AI 영상·오디오"
    if any(k in hay for k in ["comfyui", "로컬ai", "로컬 ai", "8gb", "그래픽카드", "vram", "이미지생성", "qwen-image", "flux", "sdxl", "스테이블"]):
        if "ai뉴스" not in label_set or any(k in label_set for k in ["로컬ai", "comfyui", "8gb그래픽카드", "ai이미지생성"]):
            return "로컬 AI·이미지"
    if any(k in hay for k in ["에이전트", "mcp", "코딩", "claude code", "skydive", "webmcp", "개발", "api", "자동화", "antigravity"]):
        if "ai뉴스" not in label_set or any(k in label_set for k in ["ai에이전트", "mcp", "claudecode"]):
            return "에이전트·개발"
    if "ai뉴스" in label_set or "뉴스" in hay:
        return "AI 뉴스"
    if any(k in plain.lower() for k in ["comfyui", "8gb", "로컬"]):
        return "로컬 AI·이미지"
    return "AI 뉴스"


def classify_marketpulse_category(title: str, labels: List[str], plain: str) -> str:
    clean_labels = [lb for lb in labels if lb and lb != "슈겐Lab"]
    if clean_labels:
        return clean_labels[0]
    t = (title or "").lower()
    if "주간" in t or "다음 주" in t or "주간편" in plain[:160]:
        return "주간 브리핑"
    if "코스피 마감" in t or "오후편" in plain[:160] or "코스피마감" in t:
        return "코스피 마감"
    if "코스피 전망" in t or "장전" in t or "아침편" in plain[:160]:
        return "장전·코스피 전망"
    if "미국장" in t or "나스닥" in t or "프리뷰" in t or "s&p" in t:
        return "미국장 프리뷰"
    if any(k in t for k in ["반도체", "하이닉스", "엔비디아", "삼성전자", "마이크론", "ai"]):
        return "반도체·AI"
    if any(k in t for k in ["금리", "환율", "연준", "fomc", "물가", "cpi", "ppi"]):
        return "거시·금리·환율"
    if any(k in t for k in ["유가", "원자재", "에너지", "금값", "브렌트", "wti"]):
        return "에너지·원자재"
    return "마켓 브리핑"


def classify_naver_category(title: str, categories: List[str], plain: str) -> str:
    clean_cats = [c for c in categories if c and c not in ("전체", "미분류")]
    if clean_cats:
        return clean_cats[0]
    hay = f"{title} {plain[:300]}".lower()
    if any(k in hay for k in ["코스피", "증시", "주식", "나스닥", "금리", "환율"]):
        return "증시·경제"
    return classify_frameai_category(title, categories, plain)


def _extract_blogger_post_id(raw_id: str, url: str) -> str:
    m = re.search(r"post-(\d+)", raw_id or "")
    if m:
        return m.group(1)
    if raw_id:
        return re.sub(r"[^A-Za-z0-9_-]", "", raw_id)[-24:]
    return re.sub(r"[^A-Za-z0-9_-]", "", url)[-24:]


def normalize_blogger_entry(entry: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    raw_id = entry.get("id", {}).get("$t", "")
    url = cfg["blog_url"]
    for link in entry.get("link", []):
        if link.get("rel") == "alternate" and link.get("href"):
            url = link["href"]
            break

    post_id = _extract_blogger_post_id(raw_id, url)
    raw_title = fix_utf8_mojibake((entry.get("title", {}).get("$t") or "").strip())
    raw_content = (
        entry.get("content", {}).get("$t")
        or entry.get("summary", {}).get("$t")
        or ""
    )
    content_html = sanitize_content_html(raw_content)
    plain = html_to_plain_text(content_html)
    images, first_alt = extract_images_and_first_alt(content_html)

    title_inferred = False
    title = raw_title
    if not title:
        if first_alt:
            title = first_alt
            title_inferred = True
        else:
            title = build_summary(plain, 64) or "(제목 없음)"
            title_inferred = True

    labels = [
        c.get("term", "").strip()
        for c in entry.get("category", [])
        if c.get("term", "").strip()
    ]
    tags = extract_hashtags(title)

    published_iso, date_str = parse_iso_to_kst(entry.get("published", {}).get("$t", ""))
    updated_iso, _ = parse_iso_to_kst(entry.get("updated", {}).get("$t", "") or published_iso)

    author = cfg["default_author"]
    authors = entry.get("author") or []
    if authors and isinstance(authors, list):
        name = (authors[0].get("name", {}).get("$t") or "").strip()
        if name:
            author = name

    yt_id = extract_youtube_id(content_html) or extract_youtube_id(url)
    yt_url = f"https://youtu.be/{yt_id}" if yt_id else None
    yt_thumb = f"https://i.ytimg.com/vi/{yt_id}/hqdefault.jpg" if yt_id else None

    thumbnail = upgrade_thumbnail(images[0]) if images else None
    if not thumbnail:
        media_thumb = entry.get("media$thumbnail", {}).get("url")
        if media_thumb and "ytimg.com" not in media_thumb:
            thumbnail = media_thumb

    if cfg["key"] == "frameai":
        category = classify_frameai_category(title, labels, plain)
    else:
        category = classify_marketpulse_category(title, labels, plain)

    uid = f"{cfg['key']}:{post_id}"
    return {
        "uid": uid,
        "id": post_id,
        "source": cfg["key"],
        "source_name": cfg["name"],
        "source_short": cfg["short_name"],
        "platform": cfg["platform"],
        "channel_group": cfg["channel_group"],
        "title": title,
        "title_inferred": title_inferred,
        "published": published_iso,
        "updated": updated_iso,
        "date": date_str,
        "labels": labels,
        "tags": tags,
        "category": category,
        "summary": build_summary(plain, 210),
        "url": url,
        "author": author,
        "content_html": content_html,
        "thumbnail": thumbnail,
        "youtube_thumb": yt_thumb,
        "images": images,
        "image_count": len(images),
        "youtube_id": yt_id,
        "youtube_url": yt_url,
        "reading_minutes": estimate_reading_minutes(plain),
        "has_images": len(images) > 0,
        "is_partial_feed": False,
    }


def fetch_blogger_json_paginated(
    cfg: Dict[str, Any],
    fetcher: Callable[[str], bytes],
    page_size: int = 150,
    max_pages: int = 20,
) -> Tuple[List[Dict[str, Any]], int]:
    posts: List[Dict[str, Any]] = []
    start_index = 1
    total_reported = 0

    for _ in range(max_pages):
        url = (
            f"{cfg['feed_json_base']}?alt=json"
            f"&max-results={page_size}&start-index={start_index}"
        )
        raw = fetcher(url)
        data = json.loads(raw.decode("utf-8", errors="replace"))
        feed = data.get("feed", {})
        if not total_reported:
            try:
                total_reported = int(feed.get("openSearch$totalResults", {}).get("$t", 0))
            except (TypeError, ValueError):
                total_reported = 0

        entries = feed.get("entry") or []
        if not entries:
            break

        for entry in entries:
            posts.append(normalize_blogger_entry(entry, cfg))

        if len(entries) < page_size:
            break
        start_index += len(entries)
        if total_reported and start_index > total_reported:
            break

    return posts, (total_reported or len(posts))


def fetch_blogger_atom_fallback(
    cfg: Dict[str, Any],
    fetcher: Callable[[str], bytes],
) -> Tuple[List[Dict[str, Any]], int]:
    raw = fetcher(cfg["feed_atom_url"])
    root = ET.fromstring(raw)
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    posts: List[Dict[str, Any]] = []

    for entry_el in root.findall("atom:entry", ns):
        raw_id = entry_el.findtext("atom:id", default="", namespaces=ns)
        title_text = entry_el.findtext("atom:title", default="", namespaces=ns)
        pub_text = entry_el.findtext("atom:published", default="", namespaces=ns)
        upd_text = entry_el.findtext("atom:updated", default="", namespaces=ns)
        content_text = entry_el.findtext("atom:content", default="", namespaces=ns)
        if not content_text:
            content_text = entry_el.findtext("atom:summary", default="", namespaces=ns)
        author_name = entry_el.findtext("atom:author/atom:name", default="", namespaces=ns)
        links = []
        for l_el in entry_el.findall("atom:link", ns):
            links.append({"rel": l_el.attrib.get("rel", ""), "href": l_el.attrib.get("href", "")})
        cats = []
        for c_el in entry_el.findall("atom:category", ns):
            term = c_el.attrib.get("term", "")
            if term:
                cats.append({"term": term})

        synthetic = {
            "id": {"$t": raw_id},
            "title": {"$t": title_text},
            "published": {"$t": pub_text},
            "updated": {"$t": upd_text},
            "content": {"$t": content_text},
            "author": [{"name": {"$t": author_name}}] if author_name else [],
            "link": links,
            "category": cats,
        }
        posts.append(normalize_blogger_entry(synthetic, cfg))

    return posts, len(posts)


def fetch_naver_rss(
    cfg: Dict[str, Any],
    fetcher: Callable[[str], bytes],
) -> Tuple[List[Dict[str, Any]], int]:
    raw = fetcher(cfg["rss_url"])
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if channel is None:
        return [], 0

    posts: List[Dict[str, Any]] = []
    for item in channel.findall("item"):
        title = fix_utf8_mojibake(html_lib.unescape((item.findtext("title") or "").strip()))
        link = (item.findtext("link") or cfg["blog_url"]).strip()
        guid = (item.findtext("guid") or link).strip()
        pub_raw = (item.findtext("pubDate") or "").strip()
        desc_raw = item.findtext("description") or ""
        author = (item.findtext("author") or cfg["default_author"]).strip() or cfg["default_author"]

        cats = [
            fix_utf8_mojibake((c.text or "").strip())
            for c in item.findall("category")
            if (c.text or "").strip()
        ]

        # Extract numeric Naver logNo when available
        m_logno = re.search(r"/(\d{8,})(?:\?|$)", link) or re.search(r"logNo=(\d+)", link)
        post_id = m_logno.group(1) if m_logno else re.sub(r"[^A-Za-z0-9_-]", "", guid)[-20:]

        # Naver RSS descriptions are sometimes plain text or partial HTML
        has_html_tags = bool(re.search(r"<(?:p|br|div|img|a|h[1-6]|ul|ol|li)\b", desc_raw, re.IGNORECASE))
        if has_html_tags:
            content_html = sanitize_content_html(desc_raw)
        else:
            escaped_lines = [
                f"<p>{html_lib.escape(line.strip())}</p>"
                for line in fix_utf8_mojibake(html_lib.unescape(desc_raw)).splitlines()
                if line.strip()
            ]
            content_html = "\n".join(escaped_lines)

        plain = html_to_plain_text(content_html)
        images, _ = extract_images_and_first_alt(content_html)
        yt_id = extract_youtube_id(desc_raw) or extract_youtube_id(link)
        yt_url = f"https://youtu.be/{yt_id}" if yt_id else None
        yt_thumb = f"https://i.ytimg.com/vi/{yt_id}/hqdefault.jpg" if yt_id else None
        published_iso, date_str = parse_iso_to_kst(pub_raw)
        tags = extract_hashtags(title)
        category = classify_naver_category(title, cats, plain)

        # Naver RSS typically truncates long articles around 200-500 chars
        is_partial = len(plain) < 480 or plain.endswith(("...", "…"))

        uid = f"{cfg['key']}:{post_id}"
        posts.append({
            "uid": uid,
            "id": post_id,
            "source": cfg["key"],
            "source_name": cfg["name"],
            "source_short": cfg["short_name"],
            "platform": cfg["platform"],
            "channel_group": cfg["channel_group"],
            "title": title or "(제목 없음)",
            "title_inferred": False,
            "published": published_iso,
            "updated": published_iso,
            "date": date_str,
            "labels": cats,
            "tags": tags,
            "category": category,
            "summary": build_summary(plain, 210),
            "url": link,
            "author": author,
            "content_html": content_html,
            "thumbnail": images[0] if images else None,
            "youtube_thumb": yt_thumb,
            "images": images,
            "image_count": len(images),
            "youtube_id": yt_id,
            "youtube_url": yt_url,
            "reading_minutes": estimate_reading_minutes(plain),
            "has_images": len(images) > 0,
            "is_partial_feed": is_partial,
        })

    return posts, len(posts)


def load_existing_posts(output_path: Path) -> Dict[str, List[Dict[str, Any]]]:
    by_source: Dict[str, List[Dict[str, Any]]] = {k: [] for k in SOURCES_CONFIG}
    if not output_path.exists():
        return by_source
    try:
        data = json.loads(output_path.read_text(encoding="utf-8"))
        for p in data.get("posts", []):
            src = p.get("source")
            if src in by_source:
                by_source[src].append(p)
    except Exception:
        pass
    return by_source


def deduplicate_and_sort(posts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen_uids = set()
    seen_urls = set()
    unique: List[Dict[str, Any]] = []
    # Sort newest first before dedupe so fresher entry wins
    ordered = sorted(
        posts,
        key=lambda p: (p.get("published") or "", p.get("uid") or ""),
        reverse=True,
    )
    for p in ordered:
        uid = p.get("uid") or f"{p.get('source')}:{p.get('id')}"
        url = (p.get("url") or "").strip().rstrip("/")
        if uid in seen_uids or (url and url in seen_urls):
            continue
        seen_uids.add(uid)
        if url:
            seen_urls.add(url)
        unique.append(p)
    return unique


def build_payload(
    posts: List[Dict[str, Any]],
    sources_status: Dict[str, Dict[str, Any]],
    is_seed_snapshot: bool = False,
) -> Dict[str, Any]:
    source_counts = Counter(p.get("source", "unknown") for p in posts)
    category_counts = Counter(p.get("category", "기타") for p in posts)
    label_counts = Counter()
    for p in posts:
        for lb in p.get("labels", []) or []:
            if lb and lb != "슈겐Lab":
                label_counts[lb] += 1
        for tg in p.get("tags", []) or []:
            if tg and tg != "슈겐Lab":
                label_counts[tg] += 1

    dates = sorted([p.get("date", "") for p in posts if p.get("date")])
    now_iso = dt.datetime.now(KST).isoformat(timespec="seconds")

    meta = {
        "synced_at": now_iso,
        "total_posts": len(posts),
        "source_counts": {k: source_counts.get(k, 0) for k in SOURCES_CONFIG},
        "sources_status": sources_status,
        "oldest_date": dates[0] if dates else None,
        "newest_date": dates[-1] if dates else None,
        "posts_with_images": sum(1 for p in posts if p.get("has_images")),
        "total_inline_images": sum(int(p.get("image_count") or 0) for p in posts),
        "posts_with_youtube": sum(1 for p in posts if p.get("youtube_id")),
        "inferred_title_count": sum(1 for p in posts if p.get("title_inferred")),
        "categories": dict(category_counts.most_common()),
        "top_labels": dict(label_counts.most_common(30)),
        "is_seed_snapshot": is_seed_snapshot,
    }
    return {
        "site": SITE_INFO,
        "meta": meta,
        "posts": posts,
    }


def write_json_atomic(output_path: Path, payload: Dict[str, Any]) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".posts_tmp_", suffix=".json", dir=str(output_path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
        os.replace(tmp_name, output_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def sync_all(
    output_path: Path,
    fetcher: Callable[[str], bytes] = default_http_fetch,
) -> Dict[str, Any]:
    existing_by_source = load_existing_posts(output_path)
    merged_posts: List[Dict[str, Any]] = []
    sources_status: Dict[str, Dict[str, Any]] = {}
    any_success = False

    for key, cfg in SOURCES_CONFIG.items():
        try:
            if cfg["platform"] == "blogger":
                try:
                    fetched, reported = fetch_blogger_json_paginated(cfg, fetcher)
                    method = "blogger_json"
                except Exception:
                    fetched, reported = fetch_blogger_atom_fallback(cfg, fetcher)
                    method = "blogger_atom_fallback"
            elif cfg["platform"] == "naver_rss":
                fetched, reported = fetch_naver_rss(cfg, fetcher)
                method = "naver_rss"
            else:
                raise ValueError(f"Unsupported platform: {cfg['platform']}")

            if fetched:
                merged_posts.extend(fetched)
                any_success = True
                sources_status[key] = {
                    "ok": True,
                    "method": method,
                    "count": len(fetched),
                    "reported": reported,
                    "preserved_fallback": False,
                    "error": None,
                }
            else:
                # Preserve existing if feed unexpectedly returned 0 items
                prev = existing_by_source.get(key, [])
                merged_posts.extend(prev)
                sources_status[key] = {
                    "ok": False,
                    "method": method,
                    "count": len(prev),
                    "reported": 0,
                    "preserved_fallback": True,
                    "error": "Feed returned 0 entries; preserved previous data",
                }
        except Exception as exc:
            prev = existing_by_source.get(key, [])
            merged_posts.extend(prev)
            sources_status[key] = {
                "ok": False,
                "method": cfg["platform"],
                "count": len(prev),
                "reported": len(prev),
                "preserved_fallback": True,
                "error": f"{type(exc).__name__}: {exc}",
            }

    final_posts = deduplicate_and_sort(merged_posts)
    payload = build_payload(final_posts, sources_status, is_seed_snapshot=False)

    if any_success or not output_path.exists():
        write_json_atomic(output_path, payload)

    return payload


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Sync 3 blog feeds into unified posts.json")
    parser.add_argument("--output", default="posts.json", help="Output JSON path (default: posts.json)")
    args = parser.parse_args(argv)

    out_path = Path(args.output)
    payload = sync_all(out_path)
    meta = payload["meta"]
    print(f"[Unified Sync] Total posts: {meta['total_posts']} (synced_at={meta['synced_at']})")
    for k, st in meta["sources_status"].items():
        status_str = "OK" if st["ok"] else f"PRESERVED ({st['error']})"
        print(f"  - {k}: {st['count']} posts [{status_str}]")

    # Fail only if all 3 sources failed and there are 0 posts
    if meta["total_posts"] == 0 and not any(s["ok"] for s in meta["sources_status"].values()):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
