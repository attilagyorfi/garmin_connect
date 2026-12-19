from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler

from auth_email import _public_base_url
from auth_store import current_user
from billing import BillingError, billing_status, checkout_available, create_checkout_url, create_portal_url


class handler(BaseHTTPRequestHandler):
    def _send(self, body: dict, status: int = 200) -> None:
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:  # noqa: N802
        try:
            user = current_user(self.headers)
            if not user:
                self._send({"error": "Ehhez be kell jelentkezned."}, 401)
                return
            self._send(billing_status(user))
        except Exception as exc:
            logging.getLogger(__name__).error("billing_status_failed type=%s", type(exc).__name__)
            self._send({"error": "Nem sikerült betölteni az előfizetésed adatait. Próbáld újra pár perc múlva."}, 503)

    def do_POST(self) -> None:  # noqa: N802
        try:
            user = current_user(self.headers)
            if not user:
                self._send({"error": "Ehhez be kell jelentkezned."}, 401)
                return
            size = int(self.headers.get("Content-Length", "0"))
            if size <= 0 or size > 1024:
                raise BillingError("Érvénytelen kérésméret.")
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise BillingError("Érvénytelen kérés.")
            action = payload.get("action")
            if action not in ("checkout", "portal"):
                raise BillingError("Ismeretlen művelet.")
            if not checkout_available():
                raise BillingError("Az előfizetés most nem érhető el.", 404, "billing_unavailable")
            base_url = _public_base_url(self.headers)
            if action == "checkout":
                url = create_checkout_url(user, str(payload.get("plan", "")), base_url)
            else:
                url = create_portal_url(user, base_url)
            self._send({"url": url})
        except BillingError as exc:
            self._send({"error": str(exc), **({"code": exc.code} if exc.code else {})}, exc.status)
        except (ValueError, TypeError, json.JSONDecodeError):
            self._send({"error": "Érvénytelen kérés."}, 400)
        except Exception as exc:
            logging.getLogger(__name__).error("billing_action_failed type=%s", type(exc).__name__)
            self._send({"error": "Nem sikerült elindítani a fizetést. Próbáld újra pár perc múlva."}, 503)
