# Python, pip and playwright write warnings to stderr all the time. With $ErrorActionPreference = 'Stop'
# PowerShell turns any stderr line from a native command into a terminating error, which stopped this launcher
# on a healthy machine. Failures are judged by exit codes below, never by stderr output.
$ErrorActionPreference = 'Continue'
if (Get-Variable -Name PSNativeCommandUseErrorActionPreference -ErrorAction SilentlyContinue) {
  $PSNativeCommandUseErrorActionPreference = $false
}
# pip's own logging fails on a Windows console that is not UTF-8, which is where "--- Logging error ---" came from.
$env:PYTHONUNBUFFERED = '1'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
$env:PIP_NO_INPUT = '1'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Say($en, $ar) { Write-Host "$en  |  $ar" }

function Fail($step, $en, $ar) {
  Write-Host ""
  Write-Host ("STEP FAILED: " + $step) -ForegroundColor Red
  Say $en $ar
  Write-Host ""
  Say 'This window stays open so the message above can be read.' 'النافذة دي هتفضل مفتوحة عشان تقري الرسالة اللي فوق.'
  Read-Host 'Press Enter to close this window / دوسي Enter عشان تقفلي النافذة'
  exit 1
}

# One way to run python, pip, playwright or node: stdout and stderr both land in the log, the console shows
# both streams, and the exit code is the only verdict. A missing command counts as a failure, not a crash.
function Invoke-Native {
  param([string]$Exe, [string[]]$Arguments, [string]$LogPath)
  if (-not $LogPath) { $LogPath = $script:log }
  if (-not (Get-Command $Exe -ErrorAction SilentlyContinue)) { return 9009 }
  # A single writer handles both streams. Native stderr arrives as ErrorRecord on Windows PowerShell.
  & $Exe @Arguments 2>&1 | ForEach-Object { $_.ToString() } |
    Tee-Object -FilePath $LogPath -Append | Out-Host
  return $LASTEXITCODE
}

function Show-LogTail($LogPath, $Lines) {
  if (-not $Lines) { $Lines = 20 }
  if (Test-Path $LogPath) {
    Write-Host ""
    Say "The last lines of the log ($LogPath):" "آخر سطور السجل ($LogPath):"
    Get-Content -Path $LogPath -Tail $Lines -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "  $_" }
  }
}

Write-Host "============================================"
Write-Host " UGENTIX"
Write-Host "============================================"

$app = Join-Path $root 'ugentix-backend'
if (-not (Test-Path (Join-Path $app 'requirements.txt'))) { $app = $root }
if (-not (Test-Path (Join-Path $app 'requirements.txt'))) {
  Fail 'locate' 'requirements.txt was not found next to this launcher.' 'ملف requirements.txt مش موجود جنب اللانشر.'
}

$venv = Join-Path $root '.venv'
$py   = Join-Path $venv 'Scripts\python.exe'
$log  = Join-Path $root 'launcher-log.txt'

# ---------- 1. Python 3.12 ----------
Write-Host ""
Say "[1/6] Python 3.12" "[1/6] بايثون 3.12"
$pybase = $null
try { & py -3.12 -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $pybase = @('py','-3.12') } } catch {}
if (-not $pybase) {
  try {
    $v = & python -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($v -eq '3.12') { $pybase = @('python') }
  } catch {}
}
if (-not $pybase) {
  Say 'Installing Python 3.12 ...' 'بنزّل بايثون 3.12 ...'
  $winget = Get-Command winget -ErrorAction SilentlyContinue
  if ($winget) {
    $null = Invoke-Native 'winget' @('install','--id','Python.Python.3.12','-e','--source','winget','--accept-package-agreements','--accept-source-agreements','--silent') $log
  }
  try { & py -3.12 -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $pybase = @('py','-3.12') } } catch {}
}
if (-not $pybase) {
  Say 'Downloading the official installer ...' 'بنزّل المثبّت الرسمي ...'
  $exe = Join-Path $env:TEMP 'python-3.12-amd64.exe'
  try {
    Invoke-WebRequest -UseBasicParsing 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' -OutFile $exe
    Start-Process -FilePath $exe -ArgumentList '/quiet','InstallAllUsers=0','PrependPath=1','Include_launcher=1' -Wait
  } catch { Fail 'python-download' 'Could not download or run the Python installer.' 'مش قادر أنزّل أو أشغّل مثبّت بايثون.' }
  try { & py -3.12 -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $pybase = @('py','-3.12') } } catch {}
}
if (-not $pybase) { Fail 'python' 'Python 3.12 is still missing. Install it from python.org and run this again.' 'بايثون 3.12 لسه مش موجود. سطّبيه من python.org وشغّلي الملف تاني.' }
Say 'OK' 'تم'

