"""Strict allowlist HTML sanitizer and plain-text converter for notices."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from urllib.parse import urlparse

ALLOWED_TAGS = frozenset(
    {
        "p",
        "br",
        "strong",
        "b",
        "em",
        "i",
        "u",
        "ul",
        "ol",
        "li",
        "a",
        "h1",
        "h2",
        "h3",
        "h4",
        "blockquote",
        "code",
        "pre",
        "div",
        "span",
    }
)
VOID_TAGS = frozenset({"br"})
DROP_CONTENT_TAGS = frozenset(
    {
        "script",
        "style",
        "iframe",
        "object",
        "embed",
        "svg",
        "math",
        "noscript",
        "form",
        "input",
        "button",
        "textarea",
        "select",
    }
)
ALLOWED_LINK_SCHEMES = frozenset({"http", "https", "mailto"})


def _safe_href(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = "".join(ch for ch in raw.strip() if ord(ch) >= 32)
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ALLOWED_LINK_SCHEMES:
        return None
    return cleaned


class _SanitizingParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._open_tags: list[str] = []
        self._drop_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in DROP_CONTENT_TAGS:
            self._drop_depth += 1
            return
        if self._drop_depth > 0 or lower not in ALLOWED_TAGS:
            return
        if lower == "a":
            attr_map = {k.lower(): v for k, v in attrs if k}
            href = _safe_href(attr_map.get("href"))
            if href is None:
                self._parts.append("<a>")
            else:
                title = (attr_map.get("title") or "").strip()
                title_attr = (
                    f' title="{html.escape(title, quote=True)}"' if title else ""
                )
                self._parts.append(
                    f'<a href="{html.escape(href, quote=True)}"'
                    f'{title_attr} target="_blank" rel="noopener noreferrer">'
                )
            self._open_tags.append("a")
            return
        if lower in VOID_TAGS:
            self._parts.append(f"<{lower}>")
            return
        self._parts.append(f"<{lower}>")
        self._open_tags.append(lower)

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        lower = tag.lower()
        if self._drop_depth > 0:
            return
        if lower in VOID_TAGS:
            self._parts.append(f"<{lower}>")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in DROP_CONTENT_TAGS:
            if self._drop_depth > 0:
                self._drop_depth -= 1
            return
        if self._drop_depth > 0 or lower not in ALLOWED_TAGS or lower in VOID_TAGS:
            return
        if lower in self._open_tags:
            while self._open_tags:
                top = self._open_tags.pop()
                self._parts.append(f"</{top}>")
                if top == lower:
                    break

    def handle_data(self, data: str) -> None:
        if self._drop_depth > 0:
            return
        self._parts.append(html.escape(data, quote=False))

    def finish(self) -> str:
        while self._open_tags:
            self._parts.append(f"</{self._open_tags.pop()}>")
        return "".join(self._parts).strip()


def sanitize_notice_html(raw_html: str) -> str:
    """Sanitize rich notice HTML using a strict tag/attribute allowlist."""
    if not raw_html:
        return ""
    parser = _SanitizingParser()
    parser.feed(raw_html)
    parser.close()
    return parser.finish()


class _PlainTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._in_list_item = False

    def handle_starttag(self, tag: str, _attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower == "br":
            self._chunks.append("\n")
        elif lower == "li":
            self._in_list_item = True
            self._chunks.append("\n• ")
        elif lower in {"p", "div", "h1", "h2", "h3", "h4", "blockquote", "pre", "ul", "ol"}:
            if self._chunks and not self._chunks[-1].endswith("\n"):
                self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower == "li":
            self._in_list_item = False
        elif lower in {"p", "div", "h1", "h2", "h3", "h4", "blockquote", "pre", "ul", "ol"}:
            if self._chunks and not self._chunks[-1].endswith("\n"):
                self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        self._chunks.append(data)

    def text(self) -> str:
        raw = "".join(self._chunks)
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
        collapsed = "\n".join(line for line in lines if line)
        return collapsed.strip()


def html_to_plain_text(sanitized_html: str) -> str:
    """Convert sanitized notice HTML into clean readable plain text."""
    if not sanitized_html:
        return ""
    parser = _PlainTextParser()
    parser.feed(sanitized_html)
    parser.close()
    return parser.text()
