
import sys
import time
import requests
import uuid


from PyQt6 import sip
import threading
from PyQt6.QtCore import Qt ,QTimer, QObject, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QWidget, QMainWindow, QVBoxLayout,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QMessageBox,QTableWidget, QTableWidgetItem ,QHeaderView, QCheckBox
)
from vnc import JetstreamClient, REQUEST_TIMEOUT
from client_log import log, api_post, collect_logs_ui, upload_logs, auto_send_enabled, set_auto_send


class _UploadSignals(QObject):
    """Arka plan gonderim is parcacigindan arayuze sonuc tasir (Qt nesnelerine yalnizca arayuz is parcacigi dokunur)."""
    finished = pyqtSignal(bool, str, bool)

# Sunucu hazirlanirken (unshelve/start) en fazla bu kadar bekle (saniye). Sure dolarsa beklemeyi birakir,
# kullaniciya bildirir ve hic acilmamis oturum satirini set_passive ile kapatir.
PREPARE_TIMEOUT_SECONDS = 480   # 8 dakika


class MainWindow(QMainWindow):
    def __init__(self, token,baseurl,password):
        super().__init__()
        self.token = token  
        self.setWindowTitle("Jetstream Panel")
        self.resize(600, 500) 
        self.baseurl = baseurl
        self.password = password
        self.vnc = None              # acik Desktop/SSH penceresi (en fazla bir tane)
        self._polling_dialog = None  # sunucu hazirlanirken gosterilen "Preparing Server" kutusu
        self._polling_timer = None
        self._prepare_started = 0    # hazirlama beklemesinin basladigi an (time.monotonic)
        self._prepare_login_id = None  # hazirlanirken acilmis, henuz kullanilmamis oturum satiri

        central_widget = QWidget()
        self.main_layout = QVBoxLayout(central_widget)
        
        welcome_label = QLabel("Welcome to Jetstream Client!")
        welcome_label.setStyleSheet("font-size: 20px; font-weight: bold; color: #2c3e50;")
        welcome_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.main_layout.addWidget(welcome_label)
        
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["Server Name", "OS ID", "Status", "Connect"])
        

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch) 
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        
        self.main_layout.addWidget(self.table)

        # Gunlukleri topla: tum gunluk dosyalarini <kullanici>_<zaman>.zip olarak Indirilenler'e koyar.
        # Kutu isaretliyse zip ayrica servise gonderilir (/logs/upload, login token ile) ve her oturum penceresi
        # kapandiginda gunlukler arka planda kendiliginden gonderilir.
        logs_row = QHBoxLayout()
        logs_row.addStretch(1)
        self.auto_send_box = QCheckBox("Send logs to the server automatically")
        self.auto_send_box.setToolTip("When checked, your log files are sent to the course server after each "
                                      "session and when you press Collect logs")
        self.auto_send_box.setChecked(auto_send_enabled())
        self.auto_send_box.toggled.connect(set_auto_send)
        logs_row.addWidget(self.auto_send_box)
        self.collect_logs_btn = QPushButton("Collect logs")
        self.collect_logs_btn.setToolTip("Save all log files of this app into one zip file to send to your instructor")
        self.collect_logs_btn.clicked.connect(self._on_collect_logs)
        logs_row.addWidget(self.collect_logs_btn)
        self.main_layout.addLayout(logs_row)
        self._upload_signals = _UploadSignals()
        self._upload_signals.finished.connect(self._on_upload_finished)
        self._upload_running = False

        self.setCentralWidget(central_widget)
        self.load_servers()

    def load_servers(self):
        url = self.baseurl + "/server/list" 
        payload = {"token": self.token}


        try:

            data = api_post(url, payload, REQUEST_TIMEOUT)
            server_list = data.get("result")            
            self.table.setRowCount(len(server_list))
            
            for row_idx, server in enumerate(server_list):
                self.table.setItem(row_idx, 0, QTableWidgetItem(server["server_name"]))
                self.table.setItem(row_idx, 1, QTableWidgetItem(server["os_id"]))

                staturl = self.baseurl + "/server/status"
                payload = {"token": self.token, "server_id": server["os_id"]}
                statdata = api_post(staturl, payload, REQUEST_TIMEOUT)
                status = statdata.get("server_status", "UNKNOWN")
                self.table.setItem(row_idx, 2, QTableWidgetItem(status))
                
                button_widget = QWidget()
                button_layout = QHBoxLayout(button_widget)
                button_layout.setContentsMargins(5, 2, 5, 2) 
                button_layout.setSpacing(5)
                
                btn_desktop = QPushButton("Desktop")
                btn_desktop.setStyleSheet("background-color: #3498db; color: white; font-weight: bold; padding: 4px 8px;")
                btn_desktop.clicked.connect(lambda checked, s=server: self.handle_desktop(s,open=False,desktop=True))
                
                btn_ssh = QPushButton("SSH")
                btn_ssh.setStyleSheet("background-color: #2ecc71; color: white; font-weight: bold; padding: 4px 8px;")
                btn_ssh.clicked.connect(lambda checked, s=server: self.handle_ssh(s))
                
                button_layout.addWidget(btn_desktop)
                button_layout.addWidget(btn_ssh)
                self.table.setCellWidget(row_idx, 3, button_widget)

                self.table.resizeColumnsToContents()
                
        except Exception as e:
            print(f"Error : {e}")
            log.warning("loading the server list failed: %s: %s", type(e).__name__, str(e)[:200])

    # --- GUNLUKLERI SERVISE GONDERME ---
    def _on_collect_logs(self):
        collect_logs_ui(self)
        if self.auto_send_box.isChecked():
            self._start_upload(show_result=True)

    def _start_upload(self, show_result):
        """Gunlukleri arka planda servise gonderir (arayuz donmasin)."""
        if self._upload_running:
            log.info("logs upload: already running, skipped")
            return
        self._upload_running = True
        token, baseurl, signals = self.token, self.baseurl, self._upload_signals

        def work():
            ok, detail = upload_logs(baseurl, token)
            signals.finished.emit(ok, detail, show_result)

        threading.Thread(target=work, name="logs-upload", daemon=True).start()

    def _on_upload_finished(self, ok, detail, show_result):
        self._upload_running = False
        if not show_result:
            return
        if ok:
            QMessageBox.information(self, "Logs sent", "Your log files were sent to the server.")
        else:
            QMessageBox.warning(self, "Logs not sent",
                "The log files could not be sent to the server (%s).\n"
                "The zip file is still saved on your computer; please upload it as your instructor asked." % detail)

    def _on_session_window_closed(self):
        # Oturum bitti: login token'i birkac dakika daha gecerli; kutu isaretliyse gunlukleri sessizce gonder
        if self.auto_send_box.isChecked():
            log.info("session window closed -> sending logs to the server (auto-send is on)")
            self._start_upload(show_result=False)

    def _has_open_session(self):
        """Kapatilmamis bir Desktop/SSH penceresi var mi?"""
        return (self.vnc is not None
                and not sip.isdeleted(self.vnc)
                and self.vnc.isVisible())

    def handle_desktop(self, server_info,open=False,desktop=False):
        log.info("handle_desktop: %s server=%s (%s) type=%s",
                 "continuing after the server became ready" if open else "USER CLICK",
                 server_info.get("os_id"), server_info.get("server_name"), "desktop" if desktop else "ssh")
        if not open:
            # open=True sunucu hazirlandiktan sonra otomatik gelen devam cagrisidir;
            # open=False ise kullanicinin yeni bir tiklamasidir. Yeni tiklamada:
            # acik pencere varsa ikincisini acma. Yoksa eski pencere closeEvent
            # (set_passive) calismadan yok olur ve oturum active=1 kalir.
            if self._has_open_session():
                log.info("click blocked: a session window is already open")
                QMessageBox.information(self, "Session Already Open",
                    "You already have an open session.\nPlease close it before opening another one.")
                return
            # Sunucu hazirlanirken ikinci tiklama da ayni sorunu ve cift polling'i dogurur.
            if self._polling_dialog is not None:
                log.info("click blocked: a server is already being prepared")
                QMessageBox.information(self, "Server Is Being Prepared",
                    "A server is already being prepared.\nPlease wait until it is ready.")
                return
        url = self.baseurl + "/server/open"
        if desktop : 
            my_type = "desktop"
        else  :
            my_type = "ssh"
        if open :
            reg_id = self.server_login_list
            payload = {"token":self.token , "server_id":server_info["os_id"],"reg_id": reg_id ,"reconnect" :1,"password":self.password,"guac" : server_info["guac"], "type" : my_type}
        else : 
            reg_id = server_info["id"]
            payload = {"token":self.token , "server_id":server_info["os_id"],"reg_id": reg_id,"password":self.password ,"guac" : server_info["guac"], "type" : my_type}
        data = api_post(url, payload, REQUEST_TIMEOUT)
        status = data.get("status",None)
        self.server_login_list = data.get("log_reg_id",None);
        vncurl = data.get("url",None)
        if status != 1 :
            log.warning("could not get the session url (status=%s): showing 'Could not get url'", status)
            QMessageBox.information(self, "Error", "Could not get url")
        else :
            if not vncurl:
                log.info("server is not ready yet (login_id=%s): waiting for it", self.server_login_list)
                self._start_server_polling(server_info,desktop)
            else :
                log.info("opening the session window (login_id=%s)", self.server_login_list)
                # parola + baglanti turu: pencere hata sayfasinda yeni baglanti adresi alabilsin (yalnizca bellekte)
                self.vnc = JetstreamClient(vncurl,server_info,self.token,self.baseurl,self.server_login_list,
                                           password=self.password, conn_type=my_type)
                self.vnc.destroyed.connect(self._on_session_window_closed)
                self.vnc.show()



    def _prepare_text(self, elapsed):
        m, s = divmod(int(elapsed), 60)
        return ("Preparing Server, Please Wait...\n\n"
                "Elapsed: %02d:%02d\n"
                "Starting a server can take a few minutes. If it is not ready within %d minutes, "
                "this window closes by itself and you can try again." % (m, s, PREPARE_TIMEOUT_SECONDS // 60))

    def _start_server_polling(self, server_info,desktop=False):
        """Sunucu hazır olana kadar her 5 saniyede bir /server/status adresini kontrol eder.
        En fazla PREPARE_TIMEOUT_SECONDS bekler, sonra vazgecer."""
        # Kullanıcıya bilgi ver
        if not hasattr(self, '_polling_dialog') or self._polling_dialog is None:
            self._prepare_started = time.monotonic()
            self._prepare_login_id = self.server_login_list
            log.info("waiting for the server to become ready (login_id=%s, giving up after %ds)",
                     self._prepare_login_id, PREPARE_TIMEOUT_SECONDS)
            self._polling_dialog = QMessageBox(self)
            self._polling_dialog.setWindowTitle("Preparing Server")
            self._polling_dialog.setText(self._prepare_text(0))
            self._polling_dialog.setStandardButtons(QMessageBox.StandardButton.NoButton)
            self._polling_dialog.show()


        self._polling_timer = QTimer(self)
        self._polling_timer.setSingleShot(True)
        self._polling_timer.timeout.connect(lambda: self._check_server_status(server_info,desktop))
        self._polling_timer.start(5000)  

    def _check_server_status(self, server_info,desktop=False):
        if self._polling_dialog is None:
            return   # bekleme zaten durdurulmus (zaman asimi ya da baska bir yol)
        elapsed = time.monotonic() - self._prepare_started
        if elapsed > PREPARE_TIMEOUT_SECONDS:
            self._give_up_waiting(elapsed)
            return
        try:
            self._polling_dialog.setText(self._prepare_text(elapsed))
        except Exception:
            pass

        try:
            url = self.baseurl + "/server/status"
            payload = {"token": self.token, "server_id": server_info["os_id"]}
            data = api_post(url, payload, REQUEST_TIMEOUT)
            status = data.get("status", None)
            if status == 1:
                if server_info["guac"] == 1:
                    is_guac_ready  = data.get("guac",False)
                    if is_guac_ready : 
                        self._stop_polling_dialog()
                        self.handle_desktop(server_info,open=True,desktop = desktop)  # Kendini çağır
                    else:

                        self._polling_timer = QTimer(self)
                        self._polling_timer.setSingleShot(True)
                        self._polling_timer.timeout.connect(lambda: self._check_server_status(server_info,desktop))
                        self._polling_timer.start(5000)
                else: 
                    self._stop_polling_dialog()
                    self.handle_desktop(server_info,open=True,desktop=desktop)  # Kendini çağır
            else:

                self._polling_timer = QTimer(self)
                self._polling_timer.setSingleShot(True)
                self._polling_timer.timeout.connect(lambda: self._check_server_status(server_info,desktop))
                self._polling_timer.start(5000)

        except Exception as e:

            self._polling_timer = QTimer(self)
            self._polling_timer.setSingleShot(True)
            self._polling_timer.timeout.connect(lambda: self._check_server_status(server_info,desktop))
            self._polling_timer.start(5000)

    def _release_pending_login(self, login_id):
        """Hazirlanirken acilmis ama hic kullanilmamis oturum satirini kapat (set_passive).
        Aksi halde satir active=1 kalir ve suresi dolana kadar 'acik oturum' gorunur."""
        if not login_id:
            return
        try:
            data = api_post(self.baseurl + "/server/set_passive", {"token": self.token, "login_id": login_id}, 3)
            ok = isinstance(data, dict) and data.get("status") == 1
            log.info("pending login %s released (set_passive): %s", login_id, "ok" if ok else "NOT applied")
        except Exception as e:
            log.warning("could not release the pending login %s: %s: %s", login_id, type(e).__name__, str(e)[:150])

    def _cancel_polling(self, button=None):
        # Arayuzde (bilerek) iptal dugmesi yok; zaman asimi _give_up_waiting ile isler.
        # Bu metot dogrudan cagrilirsa sadece beklemeyi durdurur.
        self._stop_polling_dialog()

    def _give_up_waiting(self, elapsed):
        """Sunucu PREPARE_TIMEOUT_SECONDS icinde hazir olmadi: vazgec ve kullaniciya bildir."""
        log.warning("GAVE UP waiting for the server after %.0fs: it never became ready", elapsed)
        login_id = self._prepare_login_id
        self._stop_polling_dialog()
        self._release_pending_login(login_id)
        QMessageBox.information(self, "Server Not Ready",
            "The server did not become ready within %d minutes.\n\n"
            "The cloud may be busy or having a problem. Please try again in a few minutes.\n"
            "If it keeps happening, let your instructor know." % (PREPARE_TIMEOUT_SECONDS // 60))

    def _stop_polling_dialog(self):
        """Polling dialog'unu ve bekleme zamanlayicisini kapat."""
        if hasattr(self, '_polling_timer') and self._polling_timer:
            self._polling_timer.stop()
        if hasattr(self, '_polling_dialog') and self._polling_dialog:
            dlg = self._polling_dialog
            self._polling_dialog = None
            dlg.hide()
            dlg.destroy()

    def handle_ssh(self, server_info):
        self.handle_desktop(server_info,open=False,desktop=False)
