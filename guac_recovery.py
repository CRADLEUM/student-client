"""Uzak masaustu sayfasi (Guacamole) bozulursa oturumu KAPATMADAN yeniden baglanir.

Neden: oturum acikken Guacamole sayfasi bazen Exosphere'in "ERROR / An error has occurred and this action
cannot be completed" sayfasina duser (ag kopmasi, web oturumunun dusmesi vb.). Masaustu oturumu (VNC) bu sirada
saglamdir; yeniden baglaninca ayni pencereler geri gelir. Eskiden ogrencinin elinde tek cikis X'ti: o da guvenli
kapanis demek, yani VM kapanir ve acik pencereler gider.

Akis (her denemede ONCE ayni sayfa, olmazsa YENI baglanti adresi):
  1. Sayfa hata verirse (hata sayfasi metni, istemci gorunumunun kaybolmasi ya da yukleme hatasi) hemen
     ilk deneme baslar.
  2. Deneme = ayni adresi yeniden yukle; VERIFY_SECONDS icinde duzelmezse sunucudan yeni adres al
     (/server/status ile VM'in hala ACTIVE oldugunu dogrula, sonra /server/open reconnect=1 ile ayni oturum
     satirindan taze Guacamole adresi) ve onu yukle. Yeni oturum satiri ACILMAZ, VM kapatilmaz.
  3. Basarisiz denemeler arasi RETRY_SECONDS (3 dk) beklenir; en fazla MAX_ATTEMPTS (3) deneme.
  4. Hepsi basarisiz olursa pencere GUVENLI KAPANIS YAPILMADAN (shutdown/shelve ve set_passive GONDERILMEDEN)
     kapanir: sunucu oturumu kendi suresiyle dolar, watchdog yaklasik 15 dk sonra toplar. Ogrenci bu surede
     uygulamada Desktop'a tekrar basarsa AYNI masaustunu bulur.
  Beklerken pencerenin ustunde uyari cubugu: "Retry now" ve "Close session" (guvenli kapanis).

Gunluge adres (token) ve parola ASLA yazilmaz.
"""
import threading
import time

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal

try:
    from client_log import log, api_post
except ImportError:  # arastirma istemcisinde client_log.py yok: ayni arayuzde yedek
    import logging
    import requests

    log = logging.getLogger("jetstream")
    if not log.handlers:
        _handler = logging.StreamHandler()   # konsol; pencere modunda stderr yoksa sessizce atlanir
        _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(_handler)
    log.setLevel(logging.INFO)

    def api_post(url, payload, timeout):
        return requests.post(url, json=payload, timeout=timeout).json()

# Zamanlamalar (saniye / ms). Testlerde kucultulur.
PROBE_INTERVAL_MS = 5000        # sayfa kontrol araligi
TICK_MS = 1000                  # kurtarma sirasinda geri sayim / dogrulama araligi
CONFIRM_PROBES = 2              # sorun bu kadar ARDISIK kontrolde gorulurse kurtarma baslar
STARTUP_GRACE_SECONDS = 60      # istemci gorunumu hic gelmediyse ne kadar beklenir
VERIFY_SECONDS = 20             # bir adimdan sonra sayfa bu surede duzelmediyse adimi basarisiz say
RETRY_SECONDS = 180             # basarisiz denemeler arasi bekleme (3 dk)
MAX_ATTEMPTS = 3                # en fazla deneme sayisi
OPEN_TIMEOUT = 15               # sunucu istekleri icin zaman asimi
RELOAD_DELAY_MS = 200           # ayni adrese donmeden once bos sayfa (fragment-only gezinti yeniden yuklemez)

ERROR_TEXT = "An error has occurred and this action cannot be completed"
TOKEN_DETAILS = ("token expired", "empty login token", "error checking your token")

# "error-page": Guacamole/Exosphere hata sayfasi | "client": istemci gorunumu (canvas) var | "other": ikisi de degil
PROBE_JS = """
(function () {
  try {
    var body = document.body;
    var text = body ? (body.innerText || "") : "";
    if (text.indexOf("%s") !== -1) { return "error-page"; }
    if (document.querySelector(".client-view, .displayOuter, guac-client, canvas")) { return "client"; }
    return "other";
  } catch (e) { return "probe-error"; }
})()
""" % ERROR_TEXT


