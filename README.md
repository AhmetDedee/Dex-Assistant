# Dex

Windows için Türkçe sesli masaüstü asistanı. Uygulama açar, kod üretir, ekranı analiz eder,Web aramaları yapar,Videolar açar, hava durumu ve namaz vakitlerini gösterir.(BÜTÜN Özellikleri sayılmamıştır.)Android kumandasıyla kullanılabilir.kurup inceleye bilir,"Dex bütün özelliklerini say" veya benzeri bir sesli komut veya yazılı komut ile yapabildiklerinin hepsini öğrenebilirsiniz.

## İlk kurulum

1. Windows 11 x64 bilgisayarında **Code → Download ZIP** ile projeyi indir. ZIP dosyasına sağ tıkla ve **Tümünü ayıkla** seçeneğini kullan.
2. Çıkardığın klasörde **Dex-Setup.exe** dosyasına çift tıkla ve **Kur ve başlat** düğmesine bas. Setup aynı klasördeki **kurulum** verilerini kullanır. Python veya terminal gerekmez.
3. [Google AI Studio](https://aistudio.google.com/apikey) üzerinden kendi Gemini API anahtarını oluştur. Dex’e yapıştırıp **Kaydet ve başlat** düğmesine bas.

Tam kurulum varsayılan olarak tüm bileşenleri seçer. İlk kurulumda internet, WinGet ve birkaç GB boş alan gerekir. Windows uygulama kurulumu ve mikrofon için izin isteyebilir. Android uygulamasını daha sonra bilgisayarda F8 ile açılan panelden indirebilirsin.

Anahtarın yoksa **Anahtarsız yerel mod** seçeneğini kullan. Ayarlar’dan anahtarını değiştirebilirsin. Gemini erişimi model kullanılabilirliğine ve kotana bağlıdır. Kullanım ücretli olabilir.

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
