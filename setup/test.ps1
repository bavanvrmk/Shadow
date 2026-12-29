# Run with Windows PowerShell 5.1 in STA mode, with Python and agy already on PATH.
param([switch]$LayoutOnly)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationFramework
$exe = Join-Path $PSScriptRoot '..\dist\ShadowSetup.exe'
$assembly = [Reflection.Assembly]::Load([IO.File]::ReadAllBytes((Resolve-Path $exe).Path))
$window = [Windows.Markup.XamlReader]::Load($assembly.GetManifestResourceStream('layout'))
foreach($name in 'Header','Steps','Headline','Subtitle','Progress','Shortcut','Details','Primary','Secondary','CloseButton') {
    if (!$window.FindName($name)) { throw "Missing $name" }
}
$window.Close()
if ($LayoutOnly) { return }
Get-Command agy.exe,python.exe -ErrorAction Stop | Out-Null
$type = $assembly.GetType('Installer')
$flags = [Reflection.BindingFlags]'Static,NonPublic'
$test = Join-Path $env:TEMP ('Shadow smoke '+[guid]::NewGuid())
$root = Join-Path $test 'Shadow'
[void][IO.Directory]::CreateDirectory($test)
Write-Output $test
$paths = @{
    Root=$root
    Log=(Join-Path $test 'test.log')
    Python=(Join-Path $root '.venv\Scripts\python.exe')
}
foreach ($key in $paths.Keys) { $type.GetField($key,$flags).SetValue($null,$paths[$key]) }
$method = $type.GetMethod('Install',$flags)
$menu = Join-Path $test 'Menu'
$desktop = Join-Path $test 'Desktop'
$method.Invoke($null,@($menu.ToString(),$desktop.ToString()))
foreach ($dir in $menu,$desktop) {
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $dir 'Shadow.lnk'))
    if ($link.WorkingDirectory -ne $root -or !(Test-Path $link.TargetPath)) { throw 'Shortcut failed' }
}
$other = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop 'Shadow.lnk'))
$other.WorkingDirectory = $test
$other.Save()
Add-Content (Join-Path $root '.env') '# smoke test'
$method.Invoke($null,@($menu.ToString(),$desktop.ToString()))
if (!(Select-String -Quiet -SimpleMatch '# smoke test' (Join-Path $root '.env'))) { throw 'Configuration lost' }
if (!(Test-Path (Join-Path $desktop 'Shadow (installed).lnk'))) { throw 'Existing shortcut replaced' }
Write-Output 'Install, shortcuts and repair passed'
