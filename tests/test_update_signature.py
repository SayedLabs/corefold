"""Updates are installed only when they're signed with Rakiza Labs' own key (kept on the owner's PC, never on
GitHub): SHA256SUMS.txt.sig, checked by the app (corefold/updater.py) and by the update task
(installer/silent-update.ps1), and made by scripts/release-key.ps1."""
import base64
import io
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from corefold import updater

ROOT = Path(__file__).resolve().parent.parent
PS1 = ROOT / "installer" / "silent-update.ps1"
SIGNER = ROOT / "scripts" / "release-key.ps1"
SUMS = b"0" * 64 + b"  RakizaCore-Setup-9.0.0.exe\n" + b"1" * 64 + b"  RakizaCore-Portable-9.0.0.zip\n"


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=3072)


def _modulus(key) -> str:
    return base64.b64encode(key.public_key().public_numbers().n.to_bytes(384, "big")).decode()


def _sig(key, data: bytes, kid="main") -> str:
    s = key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    return f"{updater.SIG_HEADER}\r\n{kid} {base64.b64encode(s).decode()}\r\n"


@pytest.fixture(scope="module")
def key():
    return _key()


def _ps_keys() -> dict:
    text = PS1.read_text("utf-8")
    block = re.search(r"\$UpdateKeys = @\{(.*?)\n\}", text, re.S).group(1)
    return dict(re.findall(r'"(\w+)" = "([^"]*)"', block))


def test_the_app_and_the_update_task_carry_the_same_keys():
    assert _ps_keys() == updater.UPDATE_KEYS
    assert set(updater.UPDATE_KEYS) == {"main", "spare"}


def test_the_keys_are_real_rsa_3072_keys():
    mods = list(updater.UPDATE_KEYS.values())
    for m in mods:
        raw = base64.b64decode(m, validate=True)
        assert len(raw) == 384 and raw[0] & 0x80, "an RSA 3072 modulus"
        assert int.from_bytes(raw, "big") % 2 == 1
    assert len(set(mods)) == 2, "the spare key is another key"


def test_a_good_signature_is_accepted(key):
    keys = {"main": _modulus(key)}
    assert updater.signed_by_us(SUMS, _sig(key, SUMS), keys)


def test_anything_else_is_refused(key):
    keys = {"main": _modulus(key)}
    other = _key()
    good = _sig(key, SUMS)
    assert not updater.signed_by_us(SUMS.replace(b"0", b"2", 1), good, keys), "a changed list"
    assert not updater.signed_by_us(SUMS, _sig(other, SUMS), keys), "another key"
    assert not updater.signed_by_us(SUMS, good.replace("main ", "spare "), keys), "a key the app doesn't have"
    assert not updater.signed_by_us(SUMS, good.split("\r\n", 1)[1], keys), "no header"
    assert not updater.signed_by_us(SUMS, "", keys)
    assert not updater.signed_by_us(SUMS, good[:-20], keys), "cut short"
    assert not updater.signed_by_us(SUMS, good, {"main": "@MAIN@"}), "a key that isn't set"
    assert not updater.signed_by_us(SUMS, good), "the real keys aren't a test key"


def test_either_key_may_sign(key):
    spare = _key()
    keys = {"main": _modulus(key), "spare": _modulus(spare)}
    assert updater.signed_by_us(SUMS, _sig(spare, SUMS, "spare"), keys)
    both = _sig(key, SUMS) + _sig(spare, SUMS, "spare").split("\r\n", 1)[1]
    assert updater.signed_by_us(SUMS, both, keys)


REPO = "SayedLabs/rakiza-core"
DL = f"https://github.com/{REPO}/releases/download/v9.0.0/"


def _release(sig=True) -> dict:
    assets = [{"name": "RakizaCore-Setup-9.0.0.exe", "browser_download_url": DL + "RakizaCore-Setup-9.0.0.exe",
               "size": 5},
              {"name": "SHA256SUMS.txt", "browser_download_url": DL + "SHA256SUMS.txt", "size": 1}]
    if sig:
        assets.append({"name": "SHA256SUMS.txt.sig", "browser_download_url": DL + "SHA256SUMS.txt.sig", "size": 1})
    return {"tag_name": "v9.0.0", "html_url": f"https://github.com/{REPO}/releases/tag/v9.0.0", "assets": assets}


def test_a_release_without_its_signature_isnt_offered(monkeypatch):
    import json

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    for sig, offered in ((False, False), (True, True)):
        monkeypatch.setattr(updater, "_request", lambda *a, sig=sig, **k: Resp(json.dumps(_release(sig)).encode()))
        info = updater.check(REPO, "2.4.0")
        assert (info is not None) == offered
    assert info.sig_url == DL + "SHA256SUMS.txt.sig"
    # (a signature somewhere else than this repository's own release downloads doesn't count)
    rel = _release()
    rel["assets"][2]["browser_download_url"] = "https://example.com/SHA256SUMS.txt.sig"
    assert updater.parse_release(rel, REPO).sig_url is None


