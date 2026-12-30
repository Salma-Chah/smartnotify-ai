"""Conservatively recognize LinkedIn notifications delivered by Gmail."""

import re
from dataclasses import dataclass
from email.utils import parseaddr
from urllib.parse import urlsplit

from app.gmail import NormalizedMail

LINKEDIN_TEMPLATES = {
    ("messaging-digest-noreply", "email_member_message_v2"): "private_message",
    ("invitations", "email_m2m_invite_single_01"): "connection_request",
    ("invitations", "email_accept_invite_single_01"): "connection_accepted",
}

SUBJECT_PATTERNS = {
    "private_message": r"^(.*?)\s*(?:vient de vous envoyer un message|vous a envoyé un message|sent you a message|nouveau message linkedin|new message on linkedin)",
    "connection_request": r"^(.*?)\s*(?:vous invite à rejoindre son réseau|vous a envoyé une invitation|invited you to connect|demande de connexion)",
    "connection_accepted": r"^(.*?)\s*(?:a accepté votre invitation|accepted your invitation)",
    "news": r"^(.*?)\s*(?:a publié|shared a post|actualités linkedin|linkedin news)",
}


@dataclass(frozen=True)
class LinkedInNotice:
    event: str
    actor: str | None
    company: str | None
    url: str | None
    preview: str | None


def linkedin_host(host: str) -> bool:
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def verified_sender(mail: NormalizedMail) -> bool:
    domain = parseaddr(mail.sender or "")[1].casefold().rpartition("@")[2]
    parts = (mail.authentication or "").casefold().split(";")
    if not linkedin_host(domain) or parts[0].strip() != "mx.google.com":
        return False
    dmarc = dkim = False
    for part in parts[1:]:
        if re.match(r"\s*dmarc=pass(?:\s|$)", part):
            match = re.search(r"\bheader\.from=([a-z0-9.\-]+)(?:\s|$)", part)
            if match and linkedin_host(match[1]):
                dmarc = True
        if re.match(r"\s*dkim=pass(?:\s|$)", part):
            match = re.search(r"\bheader\.(?:i|d)=@?([a-z0-9.\-]+)(?:\s|$)", part)
            if match and linkedin_host(match[1]):
                dkim = True
    return dmarc and dkim


def actual_link(links: tuple[str, ...], *, path_prefix: str = "/") -> str | None:
    for link in links:
        if len(link) > 1500 or any(not char.isprintable() for char in link):
            continue
        try:
            url = urlsplit(link)
            if (
                url.scheme == "https"
                and linkedin_host(url.hostname or "")
                and not url.username
                and not url.password
                and url.port in {None, 443}
                and (url.path or "/").startswith(path_prefix)
                and not url.path.startswith(("/redir", "/slink"))
            ):
                return link
        except ValueError:
            continue
    return None


def explicitly_labeled(text: str, label: str) -> str | None:
    match = re.search(rf"(?im)^\s*(?:{label})\s*:[ \t]*([^\r\n]{{1,600}})$", text)
    return (match[1].strip() or None) if match else None


def read_notice(mail: NormalizedMail) -> LinkedInNotice | None:
    if not mail.subject or not verified_sender(mail):
        return None
    sender = parseaddr(mail.sender or "")[1].casefold().partition("@")[0]
    if sender == "jobalerts-noreply":
        return LinkedInNotice(
            "job_alert", None, None, actual_link(mail.links, path_prefix="/jobs/"), None
        )
    template = (mail.linkedin_template or "").casefold()
    kind = LINKEDIN_TEMPLATES.get((sender, template))
    if kind:
        match = re.search(SUBJECT_PATTERNS[kind], mail.subject, re.IGNORECASE)
        return notification(mail, kind, match)
    for kind, pattern in SUBJECT_PATTERNS.items():
        if match := re.search(pattern, mail.subject, re.IGNORECASE):
            return notification(mail, kind, match)
    return None


def notification(
    mail: NormalizedMail, kind: str, match: re.Match[str] | None
) -> LinkedInNotice:
    text = mail.text or ""
    return LinkedInNotice(
        kind,
        (match[1].strip()[:150] or None) if match else None,
        explicitly_labeled(text, "entreprise|company"),
        actual_link(mail.links),
        explicitly_labeled(text, "aperçu du message|message preview"),
    )
