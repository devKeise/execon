"""
Perfis de conexão de banco.

Dados não-sensíveis: config_dir / profiles.json
Senhas: credentials.py (keyring ou fallback criptografado)

Migração automática: se profiles.json legado existir em ~/.execon/,
os dados são copiados para o novo local na primeira execução.
"""

import json
from pathlib import Path

import credentials
import settings as _settings

_ARQUIVO = _settings.config_dir() / 'profiles.json'
_LEGADO  = Path.home() / '.execon' / 'profiles.json'


# ── Migração do local legado ──────────────────────────────────────────────────

def _migrar_se_necessario():
    if _ARQUIVO.exists() or not _LEGADO.exists():
        return
    try:
        _ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
        dados = json.loads(_LEGADO.read_text(encoding='utf-8'))
        # Extrai senhas e salva no credentials manager
        for chave in ('origens', 'destinos'):
            for p in dados.get(chave, []):
                senha = p.pop('senha', '') or ''
                if senha:
                    credentials.salvar_senha(p['nome'], senha)
        _ARQUIVO.write_text(
            json.dumps(dados, indent=2, ensure_ascii=False), encoding='utf-8'
        )
    except Exception:
        pass  # Migração falha silenciosamente — não bloqueia o app


# ── I/O ───────────────────────────────────────────────────────────────────────

def _ler() -> dict:
    _migrar_se_necessario()
    if not _ARQUIVO.exists():
        return {}
    try:
        with open(_ARQUIVO, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _gravar(data: dict):
    _ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    with open(_ARQUIVO, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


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
