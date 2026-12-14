# Windows x64, optional. Only fetch pinned binaries after the user starts this script.
param([string]$Directory = (Join-Path $PSScriptRoot 'local-ai'))
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $Directory | Out-Null
$Directory = (Resolve-Path -LiteralPath $Directory).Path
function Get-VerifiedFile([string]$Url, [string]$FileName, [string]$Sha256, [long]$ExpectedSize) {
    $dest = Join-Path $Directory $FileName
    $part = "$dest.partial"
    if (Test-Path -LiteralPath $dest) {
        if ((Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash -ne $Sha256) {
            throw "Existing file does not match the published checksum: $dest"
        }
        return
    }
    if (!(Test-Path -LiteralPath $part) -or (Get-Item -LiteralPath $part).Length -lt $ExpectedSize) {
        & curl.exe --fail --show-error --location --proto '=https' --proto-redir '=https' --continue-at - --output $part $Url
        if ($LASTEXITCODE -ne 0) { throw 'Download interrupted. Re-run this script to resume.' }
    }
    if ((Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash -ne $Sha256) {
        throw "Checksum mismatch. No software started: $part"
    }
    Move-Item -LiteralPath $part -Destination $dest
}
Get-VerifiedFile 'https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen3-4B-Instruct-2507-Q4_K_M.gguf' 'Qwen3-4B-Instruct-2507-Q4_K_M.gguf' '3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597' 2497281120
Get-VerifiedFile 'https://github.com/ggml-org/llama.cpp/releases/download/b13269/llama-b13269-bin-win-vulkan-x64.zip' 'engine.zip' '54d8616d3d0578d1244d015a2a8c3402da8acff10c6e5be25f439ba4f4ff48d9' 30464111
$engine = Join-Path $Directory 'engine'
Expand-Archive -LiteralPath (Join-Path $Directory 'engine.zip') -DestinationPath $engine -Force
if (!(Test-Path -LiteralPath (Join-Path $engine 'llama-server.exe'))) { throw 'The model server was not found.' }
$backend = Join-Path $PSScriptRoot 'ugentix-backend'
if (!(Test-Path -LiteralPath $backend)) { throw 'Run this installer from the Ugentix project.' }
$marker = Join-Path $backend '.local-writer-path'
[IO.File]::WriteAllText($marker, $Directory, [Text.UTF8Encoding]::new($false))
Write-Host 'Verified and installed. Restart Ugentix to use the local writer.'
