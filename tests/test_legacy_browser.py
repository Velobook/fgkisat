"""Show legacy competitions without assigning them to a country."""

import json
import subprocess
import threading
from datetime import UTC, datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from app.filters import build_view
from tests.test_browser_startup import BROWSER, STATIC


@pytest.mark.skipif(BROWSER is None, reason="Chromium-based browser is not installed")
def test_legacy_data_is_visible_until_country_sync_and_remains_separate(tmp_path):
    row = {"id": 12, "name": "Historical event", "date_start": "2099-01-01",
           "date_end": "2099-01-01", "lat": 60.2, "lng": 24.9}
    item = build_view(row, datetime.now(UTC), None).to_dict()
    status = {"window": {"from": "2000-01-01", "to": "2099-12-31"},
              "sync": {"running": False, "done": 0, "total": 0},
              "last_success_at": "2026-01-01T00:00:00Z", "last_run": None,
              "legacy_available": True, "country_available": False}
    probe = b"""
    const check = () => {
      const selector = document.querySelector('#country-select');
      const legacy = document.querySelector('#legacy-option');
      if (selector.value !== 'legacy' || legacy.disabled || legacy.hidden ||
          !document.querySelector('#comp-list').textContent.includes('Historical event') ||
          !document.querySelector('#map .leaflet-marker-icon')) return setTimeout(check, 100);
      selector.value = 'FI';
      selector.dispatchEvent(new Event('change'));
      const checkCountry = () => {
        if (!document.querySelector('#result-summary').textContent.includes('0/0')) return setTimeout(checkCountry, 100);
        if (document.querySelector('#comp-list').textContent.includes('Historical event')) return;
        selector.value = 'legacy';
        selector.dispatchEvent(new Event('change'));
        const checkBack = () => {
          if (document.querySelector('#comp-list').textContent.includes('Historical event'))
            document.documentElement.dataset.legacy = 'ok';
          else setTimeout(checkBack, 100);
        };
        checkBack();
      };
      checkCountry();
    };
    check();
    """

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def reply(self, body, content_type):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/":
                html = (STATIC / "index.html").read_bytes().replace(b"</body>", b'<script src="test-probe.js"></script></body>')
                return self.reply(html, "text/html; charset=utf-8")
            if path == "/test-probe.js":
                return self.reply(probe, "text/javascript")
            if path == "/api/status":
                return self.reply(json.dumps(status).encode(), "application/json")
            if path == "/api/home":
                return self.reply(b"null", "application/json")
            if path == "/api/competitions":
                selected = "country_code" in parse_qs(urlsplit(self.path).query)
                items = [] if selected else [item]
                result = {"items": items, "series": [], "count": len(items), "visible_total": len(items),
                          "distance_kind": "straight_line", "has_home": False,
                          "excluded_unknown": {"registration": 0, "duration": 0, "distance": 0},
                          "driving_status": "disabled", "without_location": 0}
                return self.reply(json.dumps(result).encode(), "application/json")
            return super().do_GET()

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(STATIC)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = subprocess.run(
            [BROWSER, "--headless", "--disable-gpu", "--no-sandbox", "--no-first-run",
             "--disable-background-networking", "--host-resolver-rules=MAP tile.openstreetmap.org ~NOTFOUND",
             f"--user-data-dir={tmp_path / 'browser'}", "--virtual-time-budget=7000", "--dump-dom",
             f"http://127.0.0.1:{server.server_port}/"],
            capture_output=True, encoding="utf-8", errors="replace", timeout=60,
        )
        assert result.returncode == 0, result.stderr
        assert 'data-legacy="ok"' in result.stdout, result.stderr
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
