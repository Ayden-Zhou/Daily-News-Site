#!/usr/bin/env python3
"""Render Longform Daily from normalized archive and content JSON."""

from __future__ import annotations

import argparse
import html
import json
import math
import shutil
from datetime import date, datetime
from pathlib import Path
from typing import Any

from common import load_json, load_sources, write_json_atomic
from content_model import legacy_translated_to_content, validate_content_document
from rich_text import parse_rich_text

FRONTEND_ROOT = Path(__file__).resolve().parent
REPOSITORY_ROOT = FRONTEND_ROOT.parent
DEFAULT_SITE = REPOSITORY_ROOT / "docs"
STYLE_SOURCE = FRONTEND_ROOT / "assets" / "site.css"
SCRIPT_SOURCE = FRONTEND_ROOT / "assets" / "site.js"
KATEX_SOURCE = FRONTEND_ROOT / "assets" / "vendor" / "katex"
STYLE_VERSION = "20260727-editorial-ui"
DETAIL_MARKER = ".generated-by-ai-news-daily"
LEGACY_DETAIL_MARKER = ".generated-by-build-podcast-daily"


def escape(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _render_rich_text(value: Any) -> str:
    rendered: list[str] = []
    for segment in parse_rich_text(str(value or "")):
        if segment["type"] == "text":
            rendered.append(escape(segment["text"]))
            continue
        display = bool(segment["display"])
        display_value = "true" if display else "false"
        css_class = "math-display" if display else "math-inline"
        rendered.append(
            f'<span class="{css_class}" data-math '
            f'data-display="{display_value}">'
            f'{escape(segment["latex"])}</span>'
        )
    return "".join(rendered)


def pretty_date(value: str) -> str:
    return date.fromisoformat(value).strftime("%B %-d, %Y")


def short_date(value: str) -> str:
    return date.fromisoformat(value).strftime("%b %-d")


def page_shell(
    *,
    title: str,
    description: str,
    body: str,
    asset_prefix: str,
    home_href: str,
    archive_href: str,
    html_lang: str = "en",
) -> str:
    return f"""<!doctype html>
<html lang="{escape(html_lang)}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="{escape(description)}">
  <title>{escape(title)} · Longform Daily</title>
  <link rel="stylesheet" href="{escape(asset_prefix)}assets/site.css?v={STYLE_VERSION}">
  <link rel="stylesheet" href="{escape(asset_prefix)}assets/vendor/katex/katex.min.css">
  <script defer src="{escape(asset_prefix)}assets/vendor/katex/katex.min.js"></script>
  <script defer src="{escape(asset_prefix)}assets/site.js?v={STYLE_VERSION}"></script>
</head>
<body>
  <a class="skip-link" href="#main">Skip to content</a>
  <header class="site-header">
    <a class="wordmark" href="{escape(home_href)}" aria-label="Longform Daily home">
      <span class="wordmark-mark" aria-hidden="true">L</span>
      <span>Longform Daily</span>
    </a>
    <nav class="site-nav" aria-label="Primary navigation">
      <a href="{escape(home_href)}">Today</a>
      <a href="{escape(archive_href)}">Archive</a>
    </nav>
  </header>
  <main id="main">{body}</main>
  <footer class="site-footer">
    <p>Longform Daily · Notes filed by publication date.</p>
  </footer>
</body>
</html>
"""


def source_pill(item: dict[str, Any]) -> str:
    source_id = escape(item.get("source_id"))
    return (
        f'<span class="source-pill source-{source_id}">'
        f'<span class="source-dot" aria-hidden="true"></span>'
        f"{escape(item.get('source_name'))}</span>"
    )


def item_detail_slug(item: dict[str, Any]) -> str:
    status = item.get("content_status") or item.get("transcript_status")
    if status != "ready":
        return ""
    return str(item.get("detail_slug") or "").strip()


def card_summary(item: dict[str, Any]) -> str:
    abstract = item.get("abstract_zh")
    if isinstance(abstract, list):
        text = " ".join(str(paragraph).strip() for paragraph in abstract[:2] if paragraph)
    else:
        text = str(item.get("summary") or "")
    if len(text) > 520:
        text = text[:517].rstrip() + "…"
    return text or "打开原文阅读。"


def item_article(
    item: dict[str, Any],
    *,
    featured: bool = False,
    detail_href: str = "",
) -> str:
    summary = escape(card_summary(item))
    duration = escape(item.get("duration"))
    kind_labels = {
        "article": "文章",
        "podcast": "播客",
        "video": "视频",
        "conversation": "对话",
    }
    raw_kind = str(item.get("kind") or "").lower()
    kind = escape(kind_labels.get(raw_kind, "长文"))
    meta = f"{kind}{f' · {duration}' if duration else ''}"
    article_class = "story story-featured" if featured else "story"
    local_detail = bool(detail_href and item_detail_slug(item))
    title_href = detail_href if local_detail else str(item.get("url") or "")
    title_target = "" if local_detail else ' target="_blank" rel="noreferrer"'
    if local_detail:
        links = f"""
        <div class="story-actions">
          <a class="read-link" href="{escape(detail_href)}">阅读中文全文 <span aria-hidden="true">→</span></a>
          <a class="original-link" href="{escape(item.get('url'))}" target="_blank" rel="noreferrer">官方原文 ↗</a>
        </div>
        """
    else:
        links = f"""
        <a class="read-link" href="{escape(item.get('url'))}" target="_blank" rel="noreferrer">
          查看原文 <span aria-hidden="true">↗</span>
        </a>
        """
    return f"""
    <article class="{article_class}">
      <div class="story-meta">
        {source_pill(item)}
        <span>{meta}</span>
      </div>
      <h2><a href="{escape(title_href)}"{title_target}>{escape(item.get('title'))}</a></h2>
      <p lang="zh-CN">{summary}</p>
      {links}
    </article>
    """


def render_home(
    selected_date: str,
    items: list[dict[str, Any]],
    archive_days: int,
    source_count: int,
) -> str:
    if items:
        content = "".join(
            item_article(
                item,
                featured=index == 0,
                detail_href=(
                    f"archive/{selected_date}/{item_detail_slug(item)}/"
                    if item_detail_slug(item)
                    else ""
                ),
            )
            for index, item in enumerate(items)
        )
        piece_word = "piece" if len(items) == 1 else "pieces"
        hero_title = "Today’s AI<br><em>longform.</em>"
        lead = f"{len(items)} new long-form {piece_word}, selected for a slower read."
        stories = f'<section class="story-grid" aria-label="Today’s notes">{content}</section>'
    else:
        hero_title = "Nothing new today.<br><em>Stay curious.</em>"
        lead = "A quiet day. The archive is still open."
        stories = """
        <section class="empty-note" aria-label="No new notes today">
          <span class="empty-orbit" aria-hidden="true"></span>
          <p>Past pieces are always close at hand.</p>
          <a class="button-dark" href="archive/">Browse the archive <span aria-hidden="true">→</span></a>
        </section>
        """
    body = f"""
    <section class="home-hero">
      <div class="hero-copy">
        <p class="eyebrow">Longform Daily · {escape(pretty_date(selected_date))}</p>
        <h1>{hero_title}</h1>
        <p class="hero-lead">{escape(lead)}</p>
      </div>
      <aside class="edition-card" aria-label="Edition details">
        <span class="edition-number">{date.fromisoformat(selected_date).strftime('%j')}</span>
        <div>
          <p>Edition</p>
          <strong>{escape(selected_date)}</strong>
        </div>
        <dl>
          <div><dt>Today</dt><dd>{len(items):02d}</dd></div>
          <div><dt>Archive</dt><dd>{archive_days:02d}</dd></div>
          <div><dt>Sources</dt><dd>{source_count:02d}</dd></div>
        </dl>
      </aside>
    </section>
    {stories}
    """
    return page_shell(
        title=pretty_date(selected_date),
        description=f"Longform Daily notes for {pretty_date(selected_date)}.",
        body=body,
        asset_prefix="",
        home_href="./",
        archive_href="archive/",
        html_lang="zh-CN",
    )


def render_archive(
    archives: list[tuple[str, list[dict[str, Any]]]], sources: list[dict[str, str]]
) -> str:
    day_rows: list[str] = []
    for day, items in archives:
        titles = "".join(
            f"""
            <li>
              {source_pill(item)}
              <a href="{escape(day)}/{escape(item_detail_slug(item)) + '/' if item_detail_slug(item) else ''}">{escape(item.get('title'))}</a>
            </li>
            """
            for item in items
        )
        piece_word = "piece" if len(items) == 1 else "pieces"
        day_rows.append(
            f"""
            <section class="archive-day">
              <div class="archive-date">
                <span>{escape(short_date(day))}</span>
                <small>{escape(day[:4])}</small>
              </div>
              <div class="archive-day-body">
                <div class="archive-day-heading">
                  <h2><a href="{escape(day)}/">{len(items)} {piece_word}</a></h2>
                  <a class="round-link" href="{escape(day)}/" aria-label="Open {escape(day)}">→</a>
                </div>
                <ul>{titles}</ul>
              </div>
            </section>
            """
        )
    source_rows = "".join(
        f"""
        <tr>
          <td><span class="source-dot table-dot" style="--source-color:{escape(row['accent'])}"></span>{escape(row['display_name'])}</td>
          <td class="source-description">{escape(row.get('description') or '长篇内容与更新')}</td>
          <td><a href="{escape(row['homepage'])}" target="_blank" rel="noreferrer">Visit ↗</a></td>
        </tr>
        """
        for row in sources
        if row.get("enabled", "").lower() == "true"
    )
    archive_content = "".join(day_rows) or '<p class="archive-empty">No archived notes yet.</p>'
    body = f"""
    <section class="archive-hero">
      <p class="eyebrow">Archive</p>
      <h1>Every update,<br><em>kept by day.</em></h1>
      <p>Essays, conversations, and research notes, arranged by their original publication date.</p>
    </section>
    <div class="archive-layout">
      <div class="archive-list">{archive_content}</div>
    </div>
    <section class="sources-section" id="sources">
      <div>
        <p class="eyebrow">Sources</p>
        <h2>Sources we follow.</h2>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Source</th><th>Focus</th><th>Website</th></tr></thead>
          <tbody>{source_rows}</tbody>
        </table>
      </div>
    </section>
    """
    return page_shell(
        title="Archive",
        description="The Longform Daily archive, arranged by publication date.",
        body=body,
        asset_prefix="../",
        home_href="../",
        archive_href="./",
        html_lang="zh-CN",
    )


def render_day(day: str, items: list[dict[str, Any]]) -> str:
    content = "".join(
        item_article(
            item,
            featured=index == 0,
            detail_href=f"{item_detail_slug(item)}/" if item_detail_slug(item) else "",
        )
        for index, item in enumerate(items)
    )
    body = f"""
    <section class="day-hero">
      <a class="back-link" href="../">← Back to archive</a>
      <p class="eyebrow">Daily edition</p>
      <h1>{escape(pretty_date(day))}</h1>
      <div class="day-rule">
        <span>{len(items):02d}</span>
        <p>{len(items)} {'long-form piece' if len(items) == 1 else 'long-form pieces'} from this day.</p>
      </div>
    </section>
    <section class="story-grid day-stories" aria-label="Notes from this day">{content}</section>
    """
    return page_shell(
        title=pretty_date(day),
        description=f"Longform Daily notes from {pretty_date(day)}.",
        body=body,
        asset_prefix="../../",
        home_href="../../",
        archive_href="../",
        html_lang="zh-CN",
    )


def _anchor_html(anchor: Any) -> str:
    if not isinstance(anchor, dict):
        return ""
    value = str(anchor.get("value") or "")
    url = str(anchor.get("url") or "")
    if value and url:
        return (
            f'<a href="{escape(url)}" target="_blank" '
            f'rel="noreferrer">{escape(value)} ↗</a>'
        )
    if value:
        return f"<span>{escape(value)}</span>"
    return ""


def _render_media_block(
    block: dict[str, Any],
    *,
    asset_prefix: str,
) -> str:
    media_items = list(block.get("items") or [])
    rendered_items: list[str] = []
    for media_item in media_items:
        source_url = str(media_item.get("source_url") or "")
        asset_path = str(media_item.get("asset_path") or "")
        path_parts = asset_path.split("/")
        local_asset = (
            media_item.get("asset_status") == "ready"
            and asset_path.startswith("data/media/")
            and ".." not in path_parts
        )
        if local_asset:
            dimensions = ""
            width = media_item.get("width")
            height = media_item.get("height")
            if isinstance(width, int) and width > 0:
                dimensions += f' width="{width}"'
            if isinstance(height, int) and height > 0:
                dimensions += f' height="{height}"'
            image = (
                f'<img src="{escape(asset_prefix + asset_path)}" '
                f'alt="{escape(media_item.get("alt"))}" loading="lazy" '
                f'decoding="async"{dimensions}>'
            )
            if source_url:
                image = (
                    f'<a href="{escape(source_url)}" target="_blank" rel="noreferrer" '
                    f'aria-label="打开原图">{image}</a>'
                )
            rendered_items.append(f'<div class="content-media-item">{image}</div>')
        else:
            original_link = (
                f'<a href="{escape(source_url)}" target="_blank" rel="noreferrer">'
                "查看原图 ↗</a>"
                if source_url
                else ""
            )
            rendered_items.append(
                '<div class="content-media-item media-missing">'
                f"<span>图片暂不可用</span>{original_link}</div>"
            )
    if not rendered_items:
        return ""
    gallery_class = " content-gallery" if len(rendered_items) > 1 else ""
    caption = str(block.get("caption") or "").strip()
    figcaption = (
        f"<figcaption>{_render_rich_text(caption)}</figcaption>"
        if caption
        else ""
    )
    return (
        '<figure class="content-media">'
        f'<div class="content-media-grid{gallery_class}">{"".join(rendered_items)}</div>'
        f"{figcaption}</figure>"
    )


def _render_prose_blocks(
    blocks: list[dict[str, Any]],
    *,
    asset_prefix: str,
) -> str:
    rendered: list[str] = []
    list_items: list[str] = []
    ordered: bool | None = None

    def flush_list() -> None:
        nonlocal list_items, ordered
        if not list_items:
            return
        tag = "ol" if ordered else "ul"
        rendered.append(
            f'<{tag} class="content-list">{"".join(list_items)}</{tag}>'
        )
        list_items = []
        ordered = None

    for block in blocks:
        block_type = str(block.get("type") or "paragraph")
        raw_text = str(block.get("text") or "")
        text = _render_rich_text(raw_text)
        if block_type == "list_item":
            is_ordered = bool(block.get("ordered"))
            if list_items and ordered != is_ordered:
                flush_list()
            ordered = is_ordered
            list_items.append(f"<li>{text}</li>")
            continue
        flush_list()
        if block_type == "media":
            rendered.append(_render_media_block(block, asset_prefix=asset_prefix))
        elif block_type == "quote":
            rendered.append(f'<blockquote class="content-quote">{text}</blockquote>')
        elif block_type == "code":
            rendered.append(
                f'<pre class="content-code"><code>{escape(raw_text)}</code></pre>'
            )
        elif block_type == "media_caption":
            rendered.append(f'<p class="content-caption">{text}</p>')
        else:
            rendered.append(f'<p class="prose-paragraph">{text}</p>')
    flush_list()
    return "".join(rendered)


def render_content_detail(
    day: str,
    item: dict[str, Any],
    content: dict[str, Any],
) -> str:
    validate_content_document(content)
    sections = content["sections"]
    is_conversation = content["content_type"] == "conversation"
    toc_rows: list[str] = []
    content_sections: list[str] = []
    for index, section in enumerate(sections):
        anchor = f"section-{index + 1:02d}"
        title_zh = str(section.get("title") or "完整内容")
        title_original = str(section.get("title_original") or "")
        toc_rows.append(
            f"""
            <li>
              <a href="#{anchor}">
                <span>{index + 1:02d}</span>
                <strong>{_render_rich_text(title_zh)}</strong>
              </a>
            </li>
            """
        )
        if is_conversation:
            blocks = "".join(
                f"""
                <div class="content-turn">
                  <div class="turn-meta">
                    <strong>{escape(block.get('speaker'))}</strong>
                    {_anchor_html(block.get('source_anchor'))}
                  </div>
                  <p>{_render_rich_text(block.get('text'))}</p>
                </div>
                """
                for block in section["blocks"]
            )
        else:
            blocks = _render_prose_blocks(
                section["blocks"],
                asset_prefix="../../../",
            )
        section_anchor = section.get("source_anchor") or {}
        section_source = str(section_anchor.get("value") or "")
        section_meta = " · ".join(
            part for part in (section_source, title_original) if part
        )
        content_sections.append(
            f"""
            <section class="content-section {'conversation-section' if is_conversation else 'prose-section'}" id="{anchor}">
              <div class="chapter-number">{index + 1:02d}</div>
              <div class="chapter-copy">
                <p class="chapter-kicker">{escape(section_meta)}</p>
                <h2>{_render_rich_text(title_zh)}</h2>
                {blocks}
              </div>
            </section>
            """
        )

    abstract = content.get("abstract") or item.get("abstract_zh") or []
    abstract_paragraphs = "".join(
        f"<p>{_render_rich_text(paragraph)}</p>" for paragraph in abstract
    )
    stats = content.get("stats") or {}
    block_count = int(stats.get("blocks") or 0)
    character_count = int(stats.get("characters") or 0)
    if is_conversation:
        stat_label = "对话"
        stat_value = int(stats.get("dialogue_turns") or block_count)
        final_label = "时长"
        final_value = escape(item.get("duration") or "—")
        content_label = "对话"
    else:
        stat_label = "段落"
        stat_value = int(stats.get("paragraphs") or block_count)
        final_label = "阅读"
        final_value = f"{max(1, math.ceil(character_count / 500))} 分钟"
        content_label = "文章"
    authors = "、".join(str(author) for author in content.get("authors") or [])
    byline = f'<span class="content-byline">作者：{escape(authors)}</span>' if authors else ""
    body = f"""
    <section class="detail-hero">
      <a class="back-link" href="../">← 返回 {escape(day)}</a>
      <div class="detail-hero-grid">
        <div>
          <p class="eyebrow">中文{content_label} · {escape(item.get('source_name'))}</p>
          <h1>{escape(item.get('title'))}</h1>
        </div>
        <dl class="detail-stats">
          <div><dt>章节</dt><dd>{int(stats.get('sections') or len(sections)):02d}</dd></div>
          <div><dt>{stat_label}</dt><dd>{stat_value:03d}</dd></div>
          <div><dt>{final_label}</dt><dd>{final_value}</dd></div>
        </dl>
      </div>
      <div class="detail-source-row">
        {source_pill(item)}
        {byline}
        <a href="{escape(item.get('url'))}" target="_blank" rel="noreferrer">打开官方页面 ↗</a>
      </div>
    </section>
    <section class="content-abstract" id="abstract" lang="zh-CN" aria-labelledby="abstract-title">
      <div>
        <p class="eyebrow">Abstract</p>
        <h2 id="abstract-title">内容摘要</h2>
      </div>
      <div class="abstract-copy">{abstract_paragraphs}</div>
    </section>
    <section class="reading-layout" lang="zh-CN">
      <nav class="content-toc" aria-label="内容目录">
        <p class="eyebrow">Contents</p>
        <ol>{''.join(toc_rows)}</ol>
      </nav>
      <article class="content-body" aria-label="中文全文">
        {''.join(content_sections)}
      </article>
    </section>
    """
    return page_shell(
        title=str(item.get("title") or "中文全文"),
        description=f"{item.get('title')} 的中文全文与内容摘要。",
        body=body,
        asset_prefix="../../../",
        home_href="../../../",
        archive_href="../../",
        html_lang="zh-CN",
    )


def load_archives(site: Path) -> list[tuple[str, list[dict[str, Any]]]]:
    archive_dir = site / "data" / "archive"
    archives: list[tuple[str, list[dict[str, Any]]]] = []
    for path in sorted(archive_dir.glob("????-??-??.json"), reverse=True):
        try:
            day = path.stem
            date.fromisoformat(day)
            value = load_json(path)
        except (ValueError, json.JSONDecodeError):
            continue
        if isinstance(value, list):
            archives.append((day, value))
    return archives


def build_site(
    site: Path,
    selected_date: str,
    sources_path: Path,
) -> None:
    date.fromisoformat(selected_date)
    site.mkdir(parents=True, exist_ok=True)
    (site / "assets").mkdir(parents=True, exist_ok=True)
    shutil.copy2(STYLE_SOURCE, site / "assets" / "site.css")
    shutil.copy2(SCRIPT_SOURCE, site / "assets" / "site.js")
    shutil.copytree(
        KATEX_SOURCE,
        site / "assets" / "vendor" / "katex",
        dirs_exist_ok=True,
    )
    sources = load_sources(sources_path)
    source_count = sum(row.get("enabled", "").lower() == "true" for row in sources)
    archives = load_archives(site)
    by_day = dict(archives)
    (site / "index.html").write_text(
        render_home(
            selected_date,
            by_day.get(selected_date, []),
            len(archives),
            source_count,
        ),
        encoding="utf-8",
    )
    archive_root = site / "archive"
    archive_root.mkdir(parents=True, exist_ok=True)
    valid_days = {day for day, _items in archives}
    for child in archive_root.iterdir():
        if child.is_dir() and child.name not in valid_days:
            try:
                date.fromisoformat(child.name)
            except ValueError:
                continue
            shutil.rmtree(child)
    (archive_root / "index.html").write_text(
        render_archive(archives, sources), encoding="utf-8"
    )
    content_pages = 0
    for day, items in archives:
        day_root = archive_root / day
        day_root.mkdir(parents=True, exist_ok=True)
        (day_root / "index.html").write_text(
            render_day(day, items), encoding="utf-8"
        )
        valid_detail_slugs: set[str] = set()
        for item in items:
            detail_slug = item_detail_slug(item)
            content_id = str(item.get("content_id") or item.get("transcript_id") or "")
            content_path = site / "data" / "content" / f"{content_id}.zh.json"
            legacy_path = site / "data" / "transcripts" / f"{content_id}.zh.json"
            if not detail_slug or not content_id:
                continue
            try:
                if content_path.is_file():
                    content = validate_content_document(load_json(content_path))
                elif legacy_path.is_file():
                    content = legacy_translated_to_content(item, load_json(legacy_path))
                else:
                    continue
            except (OSError, json.JSONDecodeError):
                continue
            except ValueError:
                continue
            valid_detail_slugs.add(detail_slug)
            detail_root = day_root / detail_slug
            detail_root.mkdir(parents=True, exist_ok=True)
            (detail_root / "index.html").write_text(
                render_content_detail(day, item, content),
                encoding="utf-8",
            )
            (detail_root / DETAIL_MARKER).touch()
            legacy_marker = detail_root / LEGACY_DETAIL_MARKER
            if legacy_marker.is_file():
                legacy_marker.unlink()
            content_pages += 1
        for child in day_root.iterdir():
            if (
                child.is_dir()
                and child.name not in valid_detail_slugs
                and (
                    (child / DETAIL_MARKER).is_file()
                    or (child / LEGACY_DETAIL_MARKER).is_file()
                )
            ):
                shutil.rmtree(child)
    write_json_atomic(
        site / "data" / "site-meta.json",
        {
            "rendered_at": datetime.now().astimezone().isoformat(),
            "selected_date": selected_date,
            "archive_days": len(archives),
            "content_pages": content_pages,
            "enabled_sources": [row["id"] for row in sources if row["enabled"].lower() == "true"],
        },
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--site", type=Path, default=DEFAULT_SITE)
    parser.add_argument("--date", dest="selected_date", default=date.today().isoformat())
    parser.add_argument("--sources", type=Path, required=True)
    args = parser.parse_args()
    build_site(args.site.expanduser().resolve(), args.selected_date, args.sources)
    print(f"Rendered {args.site.expanduser().resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
