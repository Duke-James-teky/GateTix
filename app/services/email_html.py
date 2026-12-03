"""Responsive, branded HTML for GateTix transactional email.

The backend keeps authoring messages as plain text (easy to test and audit) and
renders that same content into a consistent HTML email at delivery time. Every
message therefore has one source of truth: the plain-text body.
"""

from __future__ import annotations

import html
import re

from app.core.config import get_settings

URL_RE = re.compile(r"https?://[^\s<]+")

BRAND_PURPLE = "#6c4cf1"
BRAND_INK = "#0b1120"


def _linkify(text: str) -> str:
    parts: list[str] = []
    cursor = 0

    for match in URL_RE.finditer(text):
        parts.append(html.escape(text[cursor : match.start()]))
        url = match.group(0)
        safe = html.escape(url, quote=True)
        parts.append(
            f'<a href="{safe}" style="color:{BRAND_PURPLE};'
            'text-decoration:underline;word-break:break-all;">'
            f"{html.escape(url)}</a>"
        )
        cursor = match.end()

    parts.append(html.escape(text[cursor:]))
    return "".join(parts)


def _body_html(body: str) -> str:
    blocks = [block.strip() for block in re.split(r"\n\s*\n", body) if block.strip()]
    rendered: list[str] = []

    for block in blocks:
        if block.startswith("Regards,"):
            continue
        lines = block.splitlines()
        if all(line.strip().startswith(("-", "•")) for line in lines if line.strip()):
            items = "".join(
                f'<li style="margin:0 0 6px;padding-left:2px;">'
                f"{_linkify(line.strip().lstrip('-•').strip())}</li>"
                for line in lines
                if line.strip()
            )
            rendered.append(
                f'<ul style="margin:0 0 16px;padding-left:20px;color:#3c4358;'
                f'font-size:15px;line-height:1.65;">{items}</ul>'
            )
            continue

        if block.startswith("Regards"):
            continue

        paragraph = "<br />".join(_linkify(line) for line in lines)
        rendered.append(
            '<p style="margin:0 0 16px;color:#3c4358;font-size:15px;'
            f'line-height:1.7;">{paragraph}</p>'
        )

    return "".join(rendered)


def render_email(*, subject: str, body: str) -> str:
    """Return a complete, email-client-safe HTML document for one message."""
    settings = get_settings()
    site = (settings.frontend_base_url or "https://gatetix.app").rstrip("/")
    support = settings.mail_from or "hello@gatetix.app"
    safe_subject = html.escape(subject)
    safe_site = html.escape(site, quote=True)
    safe_support = html.escape(support)
    year = "2026"

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<meta name="color-scheme" content="light" />
<title>{safe_subject}</title>
</head>
<body style="margin:0;padding:0;background:#f3f1fa;">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">
{safe_subject}
</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
  style="background:#f3f1fa;padding:24px 12px;">
  <tr>
    <td align="center">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
        style="max-width:600px;background:#ffffff;border-radius:18px;overflow:hidden;
        border:1px solid #e7e2f4;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',
        Roboto,Helvetica,Arial,sans-serif;">
        <tr>
          <td style="background:{BRAND_INK};padding:26px 30px;
            background-image:linear-gradient(120deg,#0b1120 0%,#1a1745 55%,#33236f 100%);">
            <div style="font-size:11px;font-weight:700;letter-spacing:2.4px;
              color:#b9a5ff;text-transform:uppercase;">GateTix</div>
            <div style="margin-top:6px;font-size:23px;line-height:1.3;font-weight:800;
              color:#ffffff;letter-spacing:-0.4px;">Your event world, in one place.</div>
          </td>
        </tr>
        <tr>
          <td style="padding:30px 30px 8px;">
            <h1 style="margin:0 0 18px;font-size:22px;line-height:1.35;color:{BRAND_INK};
              letter-spacing:-0.4px;">{safe_subject}</h1>
            {_body_html(body)}
          </td>
        </tr>
        <tr>
          <td style="padding:6px 30px 30px;">
            <table role="presentation" cellpadding="0" cellspacing="0">
              <tr>
                <td style="border-radius:10px;background:{BRAND_PURPLE};">
                  <a href="{safe_site}" style="display:inline-block;padding:12px 20px;
                    color:#ffffff;font-size:14px;font-weight:700;text-decoration:none;">
                    Open GateTix
                  </a>
                </td>
              </tr>
            </table>
          </td>
        </tr>
        <tr>
          <td style="padding:20px 30px;background:#f8f6fd;border-top:1px solid #ece7f8;">
            <p style="margin:0 0 6px;color:#6c7488;font-size:12px;line-height:1.6;">
              Need help? Reply to this email or contact
              <a href="mailto:{safe_support}" style="color:{BRAND_PURPLE};">{safe_support}</a>.
            </p>
            <p style="margin:0;color:#8b92a3;font-size:11px;line-height:1.6;">
              GateTix · Bonny Island, Rivers State, Nigeria<br />
              Discover. Book. Experience. · &copy; {year} GateTix
            </p>
          </td>
        </tr>
      </table>
    </td>
  </tr>
</table>
</body>
</html>"""
