# Rakiza Labs' release key: every release's SHA256SUMS.txt is signed with it, here on the owner's PC, and every copy
# of Rakiza Core (from 2.5.0 on) installs an update only when that signature is good (installer\silent-update.ps1,
# corefold\updater.py). The private key never goes to GitHub: someone who got hold of the GitHub account could put
# a release there, but not sign it, so no copy would install it. See RELEASING.md.
#
#   powershell -ExecutionPolicy Bypass -File scripts\release-key.ps1 -Make
#       Once. Makes the MAIN key (kept in %LOCALAPPDATA%\Rakiza Labs\release-key, locked to this Windows account)
#       and the SPARE key: a file on the Desktop locked with a password you choose in a Windows window. Keep that
#       file somewhere else (a USB stick, your password manager) and the password in your password manager; then
#       delete it from the Desktop. Prints the public halves, which go into the app.
#       (Only makes what's missing: it never replaces a key that's there.)
#
#   powershell -ExecutionPolicy Bypass -File scripts\release-key.ps1 -Sign 2.5.0
#       Downloads that version's release (the draft is fine) from the public repository with gh, checks every file
#       against SHA256SUMS.txt, signs SHA256SUMS.txt with the main key, checks the signature the way Rakiza Core
#       does, and adds SHA256SUMS.txt.sig to the release. Publishing stays a separate step (on GitHub).
#       -Spare <the spare key file>: signs with the spare key instead (asks its password), when the main key is lost.
#
#   powershell -ExecutionPolicy Bypass -File scripts\release-key.ps1 -Public
#       Prints the public halves again.

