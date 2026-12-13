$ErrorActionPreference = 'Stop'
$env:PYTHONUNBUFFERED = '1'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Say($en, $ar) { Write-Host "$en  |  $ar" }

function Fail($step, $en, $ar) {
  Write-Host ""
  Write-Host ("STEP FAILED: " + $step) -ForegroundColor Red
  Say $en $ar
  exit 1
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
    & winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements --silent 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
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
  if ($pybase.Count -gt 1) { & $pybase[0] $pybase[1] -m venv $venv 2>&1 | Out-File -FilePath $log -Append -Encoding utf8 }
  else { & $pybase[0] -m venv $venv 2>&1 | Out-File -FilePath $log -Append -Encoding utf8 }
}
if (-not (Test-Path $py)) { Fail 'venv' 'The virtual environment could not be created. See launcher-log.txt.' 'مش قادر أعمل البيئة. بصّي في launcher-log.txt.' }
Say 'OK' 'تم'

# ---------- 3. dependencies ----------
Write-Host ""
Say "[3/6] Dependencies (this takes a few minutes the first time)" "[3/6] الباكدجات (أول مرة بتاخد دقايق)"
$deps = Join-Path $venv '.deps-ok'
if (-not (Test-Path $deps)) {
  & $py -m pip install --upgrade pip 2>&1 | Tee-Object -FilePath $log -Append
  & $py -m pip install -r (Join-Path $app 'requirements.txt') 2>&1 | Tee-Object -FilePath $log -Append
  if ($LASTEXITCODE -ne 0) { Fail 'pip' 'pip install failed. Send me the last lines of launcher-log.txt.' 'تسطيب الباكدجات فشل. ابعتيلي آخر سطور launcher-log.txt.' }
  New-Item -ItemType File -Path $deps -Force | Out-Null
}
Say 'OK' 'تم'

# ---------- 4. chromium ----------
Write-Host ""
Say "[4/6] Chromium browser" "[4/6] متصفح كروميوم"
$chrom = Join-Path $venv '.chromium-ok'
if (-not (Test-Path $chrom)) {
  & $py -m playwright install chromium 2>&1 | Tee-Object -FilePath $log -Append
  if ($LASTEXITCODE -ne 0) { Fail 'chromium' 'Chromium install failed. Send me the last lines of launcher-log.txt.' 'تنزيل المتصفح فشل. ابعتيلي آخر سطور launcher-log.txt.' }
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
$hasKey = $envText -match '(?m)^\s*GEMINI_API_KEY\s*=\s*["'']?\S+'
if (-not $hasKey) {
  Write-Host ""
  Say 'No GEMINI_API_KEY in the settings file yet.' 'لسه مفيش مفتاح Gemini في ملف الإعدادات.'
  Say 'Open it, paste the key after GEMINI_API_KEY= on its own line, save, then run start-ugentix.bat again.' 'افتحي الملف، والصقي المفتاح بعد GEMINI_API_KEY= لوحده على السطر، احفظي، وشغّلي start-ugentix.bat تاني.'
  Say 'The app will still open without a key, but a check will say which parts could not run.' 'البرنامج هيفتح من غير مفتاح برضه، بس الفحص هيقول إن أجزاء ما اشتغلتش.'
  Start-Process notepad.exe $envFile
  Read-Host 'Press Enter to close this window / دوسي Enter عشان تقفلي النافذة'
  exit 0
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
