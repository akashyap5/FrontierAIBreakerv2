"""Who a website request comes from, and what that visitor may do.

The dashboard's website sits behind Cloudflare Access, which asks each visitor for an emailed code and then signs every
request it lets through. The signature is checked again here, so a request that did not come through Access is refused
even if it reaches the machine. Only the owner may use Claude or start review jobs (analysis, Ergo re-author, Opus rerun): they run on the owner's own
subscription, whose terms do not allow it to answer other people's requests, and on the owner's Bedrock key. Runs from
the launcher can only be started on the machine itself.
"""
import os
from dataclasses import dataclass

import jwt

from orchestrator.config import Cfg, split_list
from orchestrator.errors import SiteAccessError

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_ENV_PATH = os.path.join(PROJECT_ROOT, "configs", "site.env")    # holds email addresses, so it is not in git
REQUIRED_SETTINGS = ("SITE_HOSTNAME", "SITE_ACCESS_TEAM_DOMAIN", "SITE_ACCESS_AUDIENCE", "SITE_OWNER_EMAILS")
SIGNED_IDENTITY_HEADER = "Cf-Access-Jwt-Assertion"
SIGNING_KEYS_PATH = "/cdn-cgi/access/certs"
SIGNING_ALGORITHMS = ["RS256"]
REQUIRED_CLAIMS = ["exp", "iat", "iss", "aud", "email"]
CLOCK_DIFFERENCE_ALLOWED_S = 30
KEY_REQUEST_HEADERS = {"User-Agent": "dashboard-access-check"}

GUEST_ACTIONS = ("/api/review/update",)              # notes, reviewed and approved
OWNER_ACTIONS = GUEST_ACTIONS + ("/api/board/explain", "/api/diagnose", "/api/review/chat",   # Claude
                                 "/api/review/job",                                           # analysis, re-author, rerun
                                 "/api/review/add", "/api/review/remove", "/api/fetch")       # add also starts a Claude analysis


@dataclass(frozen=True)
class Visitor:
    """Someone using the dashboard: on the machine itself, or signed in to the website."""
    email: str = ""
    is_site: bool = False
    is_owner: bool = True

    def may_post(self, path):
        """Whether this visitor may send a change or request to this address."""
        return not self.is_site or path in (OWNER_ACTIONS if self.is_owner else GUEST_ACTIONS)

    def page_facts(self):
        """What the page needs to know to show only the buttons that work."""
        return {"email": self.email, "is_site": self.is_site, "is_owner": self.is_owner}


LOCAL_VISITOR = Visitor()


class SiteAccess:
    """Checks website requests against Cloudflare's signature and the lists of emails in configs/site.env."""

    def __init__(self, cfg, signing_keys=None):
        missing = [name for name in REQUIRED_SETTINGS if not getattr(cfg, name)]
        if missing:
            raise SiteAccessError("configs/site.env does not set " + ", ".join(missing))
        self.hostname, self.port = cfg.SITE_HOSTNAME.lower(), cfg.SITE_PORT
        self.issuer, self.audience = "https://" + cfg.SITE_ACCESS_TEAM_DOMAIN, cfg.SITE_ACCESS_AUDIENCE
        self.owner_emails, self.guest_emails = email_set(cfg.SITE_OWNER_EMAILS), email_set(cfg.SITE_GUEST_EMAILS)
        self.signing_keys = signing_keys or jwt.PyJWKClient(self.issuer + SIGNING_KEYS_PATH, headers=KEY_REQUEST_HEADERS)

    @classmethod
    def load(cls):
        """The checker for the settings in configs/site.env."""
        if not os.path.isfile(SITE_ENV_PATH):
            raise SiteAccessError("configs/site.env is missing; copy configs/site.env.example and fill it in")
        return cls(Cfg.load(SITE_ENV_PATH))

    def visitor(self, headers):
        """The signed-in visitor behind a request; raises SiteAccessError when it has no valid sign-in."""
        email = self.signed_email(headers.get(SIGNED_IDENTITY_HEADER) or "")
        if email not in self.owner_emails | self.guest_emails:
            raise SiteAccessError("this email is not on the site's list")
        return Visitor(email=email, is_site=True, is_owner=email in self.owner_emails)

    def signed_email(self, identity):
        """The email Cloudflare signed for, after checking the signature, the expiry and that it is for this site."""
        try:
            key = self.signing_keys.get_signing_key_from_jwt(identity).key
            claims = jwt.decode(identity, key, algorithms=SIGNING_ALGORITHMS, audience=self.audience, issuer=self.issuer,
                                leeway=CLOCK_DIFFERENCE_ALLOWED_S, options={"require": REQUIRED_CLAIMS})
        except jwt.PyJWTError as e:
            raise SiteAccessError("sign in through the site's address first") from e
        return str(claims["email"]).strip().lower()


def email_set(text):
    """'A@x.com, b@y.com' as a set of lower-case addresses."""
    return {address.lower() for address in split_list(text)}
