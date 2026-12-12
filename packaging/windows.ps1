$ErrorActionPreference = "Stop"
$version = $env:GITHUB_REF_NAME.Substring(1)
$compiler = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'
if (!(Test-Path $compiler)) {
    choco install innosetup --no-progress --yes
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup installation failed." }
}
$runtime = Join-Path $PWD 'build\WebView2.exe'
Invoke-WebRequest -Uri 'https://go.microsoft.com/fwlink/p/?LinkId=2124701' -OutFile $runtime
$signature = Get-AuthenticodeSignature $runtime
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'CN=Microsoft Corporation,' -or (Get-Item $runtime).Length -lt 50MB) {
    throw "Expected the Microsoft-signed x64 WebView2 offline installer."
}
$sign = $env:WINDOWS_CERTIFICATE -and $env:WINDOWS_CERTIFICATE_PASSWORD
function Set-AtlasSignature($path) {
    $sig = Set-AuthenticodeSignature -FilePath $path -Certificate $cert -HashAlgorithm SHA256 -TimestampServer 'http://timestamp.digicert.com'
    if ($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate) { throw "Authenticode signing failed." }
}
try {
    if ($sign) {
        $pfx = Join-Path $env:RUNNER_TEMP 'atlas.pfx'
        [IO.File]::WriteAllBytes($pfx, [Convert]::FromBase64String($env:WINDOWS_CERTIFICATE))
        $pass = ConvertTo-SecureString $env:WINDOWS_CERTIFICATE_PASSWORD -AsPlainText -Force
        $cert = Import-PfxCertificate -FilePath $pfx -CertStoreLocation Cert:\CurrentUser\My -Password $pass |
            Where-Object { $_.HasPrivateKey } | Select-Object -First 1
        Set-AtlasSignature 'build\desktop\Photo Atlas\Photo Atlas.exe'
    }
    & $compiler "/DVersion=$version" 'packaging\windows.iss'
    if ($LASTEXITCODE -ne 0) { throw "Installer compilation failed." }
    if ($sign) { Set-AtlasSignature "dist\Photo-Atlas-v$version-Windows-x64.exe" }
    "signed=$($sign.ToString().ToLowerInvariant())" >> $env:GITHUB_OUTPUT
} finally {
    if ($pfx) { Remove-Item $pfx -ErrorAction SilentlyContinue }
    if ($cert) { Remove-Item "Cert:\CurrentUser\My\$($cert.Thumbprint)" -DeleteKey }
}
