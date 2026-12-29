"""A chapter as the HTML that Qt's rich text shows. No Qt, and no colour of its own.

The window hands in a ``Look``: the colours of the theme, the font families and the body size in pixels. Every
piece of the guide's text is escaped; the only tags are the ones written here. A link keeps its target as its
address (``topic:…``, ``settings:…``, ``app:…``, ``#anchor``); the window decides what a click on it does.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

from .guide import Block, Chapter, Spans


@dataclass(frozen=True)
class Look:
    text: str                   # colours, as #RRGGBB
    secondary: str
    link: str
    key_fill: str               # behind keys and names as typed
    note_fill: str              # behind a note
    line: str                   # the rules of a table
    family: str = "Inter"
    mono: str = "monospace"
    size: int = 14              # the body's size in pixels; the rest follows from it


def stylesheet(look: Look) -> str:
    """The style sheet of an article (Qt's subset of CSS)."""
    body, small = look.size, max(look.size - 2, 9)
    return (
        f"body {{ color: {look.text}; font-family: '{look.family}'; font-size: {body}px; }}"
        f"p {{ margin-top: 0px; margin-bottom: {round(body * 0.85)}px; line-height: 150%; }}"
        f"p.lead {{ color: {look.secondary}; font-size: {round(body * 1.15)}px; margin-bottom: {body}px; }}"
        f"h2 {{ font-size: {round(body * 1.45)}px; font-weight: 600; margin-top: {round(body * 1.9)}px;"
        f" margin-bottom: {round(body * 0.6)}px; }}"
        f"h3 {{ font-size: {round(body * 1.15)}px; font-weight: 600; margin-top: {round(body * 1.3)}px;"
        f" margin-bottom: {round(body * 0.45)}px; }}"
        f"a {{ color: {look.link}; text-decoration: none; }}"
        f"span.key {{ font-family: '{look.mono}'; font-size: {small + 1}px; background-color: {look.key_fill}; }}"
        f"li {{ margin-bottom: {round(body * 0.35)}px; line-height: 150%; }}"
        f"ul, ol {{ margin-top: 0px; margin-bottom: {round(body * 0.85)}px; }}"
        f"table.grid {{ margin-top: 0px; margin-bottom: {body}px; border-collapse: collapse; }}"
        f"table.grid th {{ font-weight: 600; text-align: left; border-bottom-width: 1px;"
        f" border-bottom-style: solid; border-bottom-color: {look.line}; }}"
        f"table.grid td {{ border-bottom-width: 1px; border-bottom-style: solid; border-bottom-color: {look.line}; }}"
        f"table.note {{ margin-top: 0px; margin-bottom: {body}px; background-color: {look.note_fill}; }}"
        f"span.label {{ font-weight: 600; }}"
    )


def spans_html(spans: Spans) -> str:
    parts = []
    for span in spans:
        text = escape(span.text, quote=False)
        if span.kind == "strong":
            parts.append(f"<b>{text}</b>")
        elif span.kind == "code":
            # No-break spaces around the text are the padding Qt's inline boxes do not have.
            parts.append(f'<span class="key">&nbsp;{text.replace(" ", "&nbsp;")}&nbsp;</span>')
        elif span.kind == "link":
            parts.append(f'<a href="{escape(span.target, quote=True)}">{text}</a>')
        else:
            parts.append(text)
    return "".join(parts)


def block_html(block: Block) -> str:
    if block.kind == "heading":
        tag = "h2" if block.level == 2 else "h3"
        return f'<{tag}><a name="{escape(block.anchor, quote=True)}"></a>{spans_html(block.spans)}</{tag}>'
    if block.kind == "paragraph":
        return f"<p>{spans_html(block.spans)}</p>"
    if block.kind in ("list", "steps"):
        tag = "ol" if block.kind == "steps" else "ul"
        return f"<{tag}>" + "".join(f"<li>{spans_html(item)}</li>" for item in block.items) + f"</{tag}>"
    if block.kind == "table":
        head, *rows = block.rows
        out = ['<table class="grid" cellspacing="0" cellpadding="7" width="100%"><tr>']
        out += [f"<th>{spans_html(cell)}</th>" for cell in head]
        out.append("</tr>")
        for row in rows:
            out.append("<tr>" + "".join(f"<td>{spans_html(cell)}</td>" for cell in row) + "</tr>")
        out.append("</table>")
        return "".join(out)
    if block.kind == "note":
        return ('<table class="note" cellspacing="0" cellpadding="12" width="100%"><tr><td>'
                f'<span class="label">{escape(block.label)}:</span> {spans_html(block.spans)}</td></tr></table>')
    raise ValueError(f"unknown block {block.kind!r}")


def chapter_html(chapter: Chapter) -> str:
    """The chapter's body: its summary as the lead, then its blocks. The title is the window's."""
    parts = [f'<p class="lead">{escape(chapter.summary, quote=False)}</p>']
    parts += [block_html(block) for block in chapter.blocks]
    return "<html><body>" + "".join(parts) + "</body></html>"
