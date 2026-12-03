"""Istemci tanilama gunlugu.

Amac: bir ogrenci "atildim" dediginde ne oldugunu tahmin etmek yerine bilmek. Her calistirma
icin ayri bir dosya yazilir; icinde hangi olayin (pencere, dugme, zamanlayici, sunucu istegi,
sinyal) hangi zamanda ve kimin tarafindan (ogrenci / zamanlayici / sistem) tetiklendigi vardir.

KAYDEDILMEZ (bilerek): yazilan metin ve tus icerikleri, parolalar, token'lar, Guacamole
adresindeki token, sunucuya giden istek govdeleri. Tuslardan yalnizca Tab/Esc/F tuslari,
Alt/Meta kombinasyonlari ve Ctrl+Q/W adlari kaydedilir; geri kalan girdi sadece sayilir.

Zaman damgalari UTC'dir (sunucu saati America/New_York).
Log yazmak uygulamayi ASLA bozmamali: buradaki her sey hata yutar.
"""
import atexit
import faulthandler
import logging
import os
import platform
import sys
import tempfile
import threading
import time
import uuid
from logging.handlers import RotatingFileHandler
from urllib.parse import urlsplit

import requests

CLIENT_VERSION = "2026-11-24-uploadlogs1"   # hangi surumun calistigini loglardan ogrenmek icin
# Gunlukler ASLA silinmez (arastirma verisi: ogrencilerden toplanacak). Tek calistirmanin dosyasi
# MAX_LOG_BYTES'i asarsa .1, .2 ... diye devam eder; bunlar da silinmez (en fazla MAX_LOG_PARTS parca).
MAX_LOG_BYTES = 5_000_000
MAX_LOG_PARTS = 1000
# Sunucu cevabindan yalnizca bu alanlar loglanir (url, token, liste gibi hassas/buyuk alanlar degil)
_LOGGED_FIELDS = ("status", "detail", "server_status", "log_reg_id", "guac")
SLOW_REQUEST_SECONDS = 3.0

log = logging.getLogger("jetstream")
log.setLevel(logging.INFO)
log.propagate = False
log.addHandler(logging.NullHandler())   # setup_logging cagrilmazsa (testler) hicbir sey yazilmaz

_session_id = uuid.uuid4().hex[:6]
_log_path = None
_crash_file = None


class _UtcFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        return "%s.%03dZ" % (time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(record.created)), int(record.msecs))