# ---------- 2. venv ----------
Write-Host ""
Say "[2/6] Environment" "[2/6] البيئة"
if (-not (Test-Path $py)) {
  $venvArgs = @()
  if ($pybase.Count -gt 1) { $venvArgs += $pybase[1] }
  $venvArgs += @('-m','venv',$venv)
  $null = Invoke-Native $pybase[0] $venvArgs $log
}
if (-not (Test-Path $py)) { Fail 'venv' 'The virtual environment could not be created. See launcher-log.txt.' 'مش قادر أعمل البيئة. بصّي في launcher-log.txt.' }
Say 'OK' 'تم'

# ---------- 3. dependencies ----------
Write-Host ""
Say "[3/6] Dependencies (this takes a few minutes the first time)" "[3/6] الباكدجات (أول مرة بتاخد دقايق)"
$deps = Join-Path $venv '.deps-ok'
$requirements = Join-Path $app 'requirements.txt'
$requirementsHash = (Get-FileHash -LiteralPath $requirements -Algorithm SHA256).Hash
if ((Get-Content -LiteralPath $deps -Raw -ErrorAction SilentlyContinue) -ne $requirementsHash) {
  # Upgrading pip is a convenience, not a requirement: if it fails, say so and carry on to the real install.
  $upgrade = Invoke-Native $py @('-m','pip','install','--no-input','--disable-pip-version-check','--upgrade','pip') $log
  if ($upgrade -ne 0) {
    Say 'pip could not upgrade itself; carrying on with the installed pip.' 'مش قادر أحدّث pip نفسه، وهكمّل بالنسخة الموجودة.'
  }
  $install = Invoke-Native $py @('-m','pip','install','--no-input','--disable-pip-version-check','-r',$requirements) $log
  if ($install -ne 0) {
    Show-LogTail $log 25
    Fail 'pip' "Installing the packages failed (pip exit code $install). The reason is in launcher-log.txt, next to this file." "تسطيب الباكدجات فشل (كود pip هو $install). السبب مكتوب في launcher-log.txt جنب الملف ده."
  }
  Set-Content -LiteralPath $deps -Value $requirementsHash -NoNewline -ErrorAction Stop
}
Say 'OK' 'تم'

# ---------- 4. chromium ----------
Write-Host ""
Say "[4/6] Chromium browser" "[4/6] متصفح كروميوم"
$chrom = Join-Path $venv '.chromium-ok'
if (-not (Test-Path $chrom)) {
  $chromium = Invoke-Native $py @('-m','playwright','install','chromium') $log
  if ($chromium -ne 0) {
    Show-LogTail $log 25
    Fail 'chromium' "Downloading the browser failed (exit code $chromium). The reason is in launcher-log.txt, next to this file." "تنزيل المتصفح فشل (كود الخروج $chromium). السبب مكتوب في launcher-log.txt جنب الملف ده."
  }
  New-Item -ItemType File -Path $chrom -Force | Out-Null
}
Say 'OK' 'تم'

