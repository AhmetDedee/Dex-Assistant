using System;
using System.IO;
using System.IO.Compression;
using System.Windows.Forms;
using System.Drawing;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using System.Diagnostics;
using System.Threading.Tasks;
using System.Collections.Generic;

class Setup : Form {
    static string Local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    static string Target = Path.Combine(Local, "Programs", "Dex");
    static string Exe { get { return Path.Combine(Target, "Dex.exe"); } }
    Label status = new Label { Width=455, Height=55, Text="Windows için kişisel asistanını kur. İlk açılışta Gemini anahtarını girebilir veya yerel modu seçebilirsin." };
    CheckBox voice = Option("Türkçe konuşma sesini indir (dinleme pakete dahil)", true);
    CheckBox chat = Option("Yerel sohbet • Ollama ve Qwen 3 (1 GB üzeri)", true);
    CheckBox phone = Option("Telefon kumandası • Tailscale", true);
    CheckBox ocr = Option("Ekran metni tanıma • Tesseract", true);
    CheckBox shortcut = Option("Masaüstüne kısayol ekle", true);
    Button go = new Button {Text="Kur ve başlat", Width=445, Height=44, BackColor=Color.Turquoise, ForeColor=Color.Black, FlatStyle=FlatStyle.Flat};
    bool busy;
    static CheckBox Option(string text, bool enabled) {
        return new CheckBox {Text=text, Width=450, Height=29, Checked=enabled};
    }
    Setup() {
        Text="Dex Kurulumu"; StartPosition=FormStartPosition.CenterScreen;
        FormBorderStyle=FormBorderStyle.FixedDialog; MaximizeBox=false;
        Font=new Font("Segoe UI", 10); BackColor=Color.FromArgb(8,27,32); ForeColor=Color.White;
        var panel=new FlowLayoutPanel {FlowDirection=FlowDirection.TopDown,WrapContents=false,AutoSize=true,Padding=new Padding(24)};
        panel.Controls.AddRange(new Control[]{
            new Label {Text="D E X",Font=new Font("Segoe UI",20,FontStyle.Bold),ForeColor=Color.Turquoise,Height=48,Width=400},
            status,voice,chat,phone,ocr,shortcut,
            new Label {Text="Tam kurulum birkaç GB indirir. WinGet ve internet gerekir. Windows izin isteyebilir. Güncellemeden önce Dex’i kapat.",Width=450,Height=55},go});
        Controls.Add(panel); AutoSize=true; AutoSizeMode=AutoSizeMode.GrowAndShrink;
        FormClosing+=(s,e)=>e.Cancel=busy;
        go.Click+=Install;
    }
    static Stream OpenPayload() {
        var assembly = Assembly.GetExecutingAssembly();
        Stream embedded = assembly.GetManifestResourceStream("payload");
        if (embedded != null) return embedded;

        string path = Path.Combine(Path.GetTempPath(), Path.GetRandomFileName());
        var file = new FileStream(path, FileMode.CreateNew, FileAccess.ReadWrite,
                                  FileShare.None, 81920, FileOptions.DeleteOnClose);
        try {
            using (var manifest = new StreamReader(assembly.GetManifestResourceStream("hashes")))
            using (var sha = SHA256.Create()) {
                string hash;
                int index = 0;
                while ((hash = manifest.ReadLine()) != null) {
                    string part = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "kurulum",
                                               "dex." + (++index).ToString("D3"));
                    if (!File.Exists(part))
                        throw new InvalidDataException("Tüm ZIP dosyasını bir klasöre ayıkla ve kurulumu oradan aç.");
                    using (var input = File.OpenRead(part)) {
                        if (BitConverter.ToString(sha.ComputeHash(input)).Replace("-", "") != hash)
                            throw new InvalidDataException("Kurulum dosyası bozuk. ZIP dosyasını yeniden indir.");
                        input.Position = 0;
                        input.CopyTo(file);
                    }
                }
            }
            file.Position = 0;
            return file;
        } catch {
            file.Dispose();
            throw;
        }
    }
    static void Extract() {
        Directory.CreateDirectory(Target);
        using(var stream=OpenPayload())
        using(var zip=new ZipArchive(stream,ZipArchiveMode.Read)) {
            foreach(var item in zip.Entries) {
                var path=Path.GetFullPath(Path.Combine(Target,item.FullName));
                if(!path.StartsWith(Target+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException();
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                item.ExtractToFile(path,true);
            }
        }
    }
    static bool Run(string file,string args) {
        try {
            using(var p=Process.Start(new ProcessStartInfo(file,args){UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=Target})) {
                p.WaitForExit(); return p.ExitCode==0;
            }
        } catch {return false;}
    }
    static bool Package(string id) {
        string winget=Path.Combine(Local,@"Microsoft\WindowsApps\winget.exe");
        return Run(winget,"list -e --source winget --id "+id+" --disable-interactivity") ||
            Run(winget,"install -e --source winget --id "+id+" --silent --disable-interactivity --accept-source-agreements");
    }
    static bool InstallChat() {
        string ollama = Path.Combine(Local, @"Programs\Ollama\ollama.exe");
        if (!File.Exists(ollama) && !Package("Ollama.Ollama")) return false;
        if (!File.Exists(ollama)) return false;
        if (!Run(ollama, "list")) {
            using (Process.Start(new ProcessStartInfo(ollama, "serve") {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Target
            })) {
                for (int i = 0; i < 20 && !Run(ollama, "list"); ++i) Thread.Sleep(500);
            }
        }
        return Run(ollama, "show qwen3:1.7b") || Run(ollama, "pull qwen3:1.7b");
    }
    static void Link(Environment.SpecialFolder folder) {
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic link=shell.CreateShortcut(Path.Combine(Environment.GetFolderPath(folder),"Dex.lnk"));
        link.TargetPath=Exe; link.WorkingDirectory=Target; link.Save();
    }
    async void Install(object sender,EventArgs args) {
        busy=true; go.Enabled=voice.Enabled=chat.Enabled=phone.Enabled=ocr.Enabled=shortcut.Enabled=false;
        var failed=new List<string>();
        try {
            status.Text="Dex dosyaları kuruluyor…";
            await Task.Run((Action)Extract);
            if(!await Task.Run(()=>Run(Exe,"--self-test"))) throw new Exception("Dex başlangıç testi başarısız oldu.");
            if(voice.Checked) {
                status.Text="Türkçe konuşma sesi indiriliyor…";
                if(!await Task.Run(()=>Run(Exe,"--install-voice") || Run(Exe,"--install-voice")))
                    failed.Add("Türkçe ses");
            }
            if(chat.Checked) {
                status.Text="Ollama ve Qwen indiriliyor. Birkaç dakika sürebilir…";
                if(!await Task.Run(()=>InstallChat())) failed.Add("Ollama / Qwen");
            }
            if(phone.Checked) {
                status.Text="Tailscale kuruluyor…";
                if(!await Task.Run(()=>Package("Tailscale.Tailscale"))) failed.Add("Tailscale");
            }
            if(ocr.Checked) {
                status.Text="Tesseract kuruluyor…";
                if(!await Task.Run(()=>Package("UB-Mannheim.TesseractOCR"))) failed.Add("Tesseract");
            }
            Link(Environment.SpecialFolder.Programs);
            if(shortcut.Checked) Link(Environment.SpecialFolder.DesktopDirectory);
            if (failed.Count > 0 && MessageBox.Show(
                "Tamamlanamayan bileşenler: " + String.Join(", ", failed) +
                "\nBağlantını ve WinGet’i kontrol edip yeniden dene. İptal ile mevcut özellikleri kullanabilirsin.",
                "Dex", MessageBoxButtons.RetryCancel) == DialogResult.Retry) {
                busy = false;
                go.Enabled = voice.Enabled = chat.Enabled = phone.Enabled = ocr.Enabled = shortcut.Enabled = true;
                status.Text = "Tekrar denemek için Kur ve başlat’a bas.";
                return;
            }
            Process.Start(new ProcessStartInfo(Exe){WorkingDirectory=Target});
            busy=false; Close();
        } catch(Exception ex) {
            busy=false; status.Text=ex.Message;
            go.Enabled=voice.Enabled=chat.Enabled=phone.Enabled=ocr.Enabled=shortcut.Enabled=true;
        }
    }
    static void MoveEntry(string src,string dest) {
        Directory.CreateDirectory(Path.GetDirectoryName(dest));
        if(Directory.Exists(src)) Directory.Move(src,dest);
        else File.Move(src,dest);
    }

    static int Upgrade(int pid,bool test) {
        string original=Target;
        string stage=original+".stage-"+Guid.NewGuid().ToString("N");
        string backup=original+".backup-"+Guid.NewGuid().ToString("N");
        var old=new Stack<string>();
        var added=new Stack<string>();
        try {
            if(!test) {
                try {
                    using(var proc=Process.GetProcessById(pid)) {
                        if(!proc.WaitForExit(30000)) {
                            MessageBox.Show("Dex kapanmadı. Güncellemeyi yeniden deneyin.","Dex");
                            return 1;
                        }
                    }
                } catch(ArgumentException) { }
            }
            if(!File.Exists(Exe)) throw new IOException("Dex kurulu değil.");
            Target=stage;
            Extract();
            if(!Run(Exe,"--self-test")) throw new IOException("Paket başlangıç testini geçemedi.");
            Target=original;
            foreach(string entry in new[]{"_internal","Dex.apk",@"core\prompt.txt","Dex.exe"}) {
                string dest=Path.Combine(original,entry);
                if(File.Exists(dest)||Directory.Exists(dest)) {
                    MoveEntry(dest,Path.Combine(backup,entry));
                    old.Push(entry);
                }
                MoveEntry(Path.Combine(stage,entry),dest);
                added.Push(entry);
            }
            if(!Run(Exe,"--self-test")) throw new IOException("Yeni sürüm başlangıç testini geçemedi.");
            if(!test) Process.Start(new ProcessStartInfo(Exe){WorkingDirectory=Target});
            try {Directory.Delete(backup,true);} catch(IOException){} catch(UnauthorizedAccessException){}
            return 0;
        } catch(Exception ex) {
            Target=original;
            try {
                foreach(string item in added)
                    MoveEntry(Path.Combine(original,item),Path.Combine(stage,item));
                foreach(string item in old)
                    MoveEntry(Path.Combine(backup,item),Path.Combine(original,item));
                if(!test) {
                    MessageBox.Show("Güncelleme kurulamadı. Mevcut sürüm korundu. " + ex.Message,"Dex");
                    if(File.Exists(Exe)) Process.Start(new ProcessStartInfo(Exe){WorkingDirectory=Target});
                }
            } catch(Exception restore) {
                if(!test) MessageBox.Show("Kurtarma klasörü: " + backup + Environment.NewLine + restore.Message,"Dex");
                return 3;
            }
            return 2;
        } finally {
            Target=original;
            try { if(Directory.Exists(stage)) Directory.Delete(stage,true); } catch(IOException){} catch(UnauthorizedAccessException){}
        }
    }

    [STAThread] static int Main(string[] args) {
        int pid;
        if(args.Length==2 && args[0]=="--update" && Int32.TryParse(args[1],out pid) && pid>0)
            return Upgrade(pid,false);
        if(args.Length==1 && args[0]=="--test-update") {
            Target=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"install-test");
            return Upgrade(0,true);
        }
        if(args.Length==1 && args[0]=="--test") {
            Target=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"install-test");
            Extract(); return Run(Exe,"--self-test")?0:1;
        }
        Application.EnableVisualStyles(); Application.Run(new Setup()); return 0;
    }
}