def log_dir():
    """Log klasoru: istemcinin kendi klasorundeki logs\\ (exe ise exe'nin yanindaki logs\\).
    JETSTREAM_LOG_DIR ortam degiskeni ile degistirilebilir."""
    override = os.environ.get("JETSTREAM_LOG_DIR")
    if override:
        return override
    if getattr(sys, "frozen", False):
        base = os.path.dirname(os.path.abspath(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "logs")


def setup_logging():
    """Dosya log'unu ve cokme kayitlarini ac. Birden cok kez cagrilabilir. Log dosyasinin yolunu doner."""
    global _log_path, _crash_file
    if _log_path:
        return _log_path
    for directory in (log_dir(), os.path.join(os.path.expanduser("~"), "JetstreamClientLogs"),
                      os.path.join(tempfile.gettempdir(), "JetstreamClientLogs")):
        try:
            os.makedirs(directory, exist_ok=True)
            name = "client_%s_pid%d.log" % (time.strftime("%Y%m%d_%H%M%S", time.gmtime()), os.getpid())
            path = os.path.join(directory, name)
            handler = RotatingFileHandler(path, maxBytes=MAX_LOG_BYTES, backupCount=MAX_LOG_PARTS, encoding="utf-8")
            handler.setFormatter(_UtcFormatter("%(asctime)s [" + _session_id + "] %(levelname)-7s %(message)s"))
            log.addHandler(handler)
            _log_path = path
            break
        except Exception:
            continue
    if not _log_path:
        return None

    # Python/Qt'nin yakalayamadigi yerel cokmeler (segfault vb.) icin ayri dosya; bos kalirsa kapanista silinir
    try:
        _crash_file = open(_log_path + ".crash", "a", encoding="utf-8")
        faulthandler.enable(file=_crash_file, all_threads=True)
    except Exception:
        _crash_file = None
    atexit.register(_at_exit)

    log.info("=== Jetstream client starting === version=%s pid=%d", CLIENT_VERSION, os.getpid())
    log.info("times are UTC (this computer's offset: %s); log file: %s", time.strftime("%z"), _log_path)
    log.info("python=%s os=%s frozen=%s", sys.version.split()[0], platform.platform(), bool(getattr(sys, "frozen", False)))
    try:
        ram = _total_ram_mb()
        log.info("device: client=desktop ram_mb=%s cpu_cores=%s machine=%s", ram if ram else "?",
                 os.cpu_count() or "?", platform.machine() or "?")
    except Exception:
        pass
    try:
        from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR
        log.info("PyQt6=%s Qt=%s", PYQT_VERSION_STR, QT_VERSION_STR)
    except Exception:
        pass
    return _log_path


def _at_exit():
    try:
        log.info("process exit (normal)")
        if _crash_file:
            _crash_file.flush()
            size = os.path.getsize(_crash_file.name)
            faulthandler.disable()
            _crash_file.close()
            if size == 0:
                os.remove(_crash_file.name)
    except Exception:
        pass


def _total_ram_mb():
    """Bilgisayarin toplam bellegi (MB); okunamazsa None."""
    try:
        if sys.platform.startswith("win"):
            import ctypes

            class _MemStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            st = _MemStatus()
            st.dwLength = ctypes.sizeof(_MemStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return int(st.ullTotalPhys // (1024 * 1024))
            return None
        if sys.platform == "darwin":
            import subprocess
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout
            return int(int(out.strip()) // (1024 * 1024))
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) // 1024
    except Exception:
        pass
    return None


def log_screen_info(app):
    """Ekran cozunurlugu ve olcegi (QApplication olustuktan sonra cagrilir)."""
    try:
        screen = app.primaryScreen()
        size = screen.size()
        log.info("screen: %dx%d scale=%.2f screens=%d", size.width(), size.height(),
                 screen.devicePixelRatio(), len(app.screens()))
    except Exception:
        pass


# --- GUNLUKLERI TOPLA ---
_current_user = None


def set_user(username):
    """Zip dosyasinin adinda kullanilacak kullanici adi (giris denemesinde ayarlanir)."""
    global _current_user
    _current_user = username


def _log_dirs():
    return [log_dir(), os.path.join(os.path.expanduser("~"), "JetstreamClientLogs"),
            os.path.join(tempfile.gettempdir(), "JetstreamClientLogs")]


def collect_logs_zip(dest_dir=None):
    """Tum gunluk dosyalarini (her calistirma, parcalari ve .crash dosyalari) tek zip'te toplar.

    Ad: <kullanici>_<UTC zaman damgasi>.zip ; yer: dest_dir, verilmezse Indirilenler (yoksa ana klasor).
    (zip yolu, dosya sayisi) doner. Gunlukler silinmez ve degistirilmez; zip yalnizca kopyadir."""
    import re
    import zipfile
    for h in log.handlers:
        try:
            h.flush()
        except Exception:
            pass
    user = re.sub(r"[^A-Za-z0-9._-]", "_", (_current_user or "unknown").strip()) or "unknown"
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    if dest_dir is None:
        home = os.path.expanduser("~")
        dest_dir = os.path.join(home, "Downloads")
        if not os.path.isdir(dest_dir):
            dest_dir = home
    zip_path = os.path.join(dest_dir, "%s_%s.zip" % (user, stamp))
    count = 0
    seen = set()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for directory in _log_dirs():
            if not os.path.isdir(directory):
                continue
            for name in sorted(os.listdir(directory)):
                if not name.startswith("client_"):
                    continue
                path = os.path.join(directory, name)
                if not os.path.isfile(path) or name in seen:
                    continue
                seen.add(name)
                zf.write(path, arcname=name)
                count += 1
    log.info("logs collected: %d files -> %s", count, zip_path)
    return zip_path, count


UPLOAD_TIMEOUT = 60


def upload_logs(baseurl, token):
    """Tum gunlukleri zip'leyip servise gonderir (POST /logs/upload, login token ile). (basarili_mi, aciklama) doner.

    Zip gecici klasorde olusturulur ve gonderimden sonra silinir; asil gunluklere dokunulmaz.
    Arayuz is parcaciginda CAGIRMAYIN (ag istegi): arka plan is parcacigi kullanin."""
    if not token:
        return False, "not logged in"
    tmp_dir = tempfile.mkdtemp(prefix="jetstream_upload_")
    zip_path = None
    try:
        zip_path, count = collect_logs_zip(dest_dir=tmp_dir)
        url = baseurl.rstrip("/") + "/logs/upload"
        t0 = time.monotonic()
        with open(zip_path, "rb") as f:
            r = requests.post(url, data={"token": token, "client": "student-desktop", "client_version": CLIENT_VERSION},
                              files={"logs": (os.path.basename(zip_path), f, "application/zip")}, timeout=UPLOAD_TIMEOUT)
        try:
            data = r.json()
        except Exception:
            log.warning("logs upload: NOT JSON (http %s) after %.2fs", r.status_code, time.monotonic() - t0)
            return False, "server error (http %s)" % r.status_code
        if data.get("status") == 1:
            log.info("logs uploaded: %d files, %s bytes -> %s (%.2fs)", count, data.get("size"), data.get("file"), time.monotonic() - t0)
            return True, str(data.get("file"))
        detail = str(data.get("detail"))[:200]
        log.warning("logs upload rejected: %s", detail)
        return False, detail
    except Exception as e:
        log.warning("logs upload FAILED: %s: %s", type(e).__name__, str(e)[:200])
        return False, "%s" % type(e).__name__
    finally:
        try:
            if zip_path and os.path.exists(zip_path):
                os.remove(zip_path)
            os.rmdir(tmp_dir)
        except Exception:
            pass


# Kullanicinin "gunlukleri otomatik gonder" tercihi (kalici)
def auto_send_enabled():
    try:
        from PyQt6.QtCore import QSettings
        return QSettings("CradleLab", "JetstreamClient").value("auto_send_logs", False, type=bool)
    except Exception:
        return False


def set_auto_send(enabled):
    try:
        from PyQt6.QtCore import QSettings
        QSettings("CradleLab", "JetstreamClient").setValue("auto_send_logs", bool(enabled))
        log.info("auto-send logs %s", "ENABLED" if enabled else "disabled")
    except Exception:
        pass


def show_in_folder(path):
    """Dosyanin bulundugu klasoru dosya yoneticisinde acar (mumkunse dosya secili)."""
    import subprocess
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path)])
    except Exception:
        pass


