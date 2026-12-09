from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler

from auth_store import current_user
from cloud_dashboard import NoDashboardData, dashboard_snapshot
from goal_advice import goal_advice_for_user


class handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        try:
            user = current_user(self.headers)
            if not user:
                body, status = {"error": "Ehhez be kell jelentkezned."}, 401
            else:
                snapshot = dashboard_snapshot(user["id"])
                # Built from the current saved profile on every read: a goal change needs no new sync.
                body, status = {**snapshot, "goal_advice": goal_advice_for_user(user["id"], snapshot)}, 200
        except NoDashboardData:
            body, status = {"error": "Még nincs szinkronizált Garmin-adatod. Indíts szinkront.", "code": "no_dashboard_data"}, 404
        except Exception:
            body, status = {"error": "Nem sikerült betölteni a Garmin-adataidat. Próbáld újra pár perc múlva."}, 503
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)
