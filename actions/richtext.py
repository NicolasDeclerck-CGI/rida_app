from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit


class _RichTextSanitizer(HTMLParser):
    ALLOWED_TAGS = {
        "p", "div", "br", "strong", "b", "em", "i", "u", "s", "strike", "del", "sub", "sup",
        "ul", "ol", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "hr",
        "a", "table", "caption", "colgroup", "col", "thead", "tbody", "tfoot", "tr", "th", "td",
    }
    VOID_TAGS = {"br", "hr", "col"}
    BLOCKED_TAGS = {"script", "style", "iframe", "object"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.stack = []
        self.blocked = 0

    def handle_starttag(self, tag, attrs):
        if self.blocked:
            if tag in self.BLOCKED_TAGS:
                self.blocked += 1
            return
        if tag in self.BLOCKED_TAGS:
            self.blocked = 1
        elif tag in self.ALLOWED_TAGS:
            safe_attrs = []
            attr_values = dict(attrs)
            if tag == "a":
                href = (attr_values.get("href") or "").strip()
                parsed = urlsplit(href)
                if href and parsed.scheme.lower() in {"http", "https", "mailto"}:
                    safe_attrs.append(f'href="{escape(href, quote=True)}"')
                elif href and not parsed.scheme and not href.startswith("//") and "\\" not in href:
                    safe_attrs.append(f'href="{escape(href, quote=True)}"')
                title = attr_values.get("title")
                if title:
                    safe_attrs.append(f'title="{escape(title, quote=True)}"')
            elif tag in {"td", "th"}:
                for name in ("colspan", "rowspan"):
                    value = attr_values.get(name, "")
                    if value.isdigit() and 1 <= int(value) <= 100:
                        safe_attrs.append(f'{name}="{value}"')
            attr_text = f" {' '.join(safe_attrs)}" if safe_attrs else ""
            self.parts.append(f"<{tag}{attr_text}>")
            if tag not in self.VOID_TAGS:
                self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if not self.blocked and tag in self.ALLOWED_TAGS:
            self.parts.append(f"<{tag}>")

    def handle_endtag(self, tag):
        if self.blocked:
            if tag in self.BLOCKED_TAGS:
                self.blocked -= 1
            return
        if tag in self.stack:
            while self.stack:
                current = self.stack.pop()
                self.parts.append(f"</{current}>")
                if current == tag:
                    break

    def handle_data(self, data):
        if not self.blocked:
            self.parts.append(escape(data, quote=False))

    def finish(self):
        self.close()
        while self.stack:
            self.parts.append(f"</{self.stack.pop()}>")
        return "".join(self.parts).strip()


def sanitize_rich_text(value):
    parser = _RichTextSanitizer()
    parser.feed(value or "")
    return parser.finish()