def collect_logs_ui(parent):
    """'Collect logs' dugmesi: zip'i olusturur, kullaniciya ne yapacagini soyler ve klasoru acar."""
    from PyQt6.QtWidgets import QMessageBox
    log.info("USER CLICK: Collect logs")
    try:
        zip_path, count = collect_logs_zip()
    except Exception as e:
        log.error("collecting logs failed: %s: %s", type(e).__name__, str(e)[:200])
        QMessageBox.critical(parent, "Collect logs", "The log files could not be collected:\n%s" % e)
        return
    QMessageBox.information(parent, "Collect logs",
        "%d log files were saved into:\n\n%s\n\nPlease upload this file where your instructor asked "
        "(for example, with the survey)." % (count, zip_path))
    show_in_folder(zip_path)


def install_excepthook():
    """Yakalanmamis hatalari logla ve uygulamayi dusurme.

    PyQt6 varsayilan sys.excepthook ile bir slot/sanal metotta yakalanmamis hata gorurse uygulamayi
    abort eder (pencere sessizce yok olur, set_passive gitmez, oturum active=1 kalir). Ozel bir
    excepthook kurulunca PyQt onu cagirir ve uygulama calismaya devam eder."""
    def hook(exc_type, exc, tb):
        try:
            log.error("UNHANDLED EXCEPTION (application keeps running)", exc_info=(exc_type, exc, tb))
        except Exception:
            pass
        try:
            if sys.stderr:
                sys.__excepthook__(exc_type, exc, tb)
        except Exception:
            pass

    sys.excepthook = hook
    try:
        threading.excepthook = lambda args: hook(args.exc_type, args.exc_value, args.exc_traceback)
    except Exception:
        pass


def safe_url(url):
    """Adresin token tasiyan kisimlarini (sorgu ve '?' sonrasi) atip kisa bir ozet verir."""
    try:
        u = urlsplit(str(url))
        if u.scheme in ("data", "about", "javascript", ""):
            return (u.scheme or "?") + ":..."
        fragment = u.fragment.split("?")[0]
        return "%s://%s%s%s" % (u.scheme, u.netloc, u.path, ("#" + fragment) if fragment else "")
    except Exception:
        return "<unparseable url>"


def _endpoint(url):
    try:
        path = urlsplit(str(url)).path.strip("/")
        return path or "login"
    except Exception:
        return "?"


def api_post(url, payload, timeout):
    """requests.post + JSON ayristirma + gunluk (adres sonu, sure, status/detail).

    Cevabin ayristirilmis halini (dict) doner; ag hatasi ya da JSON olmayan cevapta istisna firlatir
    (cagiranlarin mevcut hata isleme davranisi degismez). Istek govdesi ve token ASLA yazilmaz."""
    ep = _endpoint(url)
    t0 = time.monotonic()
    try:
        response = requests.post(url, json=payload, timeout=timeout)
    except Exception as e:
        log.warning("POST %s FAILED after %.2fs (timeout=%ss): %s: %s",
                    ep, time.monotonic() - t0, timeout, type(e).__name__, str(e)[:200])
        raise
    elapsed = time.monotonic() - t0
    try:
        data = response.json()
    except Exception as e:
        log.warning("POST %s -> NOT JSON after %.2fs (http %s): %s",
                    ep, elapsed, getattr(response, "status_code", "?"), type(e).__name__)
        raise
    try:
        if isinstance(data, dict):
            fields = " ".join("%s=%s" % (k, str(data[k])[:160]) for k in _LOGGED_FIELDS if k in data)
        else:
            fields = "(response is %s)" % type(data).__name__
        slow = " SLOW" if elapsed >= SLOW_REQUEST_SECONDS else ""
        log.log(logging.WARNING if slow else logging.INFO, "POST %s -> %s %.2fs%s", ep, fields, elapsed, slow)
    except Exception:
        pass
    return data
