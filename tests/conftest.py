"""
conftest.py — Configuração central do pytest para o ExeCon.

Marcadores disponíveis (pytest.ini):
    unit         — Sem DB, sem display, < 1s cada
    integracao   — Requer banco de dados real (--run-integration)
    gui          — Requer display (--run-gui ou Windows/macOS)
    smoke        — Testes de fumaça via subprocess
    threading    — Testes de concorrência / filas
    slow         — > 5s; execute com -m "not slow" para CI rápido
"""

import os
import sys
import tempfile
import pytest
from pathlib import Path

# ──────────────────────────────────────────────────────────────────────────────
# Opções de linha de comando
# ──────────────────────────────────────────────────────────────────────────────

def pytest_addoption(parser):
    parser.addoption(
        '--run-integration',
        action='store_true',
        default=False,
        help='Executa testes de integração (requer banco de dados real ou Docker)',
    )
    parser.addoption(
        '--run-gui',
        action='store_true',
        default=False,
        help='Executa testes de GUI (requer display; automático no Windows/macOS)',
    )


# ──────────────────────────────────────────────────────────────────────────────
# Auto-skip para marcadores especiais
# ──────────────────────────────────────────────────────────────────────────────

def _tem_display():
    """True se houver display gráfico disponível."""
    if os.name == 'nt':
        return True
    return (
        os.environ.get('DISPLAY') is not None
        or os.environ.get('WAYLAND_DISPLAY') is not None
    )


def pytest_collection_modifyitems(config, items):
    skip_integracao = pytest.mark.skip(
        reason='Requer banco de dados. Execute com --run-integration para habilitar.'
    )
    skip_gui = pytest.mark.skip(
        reason='Sem display disponível. Execute com --run-gui para forçar, '
               'ou use Windows/macOS.'
    )

    run_integration = config.getoption('--run-integration')
    run_gui = config.getoption('--run-gui') or _tem_display()

    for item in items:
        if 'integracao' in item.keywords and not run_integration:
            item.add_marker(skip_integracao)
        if 'gui' in item.keywords and not run_gui:
            item.add_marker(skip_gui)


# ──────────────────────────────────────────────────────────────────────────────
# Fixtures compartilhadas
# ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def tmp_config_dir(tmp_path, monkeypatch):
    """
    Redireciona settings e profiles para tmp_path.
    Use em qualquer teste que precise de configurações isoladas.
    """
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
    import settings
    import profiles

    monkeypatch.setattr(settings, '_CONFIG_DIR',  tmp_path)
    monkeypatch.setattr(settings, '_CONFIG_FILE', tmp_path / 'config.json')
    monkeypatch.setattr(profiles, '_ARQUIVO', tmp_path / 'profiles.json')
    return tmp_path


@pytest.fixture
def tmp_estado_extrator(tmp_path, monkeypatch):
    """Redireciona o arquivo de estado do extrator para tmp_path."""
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
    import extrator
    estado_path = tmp_path / 'estado_extracao.json'
    monkeypatch.setattr(extrator, '_ESTADO_ARQUIVO', estado_path)
    return estado_path


@pytest.fixture
def tmp_estado_scripts(tmp_path, monkeypatch):
    """Redireciona o arquivo de estado do script_runner para tmp_path."""
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
    import script_runner
    estado_path = tmp_path / 'estado_scripts.json'
    monkeypatch.setattr(script_runner, '_ESTADO_ARQUIVO', estado_path)
    return estado_path


@pytest.fixture
def pasta_csvs(tmp_path):
    """Cria pasta de CSVs temporária com alguns arquivos de exemplo."""
    csv_dir = tmp_path / 'csvs'
    csv_dir.mkdir()

    # CSV normal
    (csv_dir / 'tab_01_cargo_202506011200.csv').write_text(
        '"id","descricao"\n"1","Analista"\n"2","Técnico"\n',
        encoding='utf-8',
    )
    # CSV com lote
    (csv_dir / 'tab_02_lotacao_lote001_202506011200.csv').write_text(
        '"id","nome"\n"1","Secretaria A"\n',
        encoding='utf-8',
    )
    (csv_dir / 'tab_02_lotacao_lote002_202506011200.csv').write_text(
        '"id","nome"\n"2","Secretaria B"\n',
        encoding='utf-8',
    )
    return csv_dir


@pytest.fixture
def pasta_scripts(tmp_path):
    """Cria pasta de scripts SQL temporária."""
    sql_dir = tmp_path / 'scripts'
    sql_dir.mkdir()
    return sql_dir


@pytest.fixture
def db_config_fake():
    """Config de banco com valores fictícios (para mocks)."""
    return {
        'host':     'localhost',
        'port':     5432,
        'dbname':   'execon_test',
        'user':     'execon',
        'password': 'secret',
        'schema':   'dados',
    }
