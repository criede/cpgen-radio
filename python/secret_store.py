"""AES-256-GCM at-rest obfuscation for the handful of API tokens/keys config_gui.py saves
into cpgen-config.yaml (repeaterbook.com/repeatermap.de/radioid.net app tokens, geoapi.world
API key - see config.SECRET_FIELD_PATHS), and for cache files holding RepeaterBook data
(encrypt_bytes()/decrypt_bytes()).

This is explicitly NOT real secrecy: _KEY below is a fixed constant shipped in this same
open-source file, identical in every checkout and every build (source or packaged), so
anyone with a copy of cpgen itself can trivially decrypt any blob it ever produced - there
is no user secret, passphrase, or per-machine key involved. What this actually buys is
keeping a token out of *plain sight*: a stray `cat`/`grep`/screen-share of cpgen-config.yaml,
an unencrypted backup or cloud-sync snapshot, a support screenshot. It is not protection
against a targeted attacker who has (or can get) cpgen itself - do not rely on it for that.

Every value stays plaintext everywhere else in the app (CpgenConfig fields, GUI widgets,
in-memory YAML dicts) - only config.py's _read_yaml()/save_raw_config() and config_gui.py's
load_yaml()/save_yaml(), the four disk read/write choke points for cpgen-config.yaml, ever
see the encrypted form (via config.encrypt_secret_fields()/decrypt_secret_fields()).
"""

from __future__ import annotations

import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# Fixed, hardcoded AES-256 key - see module docstring for exactly what this does and
# doesn't protect against. Never rotate this without a migration path (e.g. try the new
# key, fall back to an old one on failure) - any config file encrypted under a retired key
# would otherwise become silently unreadable (see decrypt()'s own fail-quiet behavior).
_KEY = bytes.fromhex(
    "3f1c9a2e7b4d8f0163a5e9c2d7b1f4a8e6c39d0b5f2a7e4c1d8b6f39a0e5c2d7"
)

# Distinguishes an encrypted blob from legacy plaintext (a config saved before this existed)
# so decrypt() can pass the latter through unchanged rather than mangling it - the same
# one-time, read-side migration pattern used elsewhere in config.py for a moved/renamed
# field. "v1" leaves room for a future format change without breaking old files.
_PREFIX = "enc:v1:"


# Marks a binary blob of encrypt_bytes() (cache files holding RepeaterBook data); legacy
# plaintext files start with "[" / "{" (JSON) or 0x80 (pickle), never with this.
_BYTES_MAGIC = b"CPGENC1\n"


def encrypt_bytes(data: bytes) -> bytes:
    """Same obfuscation for whole cache files (RepeaterBook country lists and the caches
    derived from them, DECISIONS #517): keeps the data out of plain sight on disk, nothing
    more - see the module docstring."""
    nonce = os.urandom(12)
    return _BYTES_MAGIC + nonce + AESGCM(_KEY).encrypt(nonce, data, None)


def is_encrypted(blob: bytes) -> bool:
    return blob.startswith(_BYTES_MAGIC)


def decrypt_bytes(blob: bytes) -> bytes:
    """Reverses encrypt_bytes(); a blob without its marker is returned unchanged (a cache
    file written before encryption). Raises ValueError for a damaged blob - callers treat
    that as a cache miss."""
    if not is_encrypted(blob):
        return blob
    raw = blob[len(_BYTES_MAGIC):]
    try:
        return AESGCM(_KEY).decrypt(raw[:12], raw[12:], None)
    except Exception as exc:  # noqa: BLE001 - InvalidTag and friends: a damaged file
        raise ValueError("encrypted cache file cannot be decrypted") from exc


# Marks a blob of encrypt_local(): authenticated with this installation's own random key.
_LOCAL_MAGIC = b"CPGENL1\n"


def _local_key(key_path: Path) -> bytes:
    """This installation's random key, created on first use. It lives in the user's own
    settings folder, never in cache_dir: cache_dir comes from a config file that may be
    shared, so a file planted there must not pass as cpgen's own (DECISIONS #518)."""
    try:
        key = key_path.read_bytes()
        if len(key) == 32:
            return key
    except OSError:
        pass
    key = os.urandom(32)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_bytes(key)
    try:
        os.chmod(key_path, 0o600)
    except OSError:
        pass
    return key


def encrypt_local(data: bytes, key_path: Path) -> bytes:
    """For data cpgen itself reads back as code-bearing objects (the channel-preview pickle):
    only a blob this installation wrote decrypts, so a foreign file is rejected unread."""
    nonce = os.urandom(12)
    return _LOCAL_MAGIC + nonce + AESGCM(_local_key(key_path)).encrypt(nonce, data, None)


def decrypt_local(blob: bytes, key_path: Path) -> bytes:
    """Reverses encrypt_local(); ValueError for anything else - legacy, foreign or damaged."""
    if not blob.startswith(_LOCAL_MAGIC):
        raise ValueError("not written by this installation")
    raw = blob[len(_LOCAL_MAGIC):]
    try:
        return AESGCM(_local_key(key_path)).decrypt(raw[:12], raw[12:], None)
    except Exception as exc:  # noqa: BLE001 - InvalidTag: foreign key or tampered file
        raise ValueError("not written by this installation") from exc


def encrypt(plaintext: str) -> str:
    """Encrypts `plaintext` (one API token/key) for storage on disk. Passes the empty
    string through unchanged - nothing to protect, and encrypting it anyway would just
    make a freshly created config file's "not configured" fields noisy AES blobs instead
    of empty strings for no benefit. A fresh random nonce every call (AES-GCM requires a
    unique nonce per encryption under the same key - reusing one leaks the plaintext) means
    encrypting the same token twice produces two different blobs; both decrypt correctly."""
    if not plaintext:
        return ""
    nonce = os.urandom(12)
    ciphertext = AESGCM(_KEY).encrypt(nonce, plaintext.encode("utf-8"), None)
    return _PREFIX + base64.b64encode(nonce + ciphertext).decode("ascii")


def decrypt(value: str) -> str:
    """Reverses encrypt(). A value with no _PREFIX is passed through unchanged - either
    already empty, or plaintext from a config file saved before this existed (migrated to
    encrypted form the next time it's saved, not rewritten here). A blob that fails to
    decrypt (hand-edited, truncated, or corrupted, or encrypted under a since-retired key)
    is treated as empty rather than raising past this point - losing one token just means
    that field looks blank and needs re-entering, which is far less disruptive than the
    whole config file failing to load."""
    if not value or not value.startswith(_PREFIX):
        return value
    try:
        raw = base64.b64decode(value[len(_PREFIX):])
        nonce, ciphertext = raw[:12], raw[12:]
        return AESGCM(_KEY).decrypt(nonce, ciphertext, None).decode("utf-8")
    except Exception:
        return ""
