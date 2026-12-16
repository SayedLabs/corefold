# Measures how much memory and CPU the built Rakiza Core uses on a real Windows PC, in the moments
# people actually meet: waiting in the tray, with the window open, after converting, after the window
# is closed, and after doing the same things again and again (to catch memory that's never handed back).
# Run after scripts\build.ps1. Writes a Markdown table to the file given (and prints it).
param([string]$Out = "measure\results.md")

$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
Set-Location $Root
New-Item -ItemType Directory -Force (Split-Path $Out) | Out-Null

# a clean start: no first-run window, no update check, no tour
$cfg = Join-Path $env:APPDATA "Rakiza Core"
New-Item -ItemType Directory -Force $cfg | Out-Null
$work = Join-Path $env:TEMP "corefold-measure"
Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$work\out" | Out-Null
# every tool in use (the most Rakiza Core does while it waits in the tray)
$py = Join-Path $Root ".venv\Scripts\python.exe"
$ready = @(& $py -c "from corefold import tools; print('\n'.join(t.id for t in tools.ready()))")
@{ first_run = $false; tour_done = $true; check_updates = $false; output_folder = "$work\out";
   sound = "off"; known_tools = $ready; tools_off = @() } | ConvertTo-Json | Set-Content -Encoding utf8 "$cfg\settings.json"

