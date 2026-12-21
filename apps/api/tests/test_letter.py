"""The emails themselves: both formats, and nothing in them can act as HTML."""

import aiosmtplib
from pydantic import SecretStr

from core.config import get_settings
from core.notify.email import send_email
from core.notify.letter import Letter

LETTER = Letter(
    heading="Bags & <b>boxes</b>",
    intro="Hello <script>alert(1)</script>",
    details={"Temporary password": "a<b&c"},
    button=("Sign in", 'https://example.com/?a=1&b="2"'),
    note="The small print",
)


async def test_an_email_goes_out_as_text_and_html(monkeypatch):
    sent = []

    async def send(message, **_):
        sent.append(message)

    monkeypatch.setattr(aiosmtplib, "send", send)
    monkeypatch.setattr(
        get_settings(), "recovery_smtp_url", SecretStr("smtp://me:pw@mail.example.com:587")
    )
    await send_email("asha@example.com", "Hello", LETTER)

    text, html = [part.get_content() for part in sent[0].iter_parts()]
    assert sent[0].get_content_type() == "multipart/alternative"
    for part in (
        "Temporary password: a<b&c",
        LETTER.intro,
        'Sign in: https://example.com/?a=1&b="2"',
    ):
        assert part in text
    assert "The small print" in text and "The small print" in html
    assert "a&lt;b&amp;c" in html and "Bags &amp; &lt;b&gt;boxes&lt;/b&gt;" in html
    assert "<script>" not in html and "a<b" not in html
    assert 'href="https://example.com/?a=1&amp;b=&quot;2&quot;"' in html