# ---------- 5. keys ----------
Write-Host ""
Say "[5/6] Keys" "[5/6] المفاتيح"
$envFile = Join-Path $app '.env'
if (-not (Test-Path $envFile)) {
  $example = Join-Path $app '.env.example'
  if (Test-Path $example) {
    Copy-Item $example $envFile
    Write-Host ""
    Say 'A settings file was created and is open in Notepad.' 'عملتلك ملف إعدادات وفتحته في المفكرة.'
    Say 'Paste your key on the line GEMINI_API_KEY= (nothing else on that line), save, close Notepad.' 'حطي المفتاح على السطر GEMINI_API_KEY= (مفيش حاجة تانية على السطر)، احفظي، واقفلي المفكرة.'
    Start-Process notepad.exe $envFile -Wait
  }
}
# The settings file must really carry a key before the app is worth starting: an empty key opens the app but
# leaves every check unable to analyse anything, which reads as "nothing works".
# Notepad adds .txt to a name it does not recognise: say so in Arabic and open the folder instead of starting blind.
$envTxt = Join-Path $app '.env.txt'
if ((Test-Path $envTxt) -and -not (Test-Path $envFile)) {
  Write-Host ""
  Say 'The settings file is named .env.txt, and the app only reads .env.' 'ملف الإعدادات اسمه .env.txt، والبرنامج بيقرا .env بس.'
  Say 'Right-click it, Rename, delete the .txt at the end, and keep the name .env.' 'كليك يمين عليه، Rename، امسحي .txt من الآخر، وسيبي الاسم .env.'
  Start-Process explorer.exe $app
  Read-Host 'Press Enter to close this window / دوسي Enter عشان تقفلي النافذة'
  exit 0
}
# Read the file the way the app reads it now: any encoding, with or without quotes and trailing spaces.
$envText = ''
if (Test-Path $envFile) { $envText = Get-Content -Path $envFile -Raw -ErrorAction SilentlyContinue }
# Any one key is enough to run, and keys are pasted inside the app now, so a missing key must never stop the
# launcher: it opens, and the app itself says which parts a key would unlock.
$hasKey = $envText -match '(?m)^\s*(GEMINI_API_KEY|GROQ_API_KEY|TAVILY_API_KEY|LLM_API_KEY)\s*=\s*["'']?\S+'
if (-not $hasKey) {
  Write-Host ""
  Say 'No key in the settings file yet. The app opens anyway.' 'لسه مفيش مفتاح في ملف الإعدادات. البرنامج هيفتح برضه.'
  Say 'Open the app, go to the providers page, and paste a key there; nothing needs editing by hand.' 'افتحي البرنامج، روحي لصفحة المزوّدين، والصقي المفتاح هناك؛ مش محتاجة تعدّلي أي ملف بإيدك.'
}
Say 'OK' 'تم'

# ---------- 6. start ----------
Write-Host ""
Say "[6/6] Starting UGENTIX" "[6/6] بشغّل UGENTIX"
$port = 8000
$listener = $null
for ($p = 8000; $p -lt 8020; $p++) {
  try {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $p)
    $listener.Start(); $port = $p; $listener.Stop(); break
  } catch { $listener = $null }
}
if (-not $listener -and $port -eq 8000) { $port = 8000 }

$env:LLM_MODE = 'require'
$env:UGENTIX_LLM_FAILOVER = '1'
$env:LLM_PROVIDER = 'gemini'
$env:UGENTIX_LLM_FALLBACK = 'groq'
$serverLog = Join-Path $root 'server-log.txt'
$uvArgs = @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port',"$port")
$proc = Start-Process -FilePath $py -ArgumentList $uvArgs -WorkingDirectory $app -WindowStyle Hidden -PassThru -RedirectStandardOutput $serverLog -RedirectStandardError "$serverLog.err"

$url = "http://127.0.0.1:$port/"
$ready = $false
for ($i = 0; $i -lt 90; $i++) {
  Start-Sleep -Seconds 1
  try {
    $r = Invoke-WebRequest -UseBasicParsing "$($url)api/health" -TimeoutSec 2
    if ($r.StatusCode -eq 200) { $ready = $true; break }
  } catch {}
}
if (-not $ready) { Fail 'start' 'The server did not answer. Send me server-log.txt.' 'السيرفر مردّش. ابعتيلي ملف server-log.txt.' }

Write-Host ""
Say "UGENTIX is running at $url" "البرنامج شغال على العنوان ده"
Say 'To stop it, close this window.' 'عشان توقّفيه، اقفلي النافذة دي.'
Start-Process $url
Write-Host ""
Read-Host 'Press Enter to close this window (the app keeps running) / دوسي Enter عشان تقفلي النافذة (البرنامج هيفضل شغال)'
