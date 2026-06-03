"""
Perfis de conexão de banco.

Dados não-sensíveis: config_dir / profiles.json  (criptografado com PBKDF2-Fernet)
Senhas: credentials.py (keyring ou fallback criptografado)

Criptografia:
  A chave é derivada de hostname + username via PBKDF2-SHA256 — sem arquivo de chave
  em disco. Copiar o arquivo para outra máquina ou outro usuário torna-o ilegível.

  Formato do arquivo:
    pbkdf2:<base64(iv+ciphertext)>   ← versão nova (criptografada)
    {                                ← versão legada (JSON puro — migrada na leitura)

Migração automática:
  Arquivo legado (~/.execon/profiles.json) é importado e re-salvo criptografado.
  Arquivo em texto puro na localização atual é re-salvo criptografado.
"""

import base64
import getpass
import json
import socket
from pathlib import Path

import credentials
import settings as _settings

_ARQUIVO = _settings.config_dir() / 'profiles.json'
_LEGADO  = Path.home() / '.execon' / 'profiles.json'
_PREFIX  = 'pbkdf2:'


# ── Criptografia PBKDF2-Fernet ────────────────────────────────────────────────

def _fernet_key() -> bytes:
    try:
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
        from cryptography.hazmat.primitives import hashes
    except ImportError:
        return None
    salt = (socket.gethostname() + getpass.getuser() + 'execon-profiles-v1').encode()
    kdf  = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=100_000)
    return base64.urlsafe_b64encode(kdf.derive(b'execon-static-v1'))


def _encrypt(texto: str) -> str:
    key = _fernet_key()
    if key is None:
        return texto  # cryptography não disponível: salva sem criptografia
    from cryptography.fernet import Fernet
    return _PREFIX + Fernet(key).encrypt(texto.encode('utf-8')).decode('ascii')


def _decrypt(conteudo: str) -> str:
    if not conteudo.startswith(_PREFIX):
        return conteudo  # texto puro (legado) — retorna direto para migração
    key = _fernet_key()
    if key is None:
        raise ValueError('cryptography não disponível para descriptografar profiles.json')
    from cryptography.fernet import Fernet
    return Fernet(key).decrypt(conteudo[len(_PREFIX):].encode('ascii')).decode('utf-8')


# ── Migração do local legado ──────────────────────────────────────────────────

def _migrar_se_necessario():
    if _ARQUIVO.exists() or not _LEGADO.exists():
        return
    try:
        _ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
        dados = json.loads(_LEGADO.read_text(encoding='utf-8'))
        for chave in ('origens', 'destinos'):
            for p in dados.get(chave, []):
                senha = p.pop('senha', '') or ''
                if senha:
                    credentials.salvar_senha(p['nome'], senha)
        _gravar(dados)
    except Exception:
        pass


# ── I/O ───────────────────────────────────────────────────────────────────────

def _ler() -> dict:
    _migrar_se_necessario()
    if not _ARQUIVO.exists():
        return {}
    try:
        conteudo = _ARQUIVO.read_text(encoding='utf-8')
        texto = _decrypt(conteudo)
        dados = json.loads(texto)
        # Migração: se estava em texto puro, re-salva criptografado
        if not conteudo.startswith(_PREFIX):
            _gravar(dados)
        return dados
    except Exception:
        return {}


def _gravar(data: dict):
    _ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(data, indent=2, ensure_ascii=False)
    conteudo = _encrypt(texto)
    tmp = str(_ARQUIVO) + '.tmp'
    Path(tmp).write_text(conteudo, encoding='utf-8')
    Path(tmp).replace(_ARQUIVO)


def _sem_senha(perfil: dict) -> dict:
    return {k: v for k, v in perfil.items() if k != 'senha'}


def _com_senha(perfil: dict) -> dict:
    return {**perfil, 'senha': credentials.carregar_senha(perfil.get('nome', ''))}


# ── API pública ───────────────────────────────────────────────────────────────

def carregar_origens() -> list:
    return [_com_senha(p) for p in _ler().get('origens', [])]


def carregar_destinos() -> list:
    return [_com_senha(p) for p in _ler().get('destinos', [])]


def salvar_origens(origens: list):
    data = _ler()
    nomes_antigos = {p.get('nome') for p in data.get('origens', [])}
    nomes_novos   = {p.get('nome') for p in origens}
    for nome in nomes_antigos - nomes_novos:
        credentials.excluir_senha(nome)
    for p in origens:
        credentials.salvar_senha(p['nome'], p.get('senha', ''))
    data['origens'] = [_sem_senha(p) for p in origens]
    _gravar(data)


def salvar_destinos(destinos: list):
    data = _ler()
    nomes_antigos = {p.get('nome') for p in data.get('destinos', [])}
    nomes_novos   = {p.get('nome') for p in destinos}
    for nome in nomes_antigos - nomes_novos:
        credentials.excluir_senha(nome)
    for p in destinos:
        credentials.salvar_senha(p['nome'], p.get('senha', ''))
    data['destinos'] = [_sem_senha(p) for p in destinos]
    _gravar(data)


# Compatibilidade com testes legados
def carregar():
    return carregar_destinos()


def salvar(perfis):
    salvar_destinos(perfis)
