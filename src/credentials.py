"""
Gerenciamento seguro de senhas.

Prioridade:
  1. keyring  — Windows Credential Manager / libsecret / macOS Keychain
  2. cryptography (Fernet) — fallback local criptografado
  3. plaintext  — último recurso, apenas se cryptography não estiver disponível
"""

import json
import os
from pathlib import Path

import settings as _settings

_SERVICE = "ExeCon"

# ── Detecta keyring ───────────────────────────────────────────────────────────
try:
    import keyring as _keyring
    _backend = _keyring.get_keyring()
    _KEYRING_OK = _backend.__class__.__name__ not in (
        'NullKeyring', 'Keyring', 'FailKeyring', 'PlaintextKeyring'
    )
except Exception:
    _KEYRING_OK = False

# ── Detecta cryptography ──────────────────────────────────────────────────────
try:
    from cryptography.fernet import Fernet as _Fernet
    _CRYPTO_OK = True
except ImportError:
    _CRYPTO_OK = False

_CRED_FILE = _settings.config_dir() / "credentials.enc"
_KEY_FILE  = _settings.config_dir() / ".ckey"


# ── Fernet (fallback criptografado) ──────────────────────────────────────────

def _fernet():
    _settings.config_dir().mkdir(parents=True, exist_ok=True)
    if _KEY_FILE.exists():
        key = _KEY_FILE.read_bytes()
    else:
        key = _Fernet.generate_key()
        _KEY_FILE.write_bytes(key)
    return _Fernet(key)


def _fallback_load() -> dict:
    if not _CRYPTO_OK or not _CRED_FILE.exists():
        # último recurso: plaintext (sem criptografia)
        plain = _settings.config_dir() / "credentials.json"
        if plain.exists():
            try:
                return json.loads(plain.read_text(encoding='utf-8'))
            except Exception:
                pass
        return {}
    try:
        return json.loads(_fernet().decrypt(_CRED_FILE.read_bytes()))
    except Exception:
        return {}


def _fallback_save(data: dict):
    _settings.config_dir().mkdir(parents=True, exist_ok=True)
    if _CRYPTO_OK:
        _CRED_FILE.write_bytes(_fernet().encrypt(json.dumps(data).encode()))
    else:
        plain = _settings.config_dir() / "credentials.json"
        plain.write_text(json.dumps(data, indent=2), encoding='utf-8')


# ── API pública ───────────────────────────────────────────────────────────────

def salvar_senha(nome_perfil: str, senha: str):
    if _KEYRING_OK:
        try:
            _keyring.set_password(_SERVICE, nome_perfil, senha)
            return
        except Exception:
            pass
    data = _fallback_load()
    data[nome_perfil] = senha
    _fallback_save(data)


def carregar_senha(nome_perfil: str) -> str:
    if _KEYRING_OK:
        try:
            pwd = _keyring.get_password(_SERVICE, nome_perfil)
            if pwd is not None:
                return pwd
        except Exception:
            pass
    return _fallback_load().get(nome_perfil, '')


def excluir_senha(nome_perfil: str):
    if _KEYRING_OK:
        try:
            _keyring.delete_password(_SERVICE, nome_perfil)
        except Exception:
            pass
    data = _fallback_load()
    if nome_perfil in data:
        del data[nome_perfil]
        _fallback_save(data)


def backend_ativo() -> str:
    """Retorna descrição do backend em uso — exibida na aba Configurações."""
    if _KEYRING_OK:
        return f"Windows Credential Manager ({_backend.__class__.__name__})"
    if _CRYPTO_OK:
        return "Arquivo local criptografado (Fernet)"
    return "Arquivo local (sem criptografia)"