# test files: a 12-megapixel photo and a 20-second 1080p video
& $py -c @"
from PIL import Image
r = Image.effect_noise((4000, 3000), 60)
Image.merge('RGB', (r, r.rotate(180), r.transpose(Image.FLIP_LEFT_RIGHT))).save(r'$work\photo.png')
Image.radial_gradient('L').resize((1200, 900)).convert('RGB').save(r'$work\small.png')
"@
$ff = Join-Path $Root "vendor\ffmpeg\ffmpeg.exe"
& $ff -hide_banner -loglevel error -f lavfi -i "testsrc2=size=1920x1080:rate=30:duration=20" `
    -f lavfi -i "sine=frequency=440:duration=20" -c:v libx264 -preset veryfast -c:a aac -shortest "$work\clip.mp4"

foreach ($f in "photo.png", "small.png", "clip.mp4") {
    if (-not (Test-Path "$work\$f")) { throw "couldn't make the test file $f" }
}

$exe = Resolve-Path "dist\RakizaCore\RakizaCore.exe"
$env:COREFOLD_MEMLOG = "1"   # the app writes its memory to its log at each step
$log = Join-Path $env:LOCALAPPDATA "Rakiza Core\rakizacore.log"
Remove-Item $log -ErrorAction SilentlyContinue

$clock = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process $exe -ArgumentList "--background" -PassThru
while (-not (Test-Path $log) -and $clock.Elapsed.TotalSeconds -lt 30) { Start-Sleep -Milliseconds 50 }
$startSeconds = [math]::Round($clock.Elapsed.TotalSeconds, 2)

$rows = New-Object System.Collections.Generic.List[string]
$cores = [Environment]::ProcessorCount
function MB($b) { [math]::Round($b / 1MB, 1) }

# memory now, and the CPU used over the next $seconds (0 = don't measure CPU)
function Snap([string]$what, [int]$seconds = 0) {
    $p.Refresh()
    if ($p.HasExited) { throw "Rakiza Core stopped by itself during '$what' (exit code $($p.ExitCode))" }
    $cpu = ""
    if ($seconds -gt 0) {
        $before = $p.TotalProcessorTime
        Start-Sleep $seconds
        $p.Refresh()
        $used = ($p.TotalProcessorTime - $before).TotalSeconds
        $cpu = "$([math]::Round(100 * $used / $seconds, 2)) % of one core"
    }
    $row = "| $what | **$(MB $p.WorkingSet64) MB** | $(MB $p.PrivateMemorySize64) MB | $($p.Threads.Count) | $($p.HandleCount) | $cpu |"
    $rows.Add($row)
    Write-Host $row
}
function Count([string]$pattern) { @(Select-String -Path $log -Pattern $pattern -SimpleMatch).Count }
function Send([string[]]$arguments) {
    Start-Process $exe -ArgumentList $arguments -Wait
}
function CloseWindow {
    $p.Refresh()
    if ($p.MainWindowHandle -ne [IntPtr]::Zero) { [void]$p.CloseMainWindow() }
}
function Converted([int]$atLeast, [int]$timeout = 120) {
    $c = [Diagnostics.Stopwatch]::StartNew()
    # new files anywhere in the test folder (next to the originals, or in the output folder)
    while ((Get-ChildItem $work -File -Recurse -ErrorAction SilentlyContinue).Count - 3 -lt $atLeast -and
           $c.Elapsed.TotalSeconds -lt $timeout) { Start-Sleep -Milliseconds 250 }
    Start-Sleep 2
}

# the quick menu's shortcut (Ctrl+Alt+Space), pressed the way a person would
Add-Type -Name Keys -Namespace Measure -MemberDefinition '[DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);'
function Press([byte[]]$keys) {
    foreach ($k in $keys) { [Measure.Keys]::keybd_event($k, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds 30 }
    for ($i = $keys.Count - 1; $i -ge 0; $i--) { [Measure.Keys]::keybd_event($keys[$i], 0, 2, [UIntPtr]::Zero) }
}

Start-Sleep 70   # start-up work finished and memory handed back (it tidies 45 s after starting)
Snap "Waiting in the tray (3 minutes)" 180

Send @("--page", "Home");          Start-Sleep 4; Snap "Window open: Home" 20
Send @("--page", "Converter");     Start-Sleep 3; Snap "Window open: Converter"
Send @("--page", "Apps");          Start-Sleep 15; Snap "Window open: Uninstaller (list loaded)" 20
Send @("--page", "History");       Start-Sleep 3; Snap "Window open: History"
Send @("--page", "Look");          Start-Sleep 3; Snap "Window open: Look (wheel previews)"
foreach ($page in "PDF", "Organizer", "Startup", "Scan", "Changes") {
    Send @("--page", $page);       Start-Sleep 4; Snap "Window open: $page"
}
CloseWindow;                        Start-Sleep 5; Snap "Window just closed" 20
Start-Sleep 100;                                   Snap "Window closed for 2 minutes (freed)" 30

Press 0x11, 0x12, 0x20;            Start-Sleep 3; Snap "Quick menu open"
Press 0x1B;                        Start-Sleep 3; Snap "Quick menu just closed"
Start-Sleep 115;                                  Snap "Quick menu closed for 2 minutes" 30

$n = 0
Send @("--run", "image:webp", "$work\photo.png");  $n++; Converted $n; Snap "Just converted a 12 MP photo to WebP"
Start-Sleep 6;                                                         Snap "Six seconds after converting"
Start-Sleep 60;                                                        Snap "A minute after converting"
Send @("--run", "image:cutout", "$work\small.png"); $n++; Converted $n 300; Snap "Just removed a background (AI model loaded)"
Start-Sleep 60;                                                         Snap "A minute after removing a background"
Send @("--run", "video:mp3", "$work\clip.mp4");    $n++; Converted $n; Snap "Just took the sound out of a 1080p video"
Send @("--run", "video:gif", "$work\clip.mp4");    $n++; Converted $n 300; Snap "Just made a GIF from it"
Start-Sleep 60;                                                        Snap "A minute after the video jobs"

# the same things ten times: memory should come back to where it was
for ($i = 0; $i -lt 10; $i++) {
    Send @("--page", "Home"); Start-Sleep 2
    Send @("--page", "Apps"); Start-Sleep 4
    CloseWindow; Start-Sleep 1
    Send @("--run", "image:jpg", "$work\photo.png"); $n++; Converted $n
}
Start-Sleep 5;   Snap "After 10 rounds of open, Uninstaller, close, convert"
Start-Sleep 110; Snap "Two minutes later (window freed, memory tidied)" 60

# the window left open behind another program (people often leave it so for hours)
Send @("--page", "Home"); Start-Sleep 4;           Snap "Window open again: Home"
$other = Start-Process notepad -PassThru; Start-Sleep 130
Snap "Window open behind another program (2 minutes)" 20
Stop-Process -Id $other.Id -Force -ErrorAction SilentlyContinue

# Space: a map of a big folder, then Space left for another page (the map is let go after 5 minutes)
$space = "$env:ProgramFiles"
$maps = Count "space map made"
Send @("--space", "`"$space`"")
$c = [Diagnostics.Stopwatch]::StartNew()
while ((Count "space map made") -le $maps -and $c.Elapsed.TotalSeconds -lt 600) { Start-Sleep 2 }
Start-Sleep 3;                                     Snap "Space map of Program Files shown ($([int]$c.Elapsed.TotalSeconds) s)"
Send @("--page", "Home"); Start-Sleep 320;         Snap "Space left for 5 minutes (map let go)" 20
CloseWindow; Start-Sleep 120;                      Snap "Window closed for 2 minutes after Space" 30

