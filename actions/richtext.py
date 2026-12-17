from html import escape
from html.parser import HTMLParser


class _RichTextSanitizer(HTMLParser):
    ALLOWED_TAGS = {"p", "div", "br", "strong", "b", "em", "i", "u", "ul", "ol", "li", "blockquote"}
    VOID_TAGS = {"br"}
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
            self.parts.append(f"<{tag}>")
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