param(
    [switch]$Make,
    [string]$Sign = "",
    [string]$Spare = "",
    [switch]$Public,
    [switch]$Library,  # (only defines the functions: the tests use them)
    [string]$Repo = "",
    [string]$KeyDir = ""
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Security

$Entropy = [Text.Encoding]::UTF8.GetBytes("Rakiza Labs release key")
$SpareHeader = "Rakiza Labs spare release key 1"
$SigHeader = "Rakiza Core signature 1"  # (the same as in installer\silent-update.ps1)
$Iterations = 600000
if (-not $KeyDir) { $KeyDir = [IO.Path]::Combine($env:LOCALAPPDATA, "Rakiza Labs", "release-key") }
$MainKey = [IO.Path]::Combine($KeyDir, "main.key")
$MainPub = [IO.Path]::Combine($KeyDir, "main.pub")
$SparePub = [IO.Path]::Combine($KeyDir, "spare.pub")
$Root = [IO.Path]::GetDirectoryName($PSScriptRoot)

function NewRsa {
    try { New-Object Security.Cryptography.RSACng } catch { [Security.Cryptography.RSA]::Create() }
}

# A new RSA 3072 key, as .NET's XML (with the private half)
function NewKeyXml {
    $rsa = $null
    try { $rsa = New-Object Security.Cryptography.RSACng 3072 } catch { $rsa = [Security.Cryptography.RSA]::Create(3072) }
    try {
        $p = $rsa.ExportParameters($false)
        if ([Convert]::ToBase64String($p.Exponent) -ne "AQAB" -or $p.Modulus.Length -ne 384) { throw "unexpected key" }
        $rsa.ToXmlString($true)
    } finally { $rsa.Dispose() }
}

# The public half, as the app keeps it: the modulus in base64 (the exponent is always 65537)
function ModulusOf([string]$xml) {
    $rsa = NewRsa
    try { $rsa.FromXmlString($xml); [Convert]::ToBase64String($rsa.ExportParameters($false).Modulus) }
    finally { $rsa.Dispose() }
}

function SignBytes([string]$xml, [byte[]]$data) {
    $rsa = NewRsa
    try {
        $rsa.FromXmlString($xml)
        [Convert]::ToBase64String($rsa.SignData($data, [Security.Cryptography.HashAlgorithmName]::SHA256,
                                                [Security.Cryptography.RSASignaturePadding]::Pkcs1))
    } finally { $rsa.Dispose() }
}

# Locked so only this Windows account on this PC can open it (Windows' DPAPI)
function LockForMe([string]$text) {
    $b = [Security.Cryptography.ProtectedData]::Protect([Text.Encoding]::UTF8.GetBytes($text), $Entropy, "CurrentUser")
    [Convert]::ToBase64String($b)
}

function UnlockForMe([string]$b64) {
    $b = [Security.Cryptography.ProtectedData]::Unprotect([Convert]::FromBase64String($b64.Trim()), $Entropy, "CurrentUser")
    [Text.Encoding]::UTF8.GetString($b)
}

function DeriveKeys([string]$password, [byte[]]$salt, [int]$iterations) {
    $kdf = New-Object Security.Cryptography.Rfc2898DeriveBytes($password, $salt, $iterations,
                                                                [Security.Cryptography.HashAlgorithmName]::SHA256)
    try { , $kdf.GetBytes(64) } finally { $kdf.Dispose() }
}

function Hmac([byte[]]$key, [byte[]]$data) {
    $h = New-Object Security.Cryptography.HMACSHA256 (, $key)
    try { , $h.ComputeHash($data) } finally { $h.Dispose() }
}

# The spare key's file: locked with a password (PBKDF2-SHA256, AES-256-CBC, then HMAC-SHA256 over all of it)
function LockWithPassword([string]$xml, [string]$password, [string]$modulus) {
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $salt = New-Object byte[] 16; $rng.GetBytes($salt)
    $iv = New-Object byte[] 16; $rng.GetBytes($iv)
    $keys = DeriveKeys $password $salt $Iterations
    $aes = [Security.Cryptography.Aes]::Create()
    try {
        $aes.Key = $keys[0..31]; $aes.IV = $iv
        $plain = [Text.Encoding]::UTF8.GetBytes($xml)
        $enc = $aes.CreateEncryptor().TransformFinalBlock($plain, 0, $plain.Length)
    } finally { $aes.Dispose() }
    $mac = Hmac ([byte[]]$keys[32..63]) ([byte[]]($iv + $enc))
    @($SpareHeader, "public $modulus", "salt $([Convert]::ToBase64String($salt))", "iterations $Iterations",
      "iv $([Convert]::ToBase64String($iv))", "data $([Convert]::ToBase64String($enc))",
      "mac $([Convert]::ToBase64String($mac))") -join "`r`n"
}

function SpareFields([string]$text) {
    $f = @{}
    $lines = @($text -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($lines.Count -lt 1 -or $lines[0] -ne $SpareHeader) { throw "this isn't Rakiza Labs' spare key file" }
    foreach ($line in $lines[1..($lines.Count - 1)]) { $k, $v = $line -split " ", 2; $f[$k] = $v }
    $f
}

function UnlockWithPassword([string]$text, [string]$password) {
    $f = SpareFields $text
    $iv = [Convert]::FromBase64String($f["iv"]); $enc = [Convert]::FromBase64String($f["data"])
    $keys = DeriveKeys $password ([Convert]::FromBase64String($f["salt"])) ([int]$f["iterations"])
    $mac = Hmac ([byte[]]$keys[32..63]) ([byte[]]($iv + $enc))
    if ([Convert]::ToBase64String($mac) -ne $f["mac"]) { throw "wrong password (or the file was changed)" }
    $aes = [Security.Cryptography.Aes]::Create()
    try {
        $aes.Key = $keys[0..31]; $aes.IV = $iv
        [Text.Encoding]::UTF8.GetString($aes.CreateDecryptor().TransformFinalBlock($enc, 0, $enc.Length))
    } finally { $aes.Dispose() }
}

function SigText([string]$id, [string]$b64) { "$SigHeader`r`n$id $b64`r`n" }

# A password typed in a Windows window (nothing goes through the command line or its history)
function AskPassword([string]$why) {
    $c = Get-Credential -UserName "Rakiza Labs spare key" -Message $why
    if ($null -eq $c) { throw "no password given" }
    $c.GetNetworkCredential().Password
}

function Sha256([string]$path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLowerInvariant() }

function ShowPublic {
    foreach ($pair in @(@("main", $MainPub), @("spare", $SparePub))) {
        if (Test-Path -LiteralPath $pair[1]) { "{0} = {1}" -f $pair[0], (Get-Content -LiteralPath $pair[1] -Raw).Trim() }
        else { "{0}: not made yet" -f $pair[0] }
    }
}

function DoMake {
    [void][IO.Directory]::CreateDirectory($KeyDir)
    if (Test-Path -LiteralPath $MainKey) {
        "The main key is already there ($MainKey): it's kept as it is."
    } else {
        $xml = NewKeyXml
        $modulus = ModulusOf $xml
        $locked = LockForMe $xml
        if ((UnlockForMe $locked) -ne $xml) { throw "the main key couldn't be read back: nothing was made" }
        [IO.File]::WriteAllText($MainPub, $modulus)
        [IO.File]::WriteAllText($MainKey, $locked)
        "Made the main key: $MainKey (only this Windows account can use it)."
    }
    if (Test-Path -LiteralPath $SparePub) {
        "The spare key was made before: it's kept as it is."
    } else {
        $p1 = AskPassword "A password for Rakiza Labs' SPARE release key (at least 12 characters). Keep it in your password manager."
        if ($p1.Length -lt 12) { throw "the password is shorter than 12 characters: nothing was made" }
        $p2 = AskPassword "The same password again."
        if ($p1 -cne $p2) { throw "the two passwords differ: nothing was made" }
        $xml = NewKeyXml
        $modulus = ModulusOf $xml
        $file = LockWithPassword $xml $p1 $modulus
        if ((UnlockWithPassword $file $p1) -ne $xml) { throw "the spare key couldn't be read back: nothing was made" }
        $desk = [Environment]::GetFolderPath("Desktop")
        $out = [IO.Path]::Combine($desk, "Rakiza-Labs-spare-key.txt")
        if (Test-Path -LiteralPath $out) { throw "$out is already there: move it away first" }
        [IO.File]::WriteAllText($out, $file)
        [IO.File]::WriteAllText($SparePub, $modulus)
        "Made the spare key: $out"
        "  Copy it to a USB stick (or your password manager), keep the password in your password manager, then"
        "  delete it from the Desktop. Without it and its password, a lost main key means no more updates."
    }
    ""
    "The public halves (they go into installer\silent-update.ps1 and corefold\updater.py):"
    ShowPublic
}

function ReleaseRepo {
    if ($Repo) { return $Repo }
    $f = [IO.Path]::Combine($Root, "update-repo.txt")
    if (Test-Path -LiteralPath $f) { return (Get-Content -LiteralPath $f -Raw).Trim() }
    "SayedLabs/rakiza-core"
}

function DoSign([string]$version) {
    $version = $version.Trim().TrimStart("v", "V")
    if ($version -notmatch '^\d{1,4}(\.\d{1,6}){1,3}$') { throw "not a version: $version" }
    $repo = ReleaseRepo
    $tag = "v$version"
    # the key first: nothing is downloaded for nothing
    if ($Spare) {
        $f = SpareFields (Get-Content -LiteralPath $Spare -Raw)
        $id = "spare"
        $xml = UnlockWithPassword (Get-Content -LiteralPath $Spare -Raw) (AskPassword "The SPARE key's password, to sign Rakiza Core $version.")
        if ((ModulusOf $xml) -ne $f["public"]) { throw "the spare key file doesn't match itself" }
    } else {
        if (-not (Test-Path -LiteralPath $MainKey)) { throw "there's no main key on this PC ($MainKey): run -Make, or sign with -Spare" }
        $id = "main"
        $xml = UnlockForMe (Get-Content -LiteralPath $MainKey -Raw)
    }
    $work = [IO.Path]::Combine([IO.Path]::GetTempPath(), "rakiza-sign-$version")
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
    [void][IO.Directory]::CreateDirectory($work)
    try {
        $info = gh release view $tag -R $repo --json tagName,isDraft,assets | ConvertFrom-Json
        if ($LASTEXITCODE -or -not $info) { throw "there's no release $tag in $repo (yet)" }
        "Release $tag in $repo ($(if ($info.isDraft) { 'draft' } else { 'published' })): downloading its files to check them..."
        gh release download $tag -R $repo -D $work --clobber
        if ($LASTEXITCODE) { throw "couldn't download the release's files" }
        $sumsFile = [IO.Path]::Combine($work, "SHA256SUMS.txt")
        if (-not (Test-Path -LiteralPath $sumsFile)) { throw "the release has no SHA256SUMS.txt" }
        $listed = @{}
        foreach ($line in Get-Content -LiteralPath $sumsFile) {
            $parts = $line.Trim() -split "\s+"
            if ($parts.Count -lt 2) { continue }
            $name = $parts[-1].TrimStart("*")
            $listed[$name] = $true
            $file = [IO.Path]::Combine($work, $name)
            if (-not (Test-Path -LiteralPath $file)) { throw "$name is in SHA256SUMS.txt but not in the release" }
            if ((Sha256 $file) -ne $parts[0].ToLowerInvariant()) { throw "$name isn't the file SHA256SUMS.txt names: not signed" }
            "  ok  $name"
        }
        if (-not $listed.ContainsKey("RakizaCore-Setup-$version.exe")) { throw "RakizaCore-Setup-$version.exe isn't in SHA256SUMS.txt" }
        foreach ($f in Get-ChildItem -LiteralPath $work -File) {
            if ($f.Name -in @("SHA256SUMS.txt", "SHA256SUMS.txt.sig") -or $listed.ContainsKey($f.Name)) { continue }
            "  note: $($f.Name) isn't in SHA256SUMS.txt (it isn't covered by the signature)"
        }
        $data = [IO.File]::ReadAllBytes($sumsFile)
        $sig = SigText $id (SignBytes $xml $data)
        # checked the way Rakiza Core checks it, with the keys it carries (installer\silent-update.ps1)
        $check = [IO.Path]::Combine($Root, "installer", "silent-update.ps1")
        $ok = & { . $check -Mode Library; SignedByUs $data $sig }
        if (-not $ok) { throw "Rakiza Core wouldn't accept this signature (is the $id key in installer\silent-update.ps1?): nothing was added" }
        $sigFile = [IO.Path]::Combine($work, "SHA256SUMS.txt.sig")
        [IO.File]::WriteAllText($sigFile, $sig, (New-Object Text.ASCIIEncoding))
        gh release upload $tag $sigFile -R $repo --clobber
        if ($LASTEXITCODE) { throw "couldn't add SHA256SUMS.txt.sig to the release" }
        ""
        "Signed with the $id key: SHA256SUMS.txt.sig is in $tag. Copies of Rakiza Core will install it once it's published."
    } finally {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
}

if ($Library) { return }
if ($Make) { DoMake }
elseif ($Sign) { DoSign $Sign }
elseif ($Public) { ShowPublic }
else { "Use -Make, -Sign <version> or -Public (see the top of this file)." }
