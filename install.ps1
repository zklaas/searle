# Install Searle on Windows (current user, no admin needed).
#
#   powershell -ExecutionPolicy Bypass -File install.ps1
#
# Creates .venv in this folder with PyQt6, NumPy, UMAP and llama-cpp-python (a
# prebuilt wheel, so no compiler is needed), writes a `searle` command into a
# per-user bin folder on PATH, adds a Start-menu shortcut with Searle's icon, and
# installs claude-searle-docker (the locked-down container Claude writes in) next
# to that command. Settings go to %APPDATA%\Searle, built rooms to %LOCALAPPDATA%\Searle.
#
# Searle does not include a model: see the message at the end.
# Claude as the writer needs Docker Desktop, which on Windows needs WSL2.
param([string]$BinDir = "")

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $BinDir) { $BinDir = Join-Path $env:LOCALAPPDATA 'Programs\Searle\bin' }
$LlamaIndex = 'https://abetlen.github.io/llama-cpp-python/whl/cpu'

function Test-RealPython([string]$Exe) {
    if (-not $Exe -or -not (Test-Path -LiteralPath $Exe)) { return $false }
    if ($Exe -match '\\WindowsApps\\') { return $false }      # Microsoft Store stub
    try {
        $out = & $Exe -c 'import sys, struct; print(sys.version_info >= (3, 10) and struct.calcsize("P") == 8)' 2>$null
        return ($LASTEXITCODE -eq 0 -and "$out".Trim() -eq 'True')
    } catch { return $false }
}

function Find-Python {
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        foreach ($v in @('-3.13', '-3.12', '-3.11', '-3')) {
            try {
                $exe = (& $py.Source $v -c 'import sys; print(sys.executable)' 2>$null)
                if ($exe -and (Test-RealPython $exe.Trim())) { return $exe.Trim() }
            } catch { }
        }
    }
    $onPath = Get-Command python -ErrorAction SilentlyContinue
    if ($onPath -and (Test-RealPython $onPath.Source)) { return $onPath.Source }
    throw "No 64-bit Python 3.10+ found. Install one, then run this again:`n    winget install --id Python.Python.3.13 -e --scope user"
}

$python = Find-Python
Write-Host "Python: $python"
$venv = Join-Path $AppDir '.venv'
$vpy = Join-Path $venv 'Scripts\python.exe'
$vpyw = Join-Path $venv 'Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $vpy)) {
    & $python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create $venv" }
}
Write-Host "Installing PyQt6, NumPy and UMAP (a few minutes the first time)..."
& $vpy -m pip install --quiet --upgrade pip
& $vpy -m pip install --quiet PyQt6 numpy umap-learn
if ($LASTEXITCODE -ne 0) { throw "pip install PyQt6 numpy umap-learn failed" }
Write-Host "Installing llama-cpp-python (prebuilt, from $LlamaIndex)..."
& $vpy -m pip install --quiet --only-binary llama-cpp-python --extra-index-url $LlamaIndex 'llama-cpp-python>=0.3.22'
if ($LASTEXITCODE -ne 0) { throw "pip install llama-cpp-python failed" }
$llamaOk = $false
try {
    $null = & $vpy -c 'import llama_cpp' 2>$null
    $llamaOk = ($LASTEXITCODE -eq 0)
} catch { }
if (-not $llamaOk) {
    Write-Host ""
    Write-Host "llama-cpp-python is installed but does not load. It usually needs the Microsoft"
    Write-Host "Visual C++ Redistributable:  winget install --id Microsoft.VCRedist.2015+.x64 -e"
    Write-Host "Searle still works as a dictionary without it."
}

# `searle` command
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
$shim = Join-Path $BinDir 'searle.cmd'
Set-Content -LiteralPath $shim -Encoding ASCII -Value "@`"$vpy`" `"$AppDir\searle.py`" %*"
Write-Host "Installed: $shim"
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (-not $userPath) { $userPath = '' }
if (($userPath -split ';') -notcontains $BinDir) {
    [Environment]::SetEnvironmentVariable('Path', ($userPath.TrimEnd(';') + ';' + $BinDir).TrimStart(';'), 'User')
    Write-Host "Added $BinDir to your PATH (open a new terminal to use it)."
}

# claude-searle-docker, the container Claude writes in (into the same bin folder)
& $vpy (Join-Path $AppDir 'claude-searle-docker\claude-searle-docker') --install
if ($LASTEXITCODE -ne 0) { throw "Installing claude-searle-docker failed" }

# Start-menu shortcut (pythonw: no console window)
$startMenu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Searle.lnk'
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut($startMenu)
$lnk.TargetPath = $vpyw
$lnk.Arguments = "`"$AppDir\searle.py`""
$lnk.WorkingDirectory = $AppDir
$lnk.IconLocation = (Join-Path $AppDir 'icons\searle.ico')
$lnk.Description = "A Chinese Room: hanzi to English, with the instructions and the evidence"
$lnk.Save()
Write-Host "Start menu: $startMenu"

# The model
$models = Join-Path $AppDir 'models'
New-Item -ItemType Directory -Force -Path $models | Out-Null
if (-not (Get-ChildItem -LiteralPath $models -Filter *.gguf -ErrorAction SilentlyContinue)) {
    Write-Host ""
    Write-Host "Searle does not include a model. Download Tiny Aya Global (Q4_K_M GGUF,"
    Write-Host "about 2.1 GB, the file tiny-aya-global-q4_k_m.gguf) from Cohere Labs:"
    Write-Host "    https://huggingface.co/CohereLabs/tiny-aya-global-GGUF"
    Write-Host "and put the .gguf file in $models"
    Write-Host "The model is licensed separately by Cohere under CC-BY-NC 4.0 and Cohere's"
    Write-Host "acceptable-use policy (non-commercial use only); it is not covered by Searle's"
    Write-Host "licence. Without a model, Searle still works as a dictionary."
}

# What Claude as the writer still needs
$wslOk = $false
try {
    $null = & wsl.exe --status 2>$null
    $wslOk = ($LASTEXITCODE -eq 0)
} catch { }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host ""
    Write-Host "Claude as the writer needs Docker Desktop, which is not installed yet:"
    Write-Host "    winget install --id Docker.DockerDesktop -e"
    Write-Host "  or https://docs.docker.com/desktop/setup/install/windows-install/"
    Write-Host "Docker Desktop needs WSL2; its installer sets it up (or run:  wsl --install  and restart)."
    Write-Host "Tiny Aya can write without it (slowly)."
} elseif (-not $wslOk) {
    Write-Host ""
    Write-Host "Docker Desktop needs WSL2, which did not answer. Run:  wsl --install   (then restart)"
}
Write-Host ""
Write-Host "Done. Run it with:  searle      (or from the Start menu)"
