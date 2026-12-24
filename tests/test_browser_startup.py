"""Smoke-test frontend startup in a real browser when Chromium is available."""

import json
import os
import shutil
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

STATIC = Path(__file__).resolve().parent.parent / "static"


def browser_path():
    for name in ("chromium", "chromium-browser", "google-chrome", "msedge", "chrome"):
        if found := shutil.which(name):
            return found
    for root in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")):
        if root:
            for relative in (Path("Microsoft/Edge/Application/msedge.exe"), Path("Google/Chrome/Application/chrome.exe")):
                candidate = Path(root) / relative
                if candidate.is_file():
                    return str(candidate)
    return None


BROWSER = browser_path()


@pytest.mark.skipif(BROWSER is None, reason="Chromium-based browser is not installed")
@pytest.mark.parametrize("mode", ["server", "static"])
@pytest.mark.parametrize("language", ["lv", "lt"])
@pytest.mark.parametrize("schema", [3, 4])
def test_map_and_refresh_button_start(mode, language, schema, tmp_path):
    status = {
        "window": {"from": "2000-01-01", "to": "2099-12-31"},
        "sync": {"running": False, "done": 0, "total": 0},
        "last_success_at": "2026-01-01T00:00:00Z",
        "last_run": None,
    }
    competitions = {
        "items": [], "series": [], "count": 0, "visible_total": 0,
        "distance_kind": "straight_line", "has_home": False,
        "excluded_unknown": {"registration": 0, "duration": 0, "distance": 0},
        "driving_status": "disabled", "without_location": 0,
    }
    export = {"schema_version": 3, "generated_at": "2026-01-01T00:00:00Z", "window": status["window"], "competitions": []}
    if schema == 4:
        empty = {"generated_at": None, "window": None, "last_run_status": None, "competitions": []}
        countries = {country: dict(empty) for country in ("FI", "EE", "LV", "LT", "FR")}
        countries["FR"] = {
            "generated_at": "2026-01-01T00:00:00Z", "window": status["window"], "last_run_status": "error",
            "competitions": [{"id": 1, "name": "France", "date_start": "2099-01-01", "lat": 48.8, "lng": 2.3}],
        }
        export = {"schema_version": 4, "countries": countries}
    probe = b"""
        const check = () => {
          const mapNode = document.querySelector('#map');
          const button = document.querySelector('#refresh-btn');
          const rect = button.getBoundingClientRect();
          if (mapNode.classList.contains('leaflet-container') && mapNode.querySelector('.leaflet-map-pane') &&
              document.querySelector('#status-slot').contains(button) &&
              getComputedStyle(button).visibility === 'visible' && rect.width > 0 && rect.height > 0 &&
              document.querySelector('#result-summary').textContent.includes('0/0')) {
            const select = document.querySelector('#language-select');
            document.addEventListener('i18n:changed', async () => {
              let countryOk = true;
              if ('MODE' === 'static' && SCHEMA === 4) {
                const fr = await LocalApi.request('/api/competitions?country_code=FR');
                const fi = await LocalApi.request('/api/competitions?country_code=FI');
                const status = await LocalApi.request('/api/status?country_code=FR');
                countryOk = fr.items.length === 1 && fr.items[0].name === 'France' &&
                  !fr.items[0].coords_suspicious && fi.items.length === 0 && status.last_run.status === 'error';
              }
              const samples = [['FI', 60.17, 24.94], ['EE', 59.44, 24.75],
                ['LV', 56.95, 24.11], ['LT', 54.69, 25.28], ['FR', 48.86, 2.35],
                ['FR', -21.12, 55.53]];
              const coordinatesOk = samples.every(([country_code, lat, lng]) => {
                const row = { id: 1, name: 'Test', date_start: '2099-01-01', lat, lng };
                return !Core.buildView(row, new Date(), null, { country_code }).coords_suspicious &&
                  Core.buildView({ ...row, lat: 0, lng: 0 }, new Date(), null, { country_code }).coords_suspicious;
              });
              if (document.documentElement.lang === 'LANGUAGE' &&
                  localStorage.getItem('fgkisat.language') === 'LANGUAGE' &&
                  select.getAttribute('aria-label') === I18n.t('language.label') &&
                  button.textContent === I18n.t('common.refresh') && coordinatesOk && countryOk) {
                const picker = document.querySelector('#country-picker');
                if ('MODE' === 'static' && SCHEMA === 3) {
                  if (picker.hidden) document.documentElement.dataset.startup = 'ok';
                  return;
                }
                if (picker.hidden) return;
                const countrySelect = document.querySelector('#country-select');
                countrySelect.value = 'FR';
                countrySelect.dispatchEvent(new Event('change'));
                const verify = () => {
                  const center = map.getCenter();
                  const summary = document.querySelector('#result-summary').textContent;
                  const expected = 'MODE' === 'static' && SCHEMA === 4 ? '1/1' : '0/0';
                  if (localStorage.getItem('fgkisat.country') === 'FR' &&
                      center.lat > 45 && center.lat < 50 && center.lng > 1 && center.lng < 4 &&
                      summary.includes(expected)) {
                    countrySelect.value = 'EE';
                    countrySelect.dispatchEvent(new Event('change'));
                    const verifyEmpty = () => {
                      const next = map.getCenter();
                      if (localStorage.getItem('fgkisat.country') === 'EE' && next.lat > 58 && next.lat < 60 &&
                          next.lng > 24 && next.lng < 27 && document.querySelector('#result-summary').textContent.includes('0/0'))
                        document.documentElement.dataset.startup = 'ok';
                      else setTimeout(verifyEmpty, 100);
                    };
                    verifyEmpty();
                  } else setTimeout(verify, 100);
                };
                verify();
              }
            }, { once: true });
            select.value = 'LANGUAGE';
            select.dispatchEvent(new Event('change'));
          } else {
            setTimeout(check, 100);
          }
        };
        check();
    """.replace(b"LANGUAGE", language.encode()).replace(b"MODE", mode.encode()).replace(b"SCHEMA", str(schema).encode())

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def reply(self, data, content_type):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/":
                html = (STATIC / "index.html").read_bytes().replace(b"</body>", b'<script src="test-probe.js"></script></body>')
                return self.reply(html, "text/html; charset=utf-8")
            if path == "/test-probe.js":
                return self.reply(probe, "text/javascript")
            if path == "/config.js":
                return self.reply(f'window.APP_CONFIG = {{ mode: "{mode}" }};'.encode(), "text/javascript")
            data = {"/api/status": status, "/api/home": None, "/api/competitions": competitions, "/data/competitions.json": export}
            if path in data:
                return self.reply(json.dumps(data[path]).encode(), "application/json")
            return super().do_GET()

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(STATIC)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = subprocess.run(
            [BROWSER, "--headless", "--disable-gpu", "--no-sandbox", "--no-first-run",
             "--disable-background-networking", "--host-resolver-rules=MAP tile.openstreetmap.org ~NOTFOUND",
             f"--user-data-dir={tmp_path / 'browser'}", "--virtual-time-budget=5000", "--dump-dom",
             f"http://127.0.0.1:{server.server_port}/"],
            capture_output=True, encoding="utf-8", errors="replace", timeout=60,
        )
        assert result.returncode == 0, result.stderr
        assert 'data-startup="ok"' in result.stdout, result.stderr
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
