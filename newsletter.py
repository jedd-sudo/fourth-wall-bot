"""Adds newsletter sign-ups to Beehiiv. Optional: with no BEEHIIV_API_KEY or BEEHIIV_PUBLICATION_ID set,
emails are still saved to Neon but not sent to Beehiiv.

API: POST https://api.beehiiv.com/v2/publications/{publicationId}/subscriptions (Bearer API key).
Available on Beehiiv's free plan. The publication's own double opt-in setting applies.
"""
import logging

import httpx  # installed with python-telegram-bot

log = logging.getLogger("need4th")

API = "https://api.beehiiv.com/v2/publications/{pub}/subscriptions"


class Beehiiv:
    def __init__(self, api_key: str | None, publication_id: str | None, transport: httpx.AsyncBaseTransport | None = None):
        self.api_key = (api_key or "").strip() or None
        self.publication_id = (publication_id or "").strip() or None
        self.transport = transport  # tests pass an httpx.MockTransport

    @property
    def enabled(self) -> bool:
        return bool(self.api_key and self.publication_id)

    async def subscribe(self, email: str) -> bool:
        """True if Beehiiv accepted the email. Failures are logged without the address, never raised."""
        if not self.enabled:
            return False
        body = {
            "email": email,
            "reactivate_existing": False,  # never re-add someone who unsubscribed
            "send_welcome_email": True,
            "utm_source": "telegram",
            "utm_medium": "bot",
            "referring_site": "https://t.me/FourthWallPadelBot",
        }
        try:
            async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
                r = await client.post(
                    API.format(pub=self.publication_id), json=body,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
        except httpx.HTTPError as e:
            log.warning("Beehiiv subscribe failed: %s", type(e).__name__)
            return False
        if r.status_code == 200:
            return True
        log.warning("Beehiiv subscribe failed: HTTP %s", r.status_code)
        return False
