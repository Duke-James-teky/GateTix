"""Responsive, branded HTML for GateTix transactional email.

The backend keeps authoring messages as plain text (easy to test and audit) and
renders that same content into a consistent HTML email at delivery time. Every
message therefore has one source of truth: the plain-text body.

Optional extras let a message carry the parts a plain body cannot express:

* ``cta_label`` / ``cta_url`` — the single primary action button. When no URL is
  given, the first link in the body becomes the button, so every template with
  a deep link automatically gets a working call to action.
* ``code`` — a one-time passcode rendered in a large, easy-to-copy block.
* ``eyebrow`` — the small label above the subject line.

Nothing important depends on JavaScript or animation; the HTML is inline-styled
and renders as plain text everywhere else.
"""

from __future__ import annotations

import html
import re

from app.core.config import get_settings

URL_RE = re.compile(r"https?://[^\s<]+")

BRAND_PURPLE = "#6c4cf1"
BRAND_INK = "#0b1120"
BRAND_MINT = "#2bb98a"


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


def _looks_like_action_url(url: str) -> bool:
    """Prefer a link that performs an action over a bare homepage."""
    lowered = url.lower()
    return not lowered.rstrip("/").endswith((".com", ".dev", ".app", ".ng"))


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


def _code_html(code: str) -> str:
    # The digits stay contiguous so copying the block yields exactly the code;
    # the visual spacing comes from letter-spacing, not separator characters.
    safe_code = html.escape(code)
    return f"""
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
  style="margin:0 0 20px;">
  <tr>
    <td align="center"
      style="padding:20px 16px;border-radius:14px;background:#f4f1ff;
      border:1px dashed #c9bbff;">
      <div style="font-size:11px;font-weight:700;letter-spacing:1.6px;
        color:#6c4cf1;text-transform:uppercase;margin-bottom:10px;">
        Your verification code
      </div>
      <div style="font-family:'SFMono-Regular',Menlo,Consolas,monospace;
        font-size:34px;font-weight:700;letter-spacing:8px;color:{BRAND_INK};
        line-height:1.2;word-break:break-all;user-select:all;
        -webkit-user-select:all;">{safe_code}</div>
      <div style="margin-top:10px;font-size:12px;color:#6c7488;">
        Tap and hold the code to copy it, then enter it on GateTix.
      </div>
    </td>
  </tr>
</table>"""


def _cta_html(label: str, url: str) -> str:
    safe_label = html.escape(label)
    safe_url = html.escape(url, quote=True)
    return f"""
<table role="presentation" cellpadding="0" cellspacing="0" style="margin:4px 0 8px;">
  <tr>
    <td style="border-radius:12px;background:{BRAND_PURPLE};">
      <a href="{safe_url}" style="display:inline-block;padding:14px 26px;
        color:#ffffff;font-size:15px;font-weight:700;text-decoration:none;
        border-radius:12px;">{safe_label}</a>
    </td>
  </tr>
</table>"""


def _fallback_cta(body: str, site: str) -> tuple[str, str]:
    """Use the first action-like link in the body as the button, if any."""
    urls = [match.group(0) for match in URL_RE.finditer(body)]
    for url in urls:
        if _looks_like_action_url(url):
            return "Continue on GateTix", url
    if urls:
        return "Continue on GateTix", urls[0]
    return "Open GateTix", site


def render_email(
    *,
    subject: str,
    body: str,
    cta_label: str | None = None,
    cta_url: str | None = None,
    code: str | None = None,
    eyebrow: str = "GateTix",
    headline: str = "Your event world, in one place.",
) -> str:
    """Return a complete, email-client-safe HTML document for one message."""
    settings = get_settings()
    site = (settings.frontend_base_url or "https://gatetix.app").rstrip("/")
    support = settings.mail_from or "hello@gatetix.app"
    safe_subject = html.escape(subject)
    safe_site = html.escape(site, quote=True)
    safe_support = html.escape(support)
    safe_eyebrow = html.escape(eyebrow)
    safe_headline = html.escape(headline)
    year = "2026"

    if cta_url is None:
        cta_label, cta_url = _fallback_cta(body, site)
    elif cta_label is None:
        cta_label = "Continue on GateTix"

    code_block = _code_html(code) if code else ""
    cta_block = _cta_html(cta_label, cta_url)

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
              color:#b9a5ff;text-transform:uppercase;">{safe_eyebrow}</div>
            <div style="margin-top:6px;font-size:23px;line-height:1.3;font-weight:800;
              color:#ffffff;letter-spacing:-0.4px;">{safe_headline}</div>
          </td>
        </tr>
        <tr>
          <td style="padding:30px 30px 8px;">
            <h1 style="margin:0 0 18px;font-size:22px;line-height:1.35;color:{BRAND_INK};
              letter-spacing:-0.4px;">{safe_subject}</h1>
            {_body_html(body)}
            {code_block}
            {cta_block}
          </td>
        </tr>
        <tr>
          <td style="padding:0 30px 26px;">
            <p style="margin:0;color:{BRAND_MINT};font-size:12px;font-weight:700;
              letter-spacing:1.4px;text-transform:uppercase;">
              Discover &middot; Book &middot; Experience
            </p>
          </td>
        </tr>
        <tr>
          <td style="padding:20px 30px;background:#f8f6fd;border-top:1px solid #ece7f8;">
            <p style="margin:0 0 6px;color:#6c7488;font-size:12px;line-height:1.6;">
              Need help? Reply to this email or contact
              <a href="mailto:{safe_support}" style="color:{BRAND_PURPLE};">{safe_support}</a>.
            </p>
            <p style="margin:0 0 6px;color:#8b92a3;font-size:11px;line-height:1.6;">
              <a href="{safe_site}" style="color:{BRAND_PURPLE};">{safe_site}</a>
            </p>
            <p style="margin:0;color:#8b92a3;font-size:11px;line-height:1.6;">
              GateTix &middot; Bonny Island, Rivers State, Nigeria<br />
              &copy; {year} GateTix. All rights reserved.
            </p>
          </td>
        </tr>
      </table>
    </td>
  </tr>
</table>
</body>
</html>"""
