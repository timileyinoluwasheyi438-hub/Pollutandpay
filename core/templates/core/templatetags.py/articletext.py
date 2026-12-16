from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def article_text(value):
    """Plain text to safe HTML. A paragraph starting with '## ' becomes a heading."""
    out = []
    for block in (value or "").replace("\r", "").split("\n\n"):
        block = block.strip()
        if not block:
            continue
        if block.startswith("## "):
            out.append(f"<h2>{escape(block[3:].strip())}</h2>")
        else:
            out.append("<p>" + escape(block).replace("\n", "<br>") + "</p>")
    return mark_safe("".join(out))