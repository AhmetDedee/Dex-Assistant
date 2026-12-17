using System;
using System.IO;
using System.IO.Compression;
using System.Windows.Forms;
using System.Drawing;
using System.Reflection;
using System.Diagnostics;
using System.Threading.Tasks;
using System.Collections.Generic;

class Setup : Form {
    static string Local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    static string Target = Path.Combine(Local, "Programs", "Dex");
    static string Exe { get { return Path.Combine(Target, "Dex.exe"); } }
    Label status = new Label { Width=455, Height=55, Text="Windows için kişisel asistanını kur. İlk açılışta Gemini anahtarını girebilir veya yerel modu seçebilirsin." };
    CheckBox voice = Option("Türkçe yerel ses paketlerini indir", true);
    CheckBox chat = Option("Yerel sohbet • Ollama ve Qwen 3 (1 GB üzeri)", false);
    CheckBox phone = Option("Telefon kumandası • Tailscale", false);
    CheckBox ocr = Option("Ekran metni tanıma • Tesseract", false);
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
            new Label {Text="Ek uygulamalar için WinGet ve internet gerekir. Windows izin isteyebilir. Güncellemeden önce Dex’i kapat.",Width=450,Height=55},go});
        Controls.Add(panel); AutoSize=true; AutoSizeMode=AutoSizeMode.GrowAndShrink;
        FormClosing+=(s,e)=>e.Cancel=busy;
        go.Click+=Install;
    }
    static void Extract() {
        Directory.CreateDirectory(Target);
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("payload"))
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
                status.Text="Türkçe konuşma ve dinleme modelleri indiriliyor…";
                if(!await Task.Run(()=>Run(Exe,"--install-voice"))) failed.Add("Türkçe ses");
            }
            if(chat.Checked) {
                status.Text="Ollama ve Qwen indiriliyor. Birkaç dakika sürebilir…";
                if(!await Task.Run(()=>Package("Ollama.Ollama") && Run(Path.Combine(Local,@"Programs\Ollama\ollama.exe"),"pull qwen3:1.7b"))) failed.Add("Ollama / Qwen");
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
            if(failed.Count>0) MessageBox.Show("Dex kuruldu. Tamamlanamayan ekler için interneti ve WinGet’i kontrol edip kurulumu tekrarla.\n"+String.Join(", ",failed));
            Process.Start(new ProcessStartInfo(Exe){WorkingDirectory=Target});
            busy=false; Close();
        } catch(Exception ex) {
            busy=false; status.Text="Dex’i kapatıp tekrar dene. "+ex.Message;
            go.Enabled=voice.Enabled=chat.Enabled=phone.Enabled=ocr.Enabled=shortcut.Enabled=true;
        }
    }
    [STAThread] static int Main(string[] args) {
        if(args.Length==1 && args[0]=="--test") {
            Target=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"install-test");
            Extract(); return Run(Exe,"--self-test")?0:1;
        }
        Application.EnableVisualStyles(); Application.Run(new Setup()); return 0;
    }
}