class GuacRecovery(QObject):
    link_ready = pyqtSignal(object)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.enabled = False
        self.state = "watching"   # watching | verifying | fetching | waiting | gave_up
        self.step = None          # "same-url" | "new-link"
        self.attempt = 0
        self._stopped = False
        self._seen_client = False
        self._bad = 0
        self._started = time.monotonic()
        self._verify_deadline = 0.0
        self._next_at = 0.0
        self._probe_timer = None
        self._tick_timer = None

    # ------------------------------------------------------------------ yasam dongusu

    def start(self):
        url = str(getattr(self.window, "url", "") or "")
        # about:blank / data: (testler) icin kapali
        self.enabled = url.startswith(("http://", "https://"))
        if not self.enabled:
            log.info("page recovery: not active (the page is not an http(s) address)")
            return
        self.link_ready.connect(self._on_link_ready)
        self._started = time.monotonic()
        self._probe_timer = QTimer(self)
        self._probe_timer.timeout.connect(self._probe)
        self._probe_timer.start(PROBE_INTERVAL_MS)
        self._tick_timer = QTimer(self)
        self._tick_timer.timeout.connect(self._tick)
        log.info("page recovery: watching the remote desktop page (up to %d attempts, %ds apart)", MAX_ATTEMPTS, RETRY_SECONDS)

    def stop(self):
        self._stopped = True
        for timer in (self._probe_timer, self._tick_timer):
            try:
                if timer is not None:
                    timer.stop()
            except Exception:
                pass

    def _window_busy(self):
        w = self.window
        # guvenli kapanis (kutu acik) suruyorsa sayfayi yoklama
        return bool(getattr(w, "_close_in_progress", False) or getattr(w, "_closing", False)
                    or getattr(w, "_polling_dialog", None) is not None)

    # ------------------------------------------------------------------ sayfa kontrolu

    def _probe(self):
        if self._stopped or self._window_busy():
            return
        browser = getattr(self.window, "browser", None)
        if browser is None:
            return
        try:
            page = browser.page()
            try:
                page.runJavaScript(PROBE_JS, self._on_probe)
            except TypeError:
                page.runJavaScript(PROBE_JS, 0, self._on_probe)
        except Exception as e:
            log.warning("page recovery: could not probe the page: %s: %s", type(e).__name__, str(e)[:120])

    def _on_probe(self, result):
        if self._stopped or self._window_busy():
            return
        now = time.monotonic()
        if result == "client":
            if not self._seen_client:
                log.info("page recovery: the remote desktop view is up")
            self._seen_client = True
            self._bad = 0
        elif result == "error-page" or (result == "other" and (self._seen_client or now - self._started > STARTUP_GRACE_SECONDS)):
            self._bad += 1
        # baska (None, probe-error, acilista henuz yuklenen sayfa): sayac degismez

        if self.state == "watching":
            if self._bad >= CONFIRM_PROBES:
                self._begin("the page shows %s" % ("the error page" if result == "error-page" else "no remote desktop view"))
        elif self.state in ("verifying", "waiting"):
            if result == "client":
                self._recovered()

    def on_load_finished(self, ok):
        """Pencere, QWebEngineView.loadFinished'i buraya iletir."""
        if self._stopped or not self.enabled or ok:
            return
        if self.state == "watching":
            log.warning("page recovery: the page failed to load (network error)")
            self._begin("the page failed to load")

    # ------------------------------------------------------------------ kurtarma

    def _begin(self, reason):
        self.state = "verifying"
        self.attempt = 0
        log.warning("PAGE RECOVERY started: %s. The server session is NOT closed; will try up to %d times.", reason, MAX_ATTEMPTS)
        self._tick_timer.start(TICK_MS)
        self._next_attempt()

    def _next_attempt(self):
        self.attempt += 1
        self.step = "same-url"
        log.info("PAGE RECOVERY attempt %d/%d: reloading the same page", self.attempt, MAX_ATTEMPTS)
        self._banner("Connection to the remote desktop was lost. Reconnecting (attempt %d/%d)..." % (self.attempt, MAX_ATTEMPTS))
        self._navigate(self.window.url)
        self._begin_verify()

    def _begin_verify(self):
        self.state = "verifying"
        self._verify_deadline = time.monotonic() + VERIFY_SECONDS
        self._bad = 0

    def _verify_failed(self):
        if self.step == "same-url":
            log.warning("PAGE RECOVERY attempt %d/%d: the same page did not come back; asking the server for a new link",
                        self.attempt, MAX_ATTEMPTS)
            self._fetch_link()
        else:
            self._attempt_failed("the new link did not load either")

    def _attempt_failed(self, why):
        log.warning("PAGE RECOVERY attempt %d/%d failed: %s", self.attempt, MAX_ATTEMPTS, why)
        if self.attempt >= MAX_ATTEMPTS:
            self._give_up("all %d attempts failed" % MAX_ATTEMPTS)
            return
        self.state = "waiting"
        self._next_at = time.monotonic() + RETRY_SECONDS
        self._update_waiting_banner()

    def retry_now(self):
        """Uyari cubugundaki 'Retry now' dugmesi: bekleme suresini atla, siradaki denemeyi hemen yap."""
        if self._stopped or self.state != "waiting":
            return
        log.info("PAGE RECOVERY: the user asked to retry now")
        self._next_attempt()

    def _recovered(self):
        log.info("PAGE RECOVERY succeeded on attempt %d/%d (%s)", self.attempt, MAX_ATTEMPTS, self.step)
        self.state = "watching"
        self.attempt = 0
        self.step = None
        self._bad = 0
        try:
            self._tick_timer.stop()
        except Exception:
            pass
        self._banner(None)

    def _give_up(self, why):
        log.error("PAGE RECOVERY GAVE UP: %s. The window closes WITHOUT a secure close; the server session is left to "
                  "expire and the watchdog collects it (about 15 minutes).", why)
        self.state = "gave_up"
        self.stop()
        self._banner(None)
        try:
            self.window._recovery_gave_up(why)
        except Exception as e:
            log.error("page recovery: closing the window failed: %s: %s", type(e).__name__, str(e)[:120])

    def _tick(self):
        if self._stopped or self._window_busy():
            return
        now = time.monotonic()
        if self.state == "verifying":
            if now >= self._verify_deadline:
                self._verify_failed()
            else:
                self._probe()   # duzeldiyse hemen fark et
        elif self.state == "waiting":
            if now >= self._next_at:
                self._next_attempt()
            else:
                self._update_waiting_banner()

    def _update_waiting_banner(self):
        remaining = max(0, int(self._next_at - time.monotonic() + 0.999))
        m, s = divmod(remaining, 60)
        self._banner("Could not reconnect (attempt %d/%d). Trying again in %d:%02d." % (self.attempt, MAX_ATTEMPTS, m, s), show_retry=True)

    # ------------------------------------------------------------------ yeni baglanti adresi

    def _fetch_link(self):
        """Sunucudan taze Guacamole adresi al (ayri is parcaciginda; arayuz donmasin)."""
        self.step = "new-link"
        self.state = "fetching"
        self._banner("Getting a new connection (attempt %d/%d)..." % (self.attempt, MAX_ATTEMPTS))
        w = self.window
        password = getattr(w, "password", None)
        if not password or not getattr(w, "token", None) or not getattr(w, "server_info", None):
            self._attempt_failed("no saved login to ask the server for a new link")
            return
        server_info = w.server_info
        base = w.baseurl
        token = w.token
        login_id = w.login_id
        conn_type = getattr(w, "conn_type", "desktop")

        def work():
            try:
                # VM hala calisiyor mu? Calismiyorsa open BASLATMAZ (reconnect, ACTIVE olmayan VM'i acmaya kalkar).
                st = api_post(base + "/server/status", {"token": token, "server_id": server_info["os_id"]}, OPEN_TIMEOUT)
                code = st.get("status") if isinstance(st, dict) else None
                if code in (2, 3):
                    self.link_ready.emit({"kind": "gone", "status": code})
                    return
                if code != 1 or (server_info.get("guac") == 1 and not st.get("guac")):
                    self.link_ready.emit({"kind": "not-ready", "status": code})
                    return
                payload = {"token": token, "server_id": server_info["os_id"], "reg_id": login_id, "reconnect": 1,
                           "password": password, "guac": server_info.get("guac", 0), "type": conn_type}
                data = api_post(base + "/server/open", payload, OPEN_TIMEOUT)
                self.link_ready.emit({"kind": "open", "data": data})
            except Exception as e:
                self.link_ready.emit({"kind": "error", "error": e})

        threading.Thread(target=work, daemon=True, name="jetstream-recovery").start()

    def _on_link_ready(self, result):
        if self._stopped or self.state != "fetching":
            return
        kind = result.get("kind")
        if kind == "error":
            self._attempt_failed("the request failed (%s)" % type(result["error"]).__name__)
            return
        if kind == "gone":
            self._give_up("the server is no longer running (status %s); the desktop session is gone" % result.get("status"))
            return
        if kind == "not-ready":
            self._attempt_failed("the server is not ready yet (status %s)" % result.get("status"))
            return
        data = result.get("data")
        if not isinstance(data, dict) or data.get("status") != 1 or not data.get("url"):
            detail = str(data.get("detail", "")) if isinstance(data, dict) else ""
            if any(t in detail.lower() for t in TOKEN_DETAILS):
                self._give_up("the login has expired")
            else:
                self._attempt_failed("the server did not give a link (status=%s)" % (data.get("status") if isinstance(data, dict) else "?"))
            return
        new_id = data.get("log_reg_id")
        if new_id and new_id != self.window.login_id:
            log.warning("page recovery: the server answered with a different login id (%s -> %s); using the new one", self.window.login_id, new_id)
            self.window.login_id = new_id
        log.info("PAGE RECOVERY attempt %d/%d: got a new link, loading it", self.attempt, MAX_ATTEMPTS)
        self.window.url = data["url"]
        self._navigate(data["url"])
        self._begin_verify()

    # ------------------------------------------------------------------ yardimcilar

    def _navigate(self, url):
        browser = getattr(self.window, "browser", None)
        if browser is None:
            return
        # Ayni adres yalnizca fragment ile (#/client/...) ayriliyorsa setUrl yeniden yuklemez: once bos sayfa.
        browser.setUrl(QUrl("about:blank"))
        QTimer.singleShot(RELOAD_DELAY_MS, lambda: self._load(url))

    def _load(self, url):
        if self._stopped:
            return
        browser = getattr(self.window, "browser", None)
        if browser is not None:
            browser.setUrl(QUrl(url))

    def _banner(self, text, show_retry=False):
        try:
            self.window._recovery_banner(text, show_retry)
        except Exception:
            pass
