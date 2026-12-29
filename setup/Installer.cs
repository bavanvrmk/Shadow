using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Animation;

class Installer {
    static readonly string Local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    static readonly string Root = Path.Combine(Local, @"Programs\Shadow");
    static readonly string Log = Path.Combine(Local, "ShadowSetup.log");
    static readonly string Python = Path.Combine(Root, @".venv\Scripts\python.exe");
    static readonly string[] Labels = {"Windows prerequisites", "Shadow and the native island", "Python environment", "Startup check and shortcuts"};
    static Window window;
    static Button primary, secondary;
    static CheckBox shortcut;
    static TextBlock[] statuses = new TextBlock[4];
    static bool busy, installed, failed;
    static string agy;

    static T Find<T>(string name) where T: FrameworkElement { return (T)window.FindName(name); }
    static Brush Color(string value) { return (Brush)new BrushConverter().ConvertFromString(value); }
    static Stream Resource(string name) { return Assembly.GetExecutingAssembly().GetManifestResourceStream(name); }
    static void Record(string line) {
        lock (Labels) File.AppendAllText(Log, line + Environment.NewLine);
    }
    static void Step(int n, string message) {
        Record(message);
        if (window == null) return;
        window.Dispatcher.Invoke(new Action(delegate {
            for (int i=0; i<4; i++) {
                statuses[i].Text = i<n ? "Done" : i==n ? "Working" : "Waiting";
                statuses[i].Foreground = Color(i<n ? "#73E4BF" : i==n ? "#94E2FF" : "#858595");
            }
            var progress = Find<Border>("Progress");
            double end = ((Border)progress.Parent).ActualWidth * (n==4 ? 1 : (n+.3)/4);
            progress.BeginAnimation(FrameworkElement.WidthProperty, new DoubleAnimation(end,
                TimeSpan.FromMilliseconds(SystemParameters.ClientAreaAnimation ? 320 : 0)));
            Find<TextBlock>("Details").Text = message;
        }));
    }
    static int Run(string file, string args, int seconds) {
        var info = new ProcessStartInfo(file, args) {
            WorkingDirectory=Local, UseShellExecute=false, CreateNoWindow=true,
            RedirectStandardOutput=true, RedirectStandardError=true
        };
        using (var p = new Process {StartInfo=info}) {
            DataReceivedEventHandler capture = delegate(object sender, DataReceivedEventArgs e) {
                if (e.Data!=null) try { Record(e.Data); } catch(IOException) {}
            };
            p.OutputDataReceived += capture;
            p.ErrorDataReceived += capture;
            p.Start();
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            if (!p.WaitForExit(seconds*1000)) {
                p.Kill();
                throw new Exception(Path.GetFileName(file)+" timed out. Check the connection and retry.");
            }
            p.WaitForExit();
            return p.ExitCode;
        }
    }
    static string Locate(string file) {
        foreach(string path in Environment.GetEnvironmentVariable("PATH").Split(';')) {
            if (!Path.IsPathRooted(path)) continue;
            string candidate=Path.Combine(path,file);
            if (File.Exists(candidate)) return candidate;
        }
        return null;
    }
    static string Interpreter() {
        foreach (var exe in new [] {Python, Locate("python.exe"),
            Path.Combine(Local,@"Programs\Python\Python313\python.exe"),
            Path.Combine(Local,@"Programs\Python\Python314\python.exe")}) {
            if (exe==null || !File.Exists(exe) || exe.EndsWith(@"\WindowsApps\python.exe",StringComparison.OrdinalIgnoreCase)) continue;
            if (Run(exe,"-I -c \"import sys,venv,tkinter;sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,14) and sys.maxsize>2**32 else 1)\"",20)==0) return exe;
        }
        return null;
    }
    static string Antigravity() {
        string exe=Locate("agy.exe");
        if (exe!=null) return exe;
        exe=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),@".gemini\bin\agy.exe");
        if (File.Exists(exe)) return exe;
        string packages=Path.Combine(Local,@"Microsoft\WinGet\Packages");
        if (Directory.Exists(packages))
            foreach(var folder in Directory.GetDirectories(packages,"Google.AntigravityCLI_*")) {
                exe=Path.Combine(folder,"agy.exe");
                if(File.Exists(exe)) return exe;
            }
        return null;
    }
    static void InstallPackage(string id) {
        var winget=Locate("winget.exe");
        if(winget==null) throw new Exception("Install Microsoft App Installer to enable WinGet, then retry.");
        Step(0,"Installing "+id+" with WinGet…");
        if(Run(winget,"install --exact --id "+id+" --source winget --scope user --silent --disable-interactivity --accept-source-agreements --accept-package-agreements",900)!=0)
            throw new Exception("WinGet could not install "+id+". See the setup log or install it manually.");
    }
    static void Link(string folder) {
        Directory.CreateDirectory(folder);
        string path=Path.Combine(folder,"Shadow.lnk");
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic link=shell.CreateShortcut(path);
        if(File.Exists(path) && !String.Equals(link.WorkingDirectory,Root,StringComparison.OrdinalIgnoreCase))
            link=shell.CreateShortcut(Path.Combine(folder,"Shadow (installed).lnk"));
        link.TargetPath=Path.Combine(Root,@".venv\Scripts\pythonw.exe");
        link.Arguments="main.py";
        link.WorkingDirectory=Root;
        link.IconLocation=Path.Combine(Root,@"setup\Shadow.ico")+",0";
        link.Save();
    }
    static void Install(string programs, string desktop) {
        File.WriteAllText(Log,"Shadow Setup "+DateTime.Now+Environment.NewLine);
        Step(0,"Checking Python and Antigravity…");
        if(!Environment.Is64BitOperatingSystem) throw new Exception("Shadow requires 64-bit Windows.");
        string marker=Path.Combine(Root,".shadow-install");
        if(Directory.Exists(Root) && !File.Exists(marker) && Directory.GetFileSystemEntries(Root).Length>0)
            throw new Exception("The installation folder contains unrelated files. Move them before continuing.");
        var python=Interpreter();
        if(python==null) { InstallPackage("Python.Python.3.13"); python=Interpreter(); }
        if(python==null) throw new Exception("Python 3.13 x64 was not found. Restart setup after installing Python.");
        agy=Antigravity();
        if(agy==null) { InstallPackage("Google.AntigravityCLI"); agy=Antigravity(); }
        if(agy==null) throw new Exception("Restart setup after adding agy.exe to PATH.");
        Step(1,"Unpacking the desktop app and native controls…");
        Directory.CreateDirectory(Root);
        File.WriteAllText(marker,"Shadow");
        using(var archive = new ZipArchive(Resource("payload"),ZipArchiveMode.Read)) {
            foreach(var entry in archive.Entries) {
                var path=Path.GetFullPath(Path.Combine(Root,entry.FullName));
                if(!path.StartsWith(Root+@"\",StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException();
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                entry.ExtractToFile(path,true);
            }
        }
        var env=Path.Combine(Root,".env");
        if(!File.Exists(env)) {
            var template=File.ReadAllText(Path.Combine(Root,".env.example"));
            File.WriteAllText(env,template.Replace("ANTIGRAVITY_CLI=", "ANTIGRAVITY_CLI="+agy.Replace('\\','/')));
        }
        Step(2,"Preparing a private Python environment…");
        if(python!=Python && Run(python,"-I -m venv \""+Path.Combine(Root,".venv")+"\"",180)!=0)
            throw new Exception("Could not create the Python environment. See the setup log.");
        Step(2,"Installing Windows, speech and interface libraries. This can take several minutes.");
        if(Run(Python,"-I -m pip install --disable-pip-version-check --no-input -r \""+Path.Combine(Root,"requirements-desktop.txt")+"\"",1800)!=0)
            throw new Exception("Package installation failed. Check the network and open the log for details.");
        Step(3,"Checking the app and creating shortcuts…");
        if(Run(Python,"-I -c \"import sys;sys.path.insert(0,sys.argv[1]);import main,ui.native,core.speech,pycaw.pycaw,sherpa_onnx;assert ui.native.EXE.is_file()\" \""+Root+"\"",120)!=0)
            throw new Exception("The startup check failed. See the setup log.");
        Link(programs);
        if(desktop!=null) Link(desktop);
        Step(4,"Installed in "+Root);
    }
    static async void Start() {
        if(busy) return;
        var title=Find<TextBlock>("Headline");
        var sub=Find<TextBlock>("Subtitle");
        try {
            if(installed) {
                Process.Start(new ProcessStartInfo(Path.Combine(Root,@".venv\Scripts\pythonw.exe"),"main.py"){WorkingDirectory=Root});
                window.Close();
                return;
            }
            busy=true;
            failed=false;
            bool desktop=shortcut.IsChecked==true;
            shortcut.Visibility=Visibility.Collapsed;
            primary.IsEnabled=secondary.IsEnabled=Find<Button>("CloseButton").IsEnabled=false;
            title.Text="Installing Shadow";
            sub.Text="Keep this window open while setup prepares your desktop assistant.";
            primary.Content="Installing…";
            secondary.Content="Please wait";
            await Task.Run(delegate { Install(Environment.GetFolderPath(Environment.SpecialFolder.Programs), desktop ? Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory) : null); });
            installed=true;
            title.Text="Shadow is ready";
            sub.Text="Already signed in to Antigravity? Open Shadow. Otherwise, sign in first to enable AI commands.";
            secondary.Content="Sign in to Google";
            primary.Content="Open Shadow";
        } catch(Exception error) {
            failed=true;
            title.Text="Setup needs attention";
            sub.Text=error.Message;
            Find<TextBlock>("Details").Text="Close any running copy of Shadow before retrying.";
            secondary.Content="Open log";
            primary.Content="Try again";
            try { Record(error.ToString()); } catch(IOException) {}
        } finally {
            busy=false;
            primary.IsEnabled=secondary.IsEnabled=Find<Button>("CloseButton").IsEnabled=true;
        }
    }
    [STAThread]
    static int Main() {
        using(var guard=new Mutex(false,@"Local\ShadowSetup")) {
            try { if(!guard.WaitOne(0)) return 2; } catch(AbandonedMutexException) {}
            var app=new Application();
            window=(Window)XamlReader.Load(Resource("layout"));
            window.Icon=System.Windows.Media.Imaging.BitmapFrame.Create(Resource("icon"));
            var steps=Find<System.Windows.Controls.Primitives.UniformGrid>("Steps");
            for(int i=0;i<4;i++) {
                var row=new Grid();
                var label=new TextBlock {Text=Labels[i],FontSize=14,VerticalAlignment=VerticalAlignment.Center};
                statuses[i]=new TextBlock {Text="0"+(i+1),Foreground=Color("#94E2FF"),VerticalAlignment=VerticalAlignment.Center,HorizontalAlignment=HorizontalAlignment.Right};
                row.Children.Add(label);
                row.Children.Add(statuses[i]);
                steps.Children.Add(row);
            }
            primary=Find<Button>("Primary");
            secondary=Find<Button>("Secondary");
            shortcut=Find<CheckBox>("Shortcut");
            Find<TextBlock>("Details").Text="Install location   "+Root;
            primary.Click+=delegate { Start(); };
            secondary.Click+=delegate {
                try {
                    if(failed) Process.Start("notepad.exe","\""+Log+"\"");
                    else if(installed) Process.Start(agy,"login");
                    else window.Close();
                } catch(Exception e) { Find<TextBlock>("Details").Text=e.Message; }
            };
            Find<Grid>("Header").MouseLeftButtonDown+=delegate { window.DragMove(); };
            Find<Button>("CloseButton").Click+=delegate {window.Close();};
            window.Closing+=delegate(object sender,System.ComponentModel.CancelEventArgs e){e.Cancel=busy;};
            return app.Run(window);
        }
    }
}
