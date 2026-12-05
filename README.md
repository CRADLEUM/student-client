# Jetstream Student Client

[English](#english) · [Türkçe](#türkçe)

---

## English

This program lets you log in with the username and password you received by e-mail and open your lab
desktop. It was tested on **Windows 10/11**. On macOS the required packages install, but the client
itself has not been tested there.

### 1. Install Python (only once)

1. Download **Python 3.10.11 (64-bit)**:
   https://www.python.org/downloads/release/python-31011/
   Scroll down to **Files** and choose **Windows installer (64-bit)**.
   (macOS: choose **macOS 64-bit universal2 installer** on the same page.)
2. Run the installer. On the first screen **tick "Add python.exe to PATH"**, then click **Install Now**.
3. Check it: open **PowerShell** (Start menu → type `PowerShell`) and run:

   ```powershell
   py --version
   ```

   It should print `Python 3.10.11`. (macOS: open Terminal and run `python3 --version`.)

Python 3.10 – 3.14 all work. **Python 3.9 or older and 32-bit Python do not work** (the PyQt6
packages are not available for them).

### 2. Put the client in a folder

Unzip the client you received, for example to `C:\JetstreamClient`. The folder must contain
`client_login.py` and `requirements.txt`.

### 3. Install the required packages (only once)

Open PowerShell **in the client folder** (in File Explorer: open the folder, click the address bar,
type `powershell`, press Enter) and run these two commands one after the other:

```powershell
py -3.10 -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
```

The second command downloads about 150–200 MB; it can take a few minutes. It is finished when you
see `Successfully installed ...`. A yellow *"A new release of pip is available"* notice after it is
harmless; you do not need to update pip.

macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

### 4. Start the client (every time)

In PowerShell, in the client folder:

```powershell
.venv\Scripts\python client_login.py
```

macOS: `.venv/bin/python client_login.py`

Log in with the username and password from the e-mail. Keep the PowerShell window open while you work.

### Logs

The client writes log files to the `logs` folder next to `client_login.py`. If your instructor asks
for them, click **Collect logs** (on the login window or the main window). This creates one zip file
in your **Downloads** folder; send that file to your instructor. If the box *"Send logs to the server
automatically"* is ticked, the logs are also sent to the server for you.

### Problems

| What you see | What to do |
|---|---|
| `py` or `python` *is not recognized* | Python is not installed or "Add python.exe to PATH" was not ticked. Run the installer again, choose **Modify**/**Repair**, or reinstall with the box ticked. Then **close and reopen** PowerShell. |
| Typing `python` opens the **Microsoft Store** | Use `py` instead of `python` (as in the commands above), or turn off *Settings → Apps → Advanced app settings → App execution aliases → python.exe*. |
| `No matching distribution found for PyQt6==6.11.0` | Your Python is too old or 32-bit. Install Python 3.10.11 **64-bit** from the link above, delete the `.venv` folder and repeat step 3. |
| `py -3.10` says *No suitable Python runtime found* | You installed a different version (for example 3.12). Use that number instead: `py -3.12 -m venv .venv`. |
| pip fails with SSL, timeout or proxy errors | Check your internet connection; campus/company networks may block it — try another network. Then run the install command again (it continues where it stopped). |
| `... running scripts is disabled on this system` | You tried `.venv\Scripts\activate`. You do not need it: use the commands above, which call `.venv\Scripts\python` directly. |
| The install stopped half-way or something is broken | Delete the `.venv` folder and repeat step 3. |
| The desktop window stays black or white | Close it and open the desktop again from the list. If it keeps happening, click **Collect logs** and send the zip to your instructor. |

When you ask for help, send a screenshot of the error **and** the zip from **Collect logs**.

---

## Türkçe

Bu program, e-postayla gelen kullanıcı adı ve parolayla giriş yapıp laboratuvar masaüstünüzü açmanızı
sağlar. **Windows 10/11** üzerinde denendi. macOS'ta gerekli paketler kuruluyor, ancak istemcinin
kendisi orada denenmedi.

### 1. Python'u kurun (yalnızca bir kez)

1. **Python 3.10.11 (64-bit)** indirin:
   https://www.python.org/downloads/release/python-31011/
   Sayfanın altındaki **Files** bölümünden **Windows installer (64-bit)** dosyasını seçin.
   (macOS: aynı sayfadan **macOS 64-bit universal2 installer**.)
2. Kurulum dosyasını çalıştırın. İlk ekranda **"Add python.exe to PATH" kutusunu işaretleyin**, sonra
   **Install Now**'a tıklayın.
3. Kontrol edin: **PowerShell**'i açın (Başlat menüsüne `PowerShell` yazın) ve şunu çalıştırın:

   ```powershell
   py --version
   ```

   `Python 3.10.11` yazmalı. (macOS: Terminal'de `python3 --version`.)

Python 3.10 – 3.14 arası sürümlerin hepsi çalışır. **Python 3.9 ve öncesi ile 32-bit Python çalışmaz**
(PyQt6 paketleri bu sürümler için yok).

### 2. İstemciyi bir klasöre koyun

Size verilen istemciyi zip'ten çıkarın, örneğin `C:\JetstreamClient` klasörüne. Klasörde
`client_login.py` ve `requirements.txt` dosyaları olmalı.

### 3. Gerekli paketleri kurun (yalnızca bir kez)

PowerShell'i **istemci klasöründe** açın (Dosya Gezgini'nde klasörü açın, adres çubuğuna tıklayın,
`powershell` yazıp Enter'a basın) ve şu iki komutu sırayla çalıştırın:

```powershell
py -3.10 -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
```

İkinci komut yaklaşık 150–200 MB indirir, birkaç dakika sürebilir. `Successfully installed ...`
yazısını görünce bitmiştir. Ardından çıkan sarı *"A new release of pip is available"* uyarısı
zararsızdır; pip'i güncellemeniz gerekmez.

macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

### 4. İstemciyi başlatın (her seferinde)

PowerShell'de, istemci klasöründe:

```powershell
.venv\Scripts\python client_login.py
```

macOS: `.venv/bin/python client_login.py`

E-postadaki kullanıcı adı ve parolayla giriş yapın. Çalışırken PowerShell penceresini kapatmayın.

### Günlükler

İstemci günlük dosyalarını `client_login.py` dosyasının yanındaki `logs` klasörüne yazar. Eğitmeniniz
isterse **Collect logs** düğmesine basın (giriş penceresinde ya da ana pencerede). Bu, **İndirilenler**
klasörünüzde tek bir zip dosyası oluşturur; o dosyayı eğitmeninize gönderin. *"Send logs to the server
automatically"* kutusu işaretliyse günlükler ayrıca sunucuya da gönderilir.

### Sorunlar

| Gördüğünüz | Yapılacak |
|---|---|
| `py` ya da `python` *tanınmıyor* (*is not recognized*) | Python kurulmamış ya da "Add python.exe to PATH" işaretlenmemiş. Kurulum dosyasını yeniden çalıştırıp **Modify**/**Repair** seçin ya da kutuyu işaretleyerek yeniden kurun. Sonra PowerShell'i **kapatıp yeniden açın**. |
| `python` yazınca **Microsoft Store** açılıyor | Yukarıdaki komutlardaki gibi `python` yerine `py` kullanın ya da *Ayarlar → Uygulamalar → Gelişmiş uygulama ayarları → Uygulama yürütme diğer adları → python.exe* seçeneğini kapatın. |
| `No matching distribution found for PyQt6==6.11.0` | Python'unuz çok eski ya da 32-bit. Yukarıdaki bağlantıdan Python 3.10.11 **64-bit** kurun, `.venv` klasörünü silin ve 3. adımı tekrarlayın. |
| `py -3.10` *No suitable Python runtime found* diyor | Başka bir sürüm kurmuşsunuz (örneğin 3.12). O numarayı kullanın: `py -3.12 -m venv .venv`. |
| pip SSL, zaman aşımı ya da proxy hatası veriyor | İnternet bağlantınızı kontrol edin; kampüs/şirket ağları engelliyor olabilir, başka bir ağ deneyin. Sonra kurulum komutunu yeniden çalıştırın (kaldığı yerden devam eder). |
| `... running scripts is disabled on this system` | `.venv\Scripts\activate` komutunu denemişsiniz. Gerek yok: yukarıdaki komutlar `.venv\Scripts\python`'u doğrudan çağırıyor. |
| Kurulum yarıda kaldı ya da bir şey bozuldu | `.venv` klasörünü silin ve 3. adımı tekrarlayın. |
| Masaüstü penceresi siyah ya da beyaz kalıyor | Pencereyi kapatıp masaüstünü listeden yeniden açın. Devam ederse **Collect logs**'a basıp zip'i eğitmeninize gönderin. |

Yardım isterken hatanın ekran görüntüsünü **ve** **Collect logs** ile oluşan zip dosyasını gönderin.
