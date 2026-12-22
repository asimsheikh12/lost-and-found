"""How every email looks. Mail apps ignore stylesheets and modern layout, so the HTML is tables
with inline styles. The colours are the website's (globals.css)."""

from dataclasses import dataclass, field
from html import escape

_WORDS = "font-size:16px;line-height:24px"
# Codes and passwords: easy to tell letters apart and to copy.
_CODE = "font-family:Menlo,Consolas,monospace;font-size:18px;font-weight:bold;word-break:break-all"


@dataclass
class Letter:
    heading: str
    intro: str
    note: str  # the small print
    details: dict[str, str] = field(default_factory=dict)  # label: value, in a box
    button: tuple[str, str] | None = None  # label and link

    @property
    def text(self) -> str:
        """For mail apps that don't show HTML, and for the log in development."""
        parts = [
            self.intro,
            "\n".join(f"{label}: {value}" for label, value in self.details.items()),
        ]
        if self.button:
            parts.append(": ".join(self.button))
        return "\n\n".join(part for part in [*parts, self.note] if part)

    @property
    def html(self) -> str:
        details = button = ""
        if self.details:
            rows = "".join(
                f'<p style="margin:0;font-size:13px;color:#55606e">{escape(label)}</p>'
                f'<p style="margin:2px 0 14px;{_WORDS if " " in value else _CODE}">'
                f"{_value(value)}</p>"
                for label, value in self.details.items()
            )
            details = (
                '<table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
                '<tr><td style="padding:16px 16px 2px;background:#eaeef4;border-radius:10px">'
                f"{rows}</td></tr></table>"
            )
        if self.button:
            label, link = (escape(part) for part in self.button)
            button = (
                '<table role="presentation" cellpadding="0" cellspacing="0" '
                'style="margin:24px 0 16px">'
                '<tr><td bgcolor="#1f4fa3" style="border-radius:10px">'
                f'<a href="{link}" style="display:inline-block;padding:14px 28px;color:#ffffff;'
                f'font-size:16px;font-weight:bold;text-decoration:none">{label}</a></td></tr></table>'
                '<p style="margin:0;font-size:13px;line-height:20px;color:#55606e">'
                "If the button doesn't work, open this link:<br>"
                f'<a href="{link}" style="color:#1f4fa3;word-break:break-all">{link}</a></p>'
            )
        # The hidden line is the preview that inboxes show next to the subject.
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<meta name="color-scheme" content="light">
<title>{escape(self.heading)}</title>
</head>
<body style="margin:0;padding:0;background:#f5f7fa">
<div style="display:none;max-height:0;overflow:hidden">{escape(self.intro)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#f5f7fa">
<tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;\
font-family:Arial,Helvetica,sans-serif;color:#0b1f33;text-align:left">
<tr><td style="padding:0 4px 12px;font-size:16px;font-weight:bold;color:#1f4fa3">\
Lost and found</td></tr>
<tr><td bgcolor="#ffffff" style="padding:28px 24px;border:1px solid #dfe4ec;\
border-top:4px solid #f2c94c;border-radius:10px">
<h1 style="margin:0 0 12px;font-size:22px;line-height:28px">{escape(self.heading)}</h1>
<p style="margin:0 0 20px;font-size:16px;line-height:24px">{escape(self.intro)}</p>
{details}
{button}
</td></tr>
<tr><td style="padding:16px 4px;font-size:13px;line-height:20px;color:#55606e">\
{escape(self.note)}</td></tr>
</table>
</td></tr>
</table>
</body>
</html>
"""


def _value(value: str) -> str:
    """Gmail turns a bare email address into a blue link. Our own link keeps it plain."""
    shown = escape(value)
    if "@" not in value:
        return shown
    return f'<a href="mailto:{shown}" style="color:#0b1f33;text-decoration:none">{shown}</a>'