def _serve(monkeypatch, files: dict):
    class Resp(io.BytesIO):
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(updater, "_request", lambda url, *a, **k: Resp(files[url]))


def test_the_installer_is_only_downloaded_when_the_list_is_signed(monkeypatch, tmp_path, key):
    import hashlib
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(tmp_path))
    setup = b"MZ fake"
    sums = f"{hashlib.sha256(setup).hexdigest()}  RakizaCore-Setup-9.0.0.exe\n".encode()
    info = updater.parse_release(_release(), REPO)
    monkeypatch.setitem(updater.UPDATE_KEYS, "main", _modulus(key))

    _serve(monkeypatch, {DL + "SHA256SUMS.txt": sums, DL + "SHA256SUMS.txt.sig": _sig(key, sums).encode(),
                         DL + "RakizaCore-Setup-9.0.0.exe": setup})
    got = updater.download(info, "2.4.0")
    assert got.read_bytes() == setup

    got.unlink()
    _serve(monkeypatch, {DL + "SHA256SUMS.txt": sums, DL + "SHA256SUMS.txt.sig": _sig(_key(), sums).encode(),
                         DL + "RakizaCore-Setup-9.0.0.exe": setup})
    with pytest.raises(updater.UpdateError, match="signed"):
        updater.download(info, "2.4.0")
    assert not any(tmp_path.rglob("*.exe")), "nothing downloaded"

    info.sig_url = None
    with pytest.raises(updater.UpdateError, match="signed"):
        updater.download(info, "2.4.0")


# ---- the same checks in PowerShell: Windows PowerShell 5.1 (what the update task runs) on Windows

def _powershell():
    if os.name == "nt":
        return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0"
                   / "powershell.exe")
    return shutil.which("pwsh")


def _ps(script: str, **env) -> str:
    exe = _powershell()
    if not exe:
        pytest.skip("no PowerShell here")
    clean = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                       capture_output=True, text=True, timeout=180, env={**clean, **env})
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.strip()


def test_the_update_task_checks_signatures_the_same_way(tmp_path, key):
    data = tmp_path / "sums"
    data.write_bytes(SUMS)
    cases = {"good": _sig(key, SUMS), "other": _sig(_key(), SUMS), "spare": _sig(key, SUMS, "spare"),
             "bare": _sig(key, SUMS).split("\r\n", 1)[1]}
    for name, text in cases.items():
        (tmp_path / name).write_text(text, "ascii")
    out = _ps(rf"""
. '{PS1}' -Mode Library
"real keys: " + (SignedByUs ([IO.File]::ReadAllBytes('{data}')) ([IO.File]::ReadAllText('{tmp_path / "good"}')))
$UpdateKeys = @{{ main = $env:TEST_MOD; spare = $env:TEST_MOD2 }}
foreach ($n in 'good', 'other', 'spare', 'bare') {{
    "${{n}}: " + (SignedByUs ([IO.File]::ReadAllBytes('{data}')) ([IO.File]::ReadAllText((Join-Path '{tmp_path}' $n))))
}}
"changed: " + (SignedByUs ([byte[]](@([byte]50) + [IO.File]::ReadAllBytes('{data}'))) ([IO.File]::ReadAllText('{tmp_path / "good"}')))
""", TEST_MOD=_modulus(key), TEST_MOD2=_modulus(_key()))
    assert out.splitlines() == ["real keys: False", "good: True", "other: False", "spare: False", "bare: False",
                                "changed: False"], out


def test_what_the_owners_pc_signs_is_what_rakiza_core_accepts(tmp_path):
    data = tmp_path / "sums"
    data.write_bytes(SUMS)
    out = _ps(rf"""
. '{SIGNER}' -Library
$xml = NewKeyXml
$mod = ModulusOf $xml
[IO.File]::WriteAllText('{tmp_path / "sig"}', (SigText "main" (SignBytes $xml ([IO.File]::ReadAllBytes('{data}')))))
"mod $mod"
$locked = LockWithPassword $xml "a long test password" $mod
"password: " + ((UnlockWithPassword $locked "a long test password") -eq $xml)
try {{ UnlockWithPassword $locked "another password" | Out-Null; "wrong: opened" }} catch {{ "wrong: refused" }}
"spare public: " + ((SpareFields $locked)["public"] -eq $mod)
if ($IsLinux -or $IsMacOS) {{ "dpapi: True" }} else {{ "dpapi: " + ((UnlockForMe (LockForMe $xml)) -eq $xml) }}
""")
    lines = out.splitlines()
    mod = lines[0].split(" ", 1)[1]
    assert lines[1:] == ["password: True", "wrong: refused", "spare public: True", "dpapi: True"], out
    assert len(base64.b64decode(mod)) == 384
    sig = (tmp_path / "sig").read_text("ascii")
    assert updater.signed_by_us(SUMS, sig, {"main": mod})
    assert not updater.signed_by_us(SUMS + b"x", sig, {"main": mod})
