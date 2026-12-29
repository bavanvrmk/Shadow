# Build a portable bootstrapper with the native shell and application sources.
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    cargo build --locked --manifest-path native/Cargo.toml -j 2
    if ($LASTEXITCODE) { throw 'Native build failed' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $out = Join-Path $PWD 'dist'
    [void][IO.Directory]::CreateDirectory($out)
    $zip = Join-Path $out 'shadow-payload.zip'
    if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip }
    $archive = [IO.Compression.ZipFile]::Open($zip,'Create')
    try {
        $files = @('main.py','setup/Shadow.ico','LICENSE','.env.example','requirements-agent.txt','requirements-desktop.txt',
                   'core/agent/conversation_weights.json','native/target/debug/shadow.exe')
        foreach ($dir in 'core','ui','src') {
            $files += Get-ChildItem -Path $dir -Recurse -File -Include '*.py','*.html' |
                ForEach-Object { $_.FullName.Substring($PWD.Path.Length+1).Replace('\','/') }
        }
        foreach ($file in $files) {
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,(Resolve-Path $file).Path,$file)
        }
    } finally { $archive.Dispose() }
    $fx = Join-Path $env:windir 'Microsoft.NET\Framework64\v4.0.30319'
    $exe = Join-Path $out 'ShadowSetup.exe'
    $options = @('/nologo','/target:winexe','/win32icon:setup\Shadow.ico','/platform:x64','/optimize+','/codepage:65001',
        "/out:$exe", "/resource:$zip,payload", '/resource:setup\Shadow.ico,icon','/resource:setup\Installer.xaml,layout',
        '/reference:System.IO.Compression.dll','/reference:System.IO.Compression.FileSystem.dll',
        "/reference:$fx\WPF\PresentationFramework.dll","/reference:$fx\WPF\PresentationCore.dll",
        "/reference:$fx\WPF\WindowsBase.dll",'/reference:System.Xaml.dll','setup\Installer.cs')
    & "$fx\csc.exe" @options
    if ($LASTEXITCODE) { throw 'Installer build failed' }
    Remove-Item -LiteralPath $zip
    Get-FileHash -LiteralPath $exe -Algorithm SHA256
} finally { Pop-Location }