# ---- the built app, end to end (the way people use it)
$checks = New-Object System.Collections.Generic.List[string]
function Check([bool]$ok, [string]$what) {
    $line = "- $(if ($ok) { 'ok' } else { '**FAIL**' }): $what"
    $checks.Add($line)
    Write-Host $line
}

# Changes' look: a small copy that starts, reads, writes down what it found and quits (the copy in the tray
# only keeps a timer for it). How long it takes and the most memory it uses, twice: the second has the
# signatures it read the first time.
$last = Join-Path $env:LOCALAPPDATA "Rakiza Core\Changes\last.json"
foreach ($round in "first", "second") {
    $c = [Diagnostics.Stopwatch]::StartNew()
    $h = Start-Process $exe -ArgumentList "--changes-look", "--files" -PassThru
    $null = $h.Handle   # (kept, so its exit code can be read once it has quit)
    $hPeak = 0
    while (-not $h.HasExited -and $c.Elapsed.TotalSeconds -lt 180) {
        try { $h.Refresh(); if ($h.PeakWorkingSet64 -gt $hPeak) { $hPeak = $h.PeakWorkingSet64 } } catch { }
        Start-Sleep -Milliseconds 100
    }
    $took = [math]::Round($c.Elapsed.TotalSeconds, 1)
    if (-not $h.HasExited) { Stop-Process -Id $h.Id -Force -ErrorAction SilentlyContinue }
    $rows.Add("| Changes' look, $round time (a small copy that reads and quits) | **$(MB $hPeak) MB** at most | | | | took $took s |")
    Check ($h.HasExited -and $h.ExitCode -eq 0) "Changes' look ($round) finished by itself in $took s (exit code $($h.ExitCode))"
}
Check (Test-Path $last) "Changes' look wrote down what it found"
if (Test-Path $last) {
    $found = Get-Content $last -Raw | ConvertFrom-Json
    Check (@($found.problems).Count -eq 0) "Changes' look could read everything ($(@($found.problems) -join ', '))"
    Write-Host "Changes: $(@($found.state).Count) standing, $(@($found.fresh).Count) new, $(@($found.files_new).Count) new files, $($found.running.count) running"
}
$helpers = @(Get-CimInstance Win32_Process -Filter "Name = 'RakizaCore.exe'" | Where-Object { $_.CommandLine -like "*--changes-look*" }).Count
Check ($helpers -eq 0) "no copy of Changes' look is left running ($helpers)"

# Microsoft Defender looks through the built app's files (the files as they are: what the app does while it
# runs is watched by Defender on each person's PC, and isn't tried here)
$mp = Join-Path $env:ProgramFiles "Windows Defender\MpCmdRun.exe"
if (Test-Path $mp) {
    $said = & $mp -Scan -ScanType 3 -File (Resolve-Path "dist\RakizaCore").Path -DisableRemediation 2>&1 | Out-String
    $code = $LASTEXITCODE
    Write-Host $said
    Check ($code -eq 0) "Microsoft Defender finds nothing in the built app's files (exit code $code)"
} else {
    $checks.Add("- not checked: Microsoft Defender's scanner isn't on this PC")
}

