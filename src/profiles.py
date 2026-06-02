import json
from pathlib import Path

_ARQUIVO = Path.home() / '.execon' / 'profiles.json'


def _ler():
    if not _ARQUIVO.exists():
        return {}
    try:
        with open(_ARQUIVO, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _gravar(data):
    _ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    with open(_ARQUIVO, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def carregar_origens():
    return _ler().get('origens', [])


def carregar_destinos():
    return _ler().get('destinos', [])


def salvar_origens(origens):
    data = _ler()
    data['origens'] = origens
    _gravar(data)


def salvar_destinos(destinos):
    data = _ler()
    data['destinos'] = destinos
    _gravar(data)


# Mantido para compatibilidade com os testes unitários
def carregar():
    return carregar_destinos()


def salvar(perfis):
    salvar_destinos(perfis)
