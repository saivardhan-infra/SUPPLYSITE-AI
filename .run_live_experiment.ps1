```powershell
$ErrorActionPreference = "Stop"

$env:PYTHON_DOTENV_DISABLED = "1"
$secret = Read-Host "Enter DATABASE_URL" -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)

try {
    $env:DATABASE_URL = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)

    & ".\.venv\Scripts\python.exe" "scripts\generate_live_fairness_experiment_report.py"

    if ($LASTEXITCODE -ne 0) {
        throw "Live experiment failed with exit code $LASTEXITCODE"
    }
}
finally {
    Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue

    if ($ptr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    }

    Remove-Variable secret, ptr -ErrorAction SilentlyContinue
}
