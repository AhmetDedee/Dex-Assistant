# Dex

Windows için Türkçe sesli masaüstü asistanı. Uygulama açar, kod üretir, ekranı analiz eder,Web aramaları yapar,Videolar açar, hava durumu ve namaz vakitlerini gösterir.(BÜTÜN Özellikleri sayılmamıştır.)Android kumandasıyla kullanılabilir.kurup inceleye bilir,"Dex bütün özelliklerini say" veya benzeri bir sesli komut veya yazılı komut ile yapabildiklerinin hepsini öğrenebilirsiniz.

## İlk kurulum

1. Windows 11 x64 bilgisayarında **Code → Download ZIP** ile projeyi indir. ZIP dosyasına sağ tıkla ve **Tümünü ayıkla** seçeneğini kullan.
2. Çıkardığın klasörde **Dex-Setup.exe** dosyasına çift tıkla ve **Kur ve başlat** düğmesine bas. Setup aynı klasördeki **kurulum** verilerini kullanır. Python veya terminal gerekmez.
3. [Google AI Studio](https://aistudio.google.com/apikey) üzerinden kendi Gemini API anahtarını oluştur. Dex’e yapıştırıp **Kaydet ve başlat** düğmesine bas.

Tam kurulum varsayılan olarak tüm bileşenleri seçer. İlk kurulumda internet, WinGet ve birkaç GB boş alan gerekir. Windows uygulama kurulumu ve mikrofon için izin isteyebilir. Android uygulamasını daha sonra bilgisayarda F8 ile açılan panelden indirebilirsin.

Anahtarın yoksa **Anahtarsız yerel mod** seçeneğini kullan. Ayarlar’dan anahtarını değiştirebilirsin. Gemini erişimi model kullanılabilirliğine ve projenin kotasına bağlıdır. Kullanım ücretli olabilir.

Türkçe dinleme modeli kurulum paketine dahildir. Ek Türkçe konuşma sesini ve serbest yerel sohbet için Ollama ile Qwen’i kurulumda seçebilirsin. Paket [Vosk Türkçe modelini](https://alphacephei.com/vosk/models) (vosk-model-small-tr-0.3) [Apache 2.0 lisansıyla](core/VOSK-LICENSE.txt) içerir.

Google proje için ücretsiz erişimi reddederse Dex yerel sohbete geçer. [AI Studio proje erişimini](https://aistudio.google.com/rate-limit) kontrol et. Erişim açıldıktan sonra anahtarı Ayarlar bölümünde yeniden kaydet. Dex faturalandırmayı etkinleştirmez.

## Güncelleme merkezi

Önceki Dex sürümleri bildirim alamaz. Dex’i kapatıp [en son Windows paketini](https://github.com/AhmetDedee/Dex-Assistant/releases/latest) bir kez kur. Önceden yüklediğin isteğe bağlı bileşenlerin işaretini kaldırabilirsin.

Dex otomatik modda açılırken GitHub’dan son sürümü sorgular. Yerel modda sorgu yapılmaz. Ayarlar → Güncellemeler ile tekrar kontrol edebilirsin.

- **Güncelle** paketi indirir, GitHub’ın verdiği SHA-256 özetiyle doğrular, Dex’i kapatıp kurulumu sınar ve yeniden açar. Ayarlar, anahtarlar, kayıtlar ve yerel modeller korunur. Kurulum testi başarısız olursa eski uygulama dosyaları geri yüklenir.
- **Reddet** yalnızca duyurulan sürümü gizler. **Daha sonra** bir sonraki açılışta tekrar hatırlatır.
- **Kod değişiklikleri** son yayımdan beri değişen kaynak kodu gösterir. Uzun değişiklikler için karşılaştırma adresi sekmenin sonundadır. Kaynaktan çalışan Dex indirme sayfasını açar.

### Yeni Windows sürümü yayımlama

GitHub Actions açıksa main dalına her push işleminde **Dex Windows** iş akışı Windows paketini üretir, sınar ve başarılı olursa dex-1.1.N etiketiyle yayımlar. N iş akışının çalıştırma numarasıdır. Birden fazla commit aynı gönderimde tek duyuruda toplanır. **Actions → Dex Windows** bölümünden sonucu kontrol edebilirsin.

Commit başlıklarını kullanıcıya yönelik yaz. Ayrıntılı yama notları için release_notes.json dosyasındaki notes alanını değiştir. Sürüm numarasını iş akışı üretir. Özel verileri commit mesajlarına, kaynak koda veya yama notlarına koyma. Kod farkı herkese açık geçmişten alınır.

İş akışı yalnızca Windows uygulamasını derler. Android imzalama anahtarı gerekmez, kurulum klasöründeki mevcut APK korunur. Dağıtımda **Releases** sayfasındaki tek dosyalık **Dex-Setup.exe** paketini paylaş. Depo kökündeki kurulum dosyaları başlangıç paketidir. Paket özeti bağımsız yayıncı imzası sağlamaz. GitHub hesabını ve main dalını koru.

## Bağlantı ve komutlar

Ayarlar bölümünde Gemini anahtarını kaydettiğinde Dex otomatik moda geçer. Anahtar Windows kullanıcı hesabına bağlı olarak saklanır. Her kullanıcı kendi anahtarını girmelidir. Yetki, kota, ağ ve model erişimi sorunlarında ekrandaki açıklamayı kontrol et. Anahtarını hata raporlarında paylaşma.

“Dex kapan” veya “Dex kendini kapat” yalnızca Dex uygulamasını kapatır. Sesli komut tamamlanmadan kapatma yapılmaz. Belirsiz bir kapatma isteğini yerelde kontrol etmek için çevrimiçi ses akışının en fazla son üç saniyesi geçici olarak bellekte tutulur. Bu bölüm diske yazılmaz. “Dex gizlen” ve “Dex görün” pencereyi yönetir. WhatsApp aracı yalnızca taslak açar. Alıcıyı ve metni kontrol ettikten sonra gönderimi kendin yap.

### İlk komutta bağlantı kesilirse

Ayarlar → Günlük bölümünde bağlantı ve ses çıkışı ile ilgili kayıtları kontrol et. Geçici bir kopmada Dex otomatik yeniden bağlanır. Önceki komutu tekrar çalıştırmaz. Bağlantı geldikten sonra işlemin gerçekleşip gerçekleşmediğini kontrol et. Kota ve erişim hatalarında API anahtarının bağlı olduğu projeyi kontrol et.

## Ek özellikler

| Kurulum seçeneği | Ne işe yarar? |
| --- | --- |
| Türkçe ses | Vosk ve Piper ile yerel dinleme ve konuşma sağlar. |
| Yerel sohbet | Ollama ve Qwen 3 1.7B indirir. İnternetsiz serbest sohbet ve kod üretimi sağlar. Birkaç GB boş alan ayır. |
| Telefon kumandası | Tailscale kurar. Eşleştirme adımları aşağıda. |
| Ekran metni tanıma | Tesseract ile cevap konumunu doğrular. Hedef okunamıyorsa veya değiştiyse imleç hareket etmez. |

Ek uygulamalar WinGet kullanır ve Windows izin isteyebilir. İndirme başarısızsa Dex’i kapat, Windows App Installer ve internet bağlantısını kontrol et, kurulumu tekrarla. Ollama kuruluysa PowerShell’de **ollama pull qwen3:1.7b** çalıştırabilirsin.

## Kullanım

- F6 ile yerel moda geç. Güncel hava ve vakit verileri internet gerektirir. Otomatik konum için Windows konum izni ver. IP tabanlı konum yaklaşık olabilir.
- Bir metin alanına çift tırnak içinde kod isteğini yaz ve kapanış tırnağının ardından Ctrl + virgül tuşlarına bas. İşlem bitene kadar odağı değiştirme. Kodu çalıştırmadan incele.
- YouTube kanal istatistikleri için Ayarlar’a YouTube Data API anahtarı ve kanal kullanıcı adını ekle. Açmak istediğin uygulamalar bilgisayarında kurulu olmalı.
- Telefonda ve bilgisayarda Tailscale’e aynı hesapla bağlan. PC’de F8 ile telefon erişimini aç, Tailscale ve süreyi seç. F8 panelinde **Android uygulamasını indir** seçeneğine bas. QR kodunu telefonla taratıp **Dex.apk** dosyasını kur. Bilgisayarın Tailscale adresini ve Dex’in gösterdiği 8 haneli kodu gir. Kodu ve QR görüntülerini paylaşma. F8 ile erişimi kesebilirsin.
- Kumanda için PC açık ve Dex çalışıyor olmalı. Uzak Masaüstü ve uyandırma ayrıca uyumlu donanım, ağ veya Windows yapılandırması gerektirir. Kurulum Windows kilidini açmaz.

## Gizlilik ve kaldırma

Çevrimiçi modda ses ve istekler, ekran analizi sırasında ekran görüntüleri Gemini’ye iletilebilir. Konum ve bilgi panelleri internet servislerini kullanabilir. Yerel sohbet tüm ağ trafiğini durdurmaz. Terminal komutlarını onaylamadan önce incele. Çıktı asistana gönderilebilir.

Anahtarlar Windows DPAPI ile kullanıcı hesabına bağlı saklanır. Aynı kullanıcı olarak çalışan yazılımlar bunlara erişebilir. Yapılandırma, hafıza ve imza dosyalarını paylaşma. Açığa çıkan anahtarları sağlayıcısından iptal et.

Kurulum dizini **%LOCALAPPDATA%\Programs\Dex**. Güncellemeden önce Dex’i kapat. Kaldırmak için otomatik başlatmayı ve telefon erişimini kapat, Dex’ten çık, kurulum klasörünü ve kısayolları sil. Klasör silindiğinde ayarlar ve hafıza da silinir. İsteğe bağlı uygulamalar ayrıca kaldırılır.

## Geliştiriciler

Windows x64 ve Python 3.12 ile proje kökünde PowerShell kullan.

~~~powershell
py -3.12 -m venv venv
.\venv\Scripts\python -m pip install -r requirements.txt
.\venv\Scripts\python setup_models.py
.\venv\Scripts\python main.py
~~~

Aynı sanal ortamda pytest kurup **python -m pytest tests -q** çalıştır. **python build_public.py --source** kaynak arşivi oluşturur. Tam paket için .NET Framework 4.x C# derleyicisi ve build/android-tools altında jdk/jdk-17…/bin, sdk/android-35/android.jar ve tools/android-15 (Android build-tools) gerekir. **python build_public.py** proje kökünde Dex-Setup.exe ve kurulum parçalarını üretir. Yeni sürümde bunları birlikte güncelle. Yayin klasöründeki bağımsız Dex-Setup.exe tek başına dağıtılabilir. Android güncellemeleri için mobile/.signing anahtarlarını özel olarak yedekle.

Ses modelleri [Vosk](https://alphacephei.com/vosk/models) ve [Piper Türkçe DFKI](https://huggingface.co/rhasspy/piper-voices/blob/main/tr/tr_TR/dfki/medium/MODEL_CARD) kaynaklarından indirilir. Modellerin ve paketlerin lisans koşullarını incele.
