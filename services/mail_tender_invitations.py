"""Recognize Goszakupki procedures in untrusted mail without opening links."""

from html.parser import HTMLParser
import re

from schemas_mail import MailTenderInvitation
from services.belzakupki_canonical_identity import canonical_procurement_url


_NUMBER = re.compile(r"\bauc\s{0,3}0{0,18}([1-9][0-9]{0,17})\b", re.IGNORECASE)
# A bare number is usable only with both the platform and a procedure marker.
# Restrict it to six through eight digits to avoid 9-digit UNPs and phone numbers.
_CONTEXT_NUMBER = re.compile(
    r"\b(?:госзакупк(?:и|ах)|goszakupki[.]by)\b[ \t\xa0]{0,8}(?:[,:–—-][ \t\xa0]{0,8})?"
    r"(?:(?:номер|№)(?:[ \t\xa0]{1,8}(?:закупки|процедуры))?|(?:закупка|процедура)[ \t\xa0]{0,8}№)"
    r"[ \t\xa0]{0,8}(?:[:№][ \t\xa0]{0,8})?([1-9][0-9]{5,7})\b(?![-./ \t\xa0]{0,8}[0-9])",
    re.IGNORECASE,
)
_URL = re.compile(r"""https?://[^\s<>"']+""", re.IGNORECASE)
_PREFIX = "https://goszakupki.by/"
_LIMIT = 32


def _gos_url(raw):
    url = canonical_procurement_url(raw)
    if url and url.startswith(_PREFIX) and len(url.rsplit("/", 1)[-1]) <= 18:
        return url
    return None


class _GosAnchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = {}

    def handle_starttag(self, tag, attrs):
        if tag == "a" and len(self.links) < _LIMIT:
            url = _gos_url(dict(attrs).get("href"))
            if url:
                self.links[url] = None


def goszakupki_links(html: str) -> list[str]:
    parser = _GosAnchors()
    try:
        parser.feed(html[:500_000])
        parser.close()
    except (AssertionError, ValueError):
        # A malformed declaration must not prevent the user opening the email.
        pass
    return list(parser.links)


def invitations(subject: str, body: str, html: str | None) -> list[MailTenderInvitation]:
    text = f"{(subject or '')[:4096]}\n{(body or '')[:180_000]}"
    urls = dict.fromkeys(goszakupki_links(html) if html else ())
    for match in _URL.finditer(text):
        if len(urls) >= _LIMIT:
            break
        if url := _gos_url(match[0].rstrip(").,;]»")):
            urls[url] = None
    # A number in an unrelated link or tracking query is not an invitation.
    numbers = {}
    clean = _URL.sub("\n", text)
    for pattern in (_NUMBER, _CONTEXT_NUMBER):
        for match in pattern.finditer(clean):
            if len(numbers) >= _LIMIT:
                break
            display = "".join(match[0].split()) if pattern is _NUMBER else f"№{match[1]}"
            numbers.setdefault(match[1], display)
    results = []
    seen = set()
    for url in urls:
        kind, _, external_id = url.removeprefix(_PREFIX).split("/")
        results.append(MailTenderInvitation(
            procedure=f"{kind}-{external_id}", external_id=external_id, url=url,
            display_number=numbers.get(external_id),
        ))
        seen.add(external_id)
    for external_id, number in numbers.items():
        if len(results) >= _LIMIT:
            break
        if external_id not in seen:
            results.append(MailTenderInvitation(
                procedure=f"auc{external_id}", external_id=external_id, display_number=number,
            ))
    return results
