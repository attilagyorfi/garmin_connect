from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler

from stripe_webhook import WebhookError, handle_event

MAX_BODY_BYTES = 512 * 1024


class handler(BaseHTTPRequestHandler):
    """Stripe calls this; no user session. Only a valid Stripe-Signature lets an event through."""

    def _send(self, body: dict, status: int = 200) -> None:
        encoded = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_POST(self) -> None:  # noqa: N802
        log = logging.getLogger(__name__)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size <= 0 or size > MAX_BODY_BYTES:
                raise WebhookError("invalid body size")
            result = handle_event(self.rfile.read(size), self.headers.get("Stripe-Signature"))
            self._send({"received": True, "result": result})
        except WebhookError as exc:
            log.warning("stripe_webhook rejected status=%s reason=%s", exc.status, exc)
            self._send({"error": "rejected"}, exc.status)
        except ValueError:
            self._send({"error": "rejected"}, 400)
        except Exception as exc:
            # 5xx makes Stripe retry; the event id was not stored, so the retry is processed again.
            log.error("stripe_webhook failed type=%s", type(exc).__name__)
            self._send({"error": "temporary failure"}, 503)