$cmd = (Get-ItemProperty "HKCU:\Software\Classes\Corefold.Archive\shell\open\command" -ErrorAction SilentlyContinue).'(default)'  # keep-name (core.KEEP_ID)
Check ($cmd -like "*RakizaCore.exe*--browse*") "archives can be opened with Rakiza Core (Open with: $cmd)"
$ow = Get-ItemProperty "HKCU:\Software\Classes\.zip\OpenWithProgids" -ErrorAction SilentlyContinue
Check ($null -ne $ow -and $null -ne $ow.'Corefold.Archive') "Rakiza Core is listed under Open with for .zip"  # keep-name
$zip = "$work\docs.zip"
& $py -c "import zipfile; z = zipfile.ZipFile(r'$zip', 'w'); [z.writestr(f'Reports/r{i}.txt', 'x' * 100) for i in range(30)]; z.close()"
$before = Count "archive window opened"
Start-Process $exe -ArgumentList @("--browse", "`"$zip`"") -Wait   # what a double-click runs
Start-Sleep 4
Check ((Count "archive window opened") -gt $before) "a double-clicked archive opens in Rakiza Core (while it runs)"
Check ((Count "background remover helper started") -ge 1) "the background remover ran in its helper"
$helpers = @(Get-CimInstance Win32_Process -Filter "Name = 'RakizaCore.exe'" | Where-Object { $_.CommandLine -like "*--bg-worker*" }).Count
Check ($helpers -eq 0) "no background remover helper is left running ($helpers)"

# Quick look plays videos and songs with Qt's player and its FFmpeg: they must be in the build (the Player itself has
# moved to Rakiza Play)
Check (@(Get-ChildItem "dist\RakizaCore" -Recurse -Filter "ffmpegmediaplugin.dll").Count -ge 1) "the build has Qt's player (FFmpeg plugin) for Quick look"

$p.Refresh()
$peak = MB $p.PeakWorkingSet64
$kids = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($p.Id)").Count
$size = [math]::Round(((Get-ChildItem "dist\RakizaCore" -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB, 0)

$text = @"
## How light Rakiza Core is

| Moment | Memory (Task Manager) | Private memory | Threads | Handles | CPU |
|---|---|---|---|---|---|
$($rows -join "`n")

- Started (log file opened) after **$startSeconds s**
- Most memory used at any moment: $peak MB
- Processes still running under Rakiza Core at the end: $kids
- App folder: $size MB
- Machine: GitHub windows-latest, $cores cores

## The built app, end to end

$($checks -join "`n")
"@
$text | Out-File -Encoding utf8 $Out
Write-Host $text
Stop-Process -Id $p.Id -Force
Start-Sleep 2

# a double-click while Rakiza Core isn't running starts it with the archive open
$before = Count "archive window opened"
$p2 = Start-Process $exe -ArgumentList @("--browse", "`"$zip`"") -PassThru
Start-Sleep 8
Check ((Count "archive window opened") -gt $before) "a double-clicked archive opens Rakiza Core when it wasn't running"
Stop-Process -Id $p2.Id -Force -ErrorAction SilentlyContinue
Start-Sleep 2

# what the uninstaller runs: the right-click menu and Open with are taken out
Start-Process $exe -ArgumentList "--remove-shell-menu" -Wait
Check (-not (Test-Path "HKCU:\Software\Classes\Corefold.Archive")) "uninstalling takes Rakiza Core out of Open with"  # keep-name
$ow = Get-ItemProperty "HKCU:\Software\Classes\.zip\OpenWithProgids" -ErrorAction SilentlyContinue
Check ($null -eq $ow -or $null -eq $ow.'Corefold.Archive') "…for .zip too"  # keep-name
Check (-not (Test-Path "HKCU:\Software\Classes\SystemFileAssociations\.jpg\shell\Corefold")) "…and the right-click menu"  # keep-name
"`n## Last checks`n`n$($checks[-4..-1] -join "`n")" | Out-File -Append -Encoding utf8 $Out
if (@($checks | Where-Object { $_ -like "*FAIL*" }).Count) { Write-Host "Some end-to-end checks failed" }
if (Test-Path $log) { Copy-Item $log (Join-Path (Split-Path $Out) "rakizacore.log") }
