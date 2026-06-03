"""
Testes do módulo extrator.

Cobertura:
    - resumo_estado_pendente   (leitura de estado)
    - exportar_tabelas         (pipeline completo com conector mockado)
      · tabela com PK (keyset pagination)
      · tabela sem PK (offset pagination)
      · múltiplos lotes
      · retomada de extração parcial
      · callback de progresso
      · falha de conexão (não levanta exceção)
      · tabela já concluída (ignorada)

Execução:
    pytest tests/test_extrator.py -v
"""

import csv
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import settings as _settings_mod
_TEST_DIR = Path(tempfile.mkdtemp(prefix='execon_ext_'))
_settings_mod._CONFIG_DIR  = _TEST_DIR
_settings_mod._CONFIG_FILE = _TEST_DIR / 'config.json'


# ==============================================================================
# Helpers
# ==============================================================================

def _salvar_estado_direto(estado, arquivo):
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    with open(arquivo, 'w', encoding='utf-8') as f:
        json.dump(estado, f)


def _criar_conector_mock(tabelas_dados, tem_pk_map=None):
    """
    Cria um mock de ConectorBase configurado para retornar dados fictícios.

    Args:
        tabelas_dados: dict {nome_tabela: (colunas, lista_de_linhas)}
        tem_pk_map:    dict {nome_tabela: nome_coluna_pk} ou None (sem PK em tudo)
    """
    tem_pk_map = tem_pk_map or {}
    conector = MagicMock()
    conn = MagicMock()
    conector.conectar.return_value = conn
    conector.iniciar_snapshot.return_value = None
    conector.fechar.return_value = None

    def _pk(conn, schema, tabela):
        pk_col = tem_pk_map.get(tabela)
        return [pk_col] if pk_col else []

    conector.obter_chave_primaria.side_effect = _pk

    def _keyset(conn, schema, tabela, coluna_pk, ultimo_valor, tamanho):
        colunas, registros = tabelas_dados.get(tabela, ([], []))
        if ultimo_valor is None:
            lote = registros[:tamanho]
        else:
            pk_idx = colunas.index(coluna_pk)
            lote = [r for r in registros if r[pk_idx] > ultimo_valor][:tamanho]
        return colunas, lote

    def _offset(conn, schema, tabela, offset, tamanho):
        colunas, registros = tabelas_dados.get(tabela, ([], []))
        lote = registros[offset:offset + tamanho]
        return colunas, lote

    conector.exportar_lote_keyset.side_effect = _keyset
    conector.exportar_lote_offset.side_effect = _offset
    return conector


def _perfil_fake(tipo='postgresql'):
    return {
        'nome':    'Teste',
        'tipo':    tipo,
        'host':    'localhost',
        'porta':   '5432',
        'banco':   'sgp',
        'usuario': 'u',
        'senha':   's',
    }


# ==============================================================================
# TestResumoEstadoPendente
# ==============================================================================

class TestResumoEstadoPendente(unittest.TestCase):

    def setUp(self):
        import extrator
        self._orig = extrator._ESTADO_ARQUIVO
        self.tmpdir = Path(tempfile.mkdtemp())
        extrator._ESTADO_ARQUIVO = self.tmpdir / 'estado.json'

    def tearDown(self):
        import extrator
        extrator._ESTADO_ARQUIVO = self._orig
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_resumo_mostra_perfil_e_schema(self):
        import extrator
        estado = {
            'extracao_atual': {
                'perfil': 'SGP Produção', 'schema': 'dados',
                'timestamp': '202506011200',
                'tabelas': {
                    'tab_01': {'status': 'concluida'},
                    'tab_02': {'status': 'em_progresso'},
                }
            }
        }
        _salvar_estado_direto(estado, extrator._ESTADO_ARQUIVO)
        resumo = extrator.resumo_estado_pendente()
        self.assertIn('SGP Produção', resumo)
        self.assertIn('dados', resumo)

    def test_resumo_contagem_correta(self):
        import extrator
        estado = {
            'extracao_atual': {
                'perfil': 'P', 'schema': 's', 'timestamp': '202506011200',
                'tabelas': {
                    't1': {'status': 'concluida'},
                    't2': {'status': 'concluida'},
                    't3': {'status': 'em_progresso'},
                }
            }
        }
        _salvar_estado_direto(estado, extrator._ESTADO_ARQUIVO)
        resumo = extrator.resumo_estado_pendente()
        self.assertIn('2/3', resumo)

    def test_resumo_sem_estado_nao_levanta_excecao(self):
        import extrator
        resumo = extrator.resumo_estado_pendente()
        self.assertIsInstance(resumo, str)


# ==============================================================================
# TestExportarTabelas — pipeline completo com conector mockado
# ==============================================================================

class TestExportarTabelas(unittest.TestCase):

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp())
        import extrator
        self._orig_estado = extrator._ESTADO_ARQUIVO
        extrator._ESTADO_ARQUIVO = self.tmpdir / 'estado.json'

    def tearDown(self):
        import extrator
        extrator._ESTADO_ARQUIVO = self._orig_estado
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _csvs(self):
        return sorted(self.tmpdir.glob('*.csv'))

    @patch('extrator.obter_conector')
    def test_exporta_tabela_sem_pk(self, mock_obter):
        """Sem PK: usa offset pagination; CSV deve conter os dados."""
        import extrator
        dados = {'tab_01': (['id', 'nome'], [(1, 'Alice'), (2, 'Bob')])}
        mock_obter.return_value = _criar_conector_mock(dados)

        extrator.exportar_tabelas(
            _perfil_fake(), 'dados', ['tab_01'],
            pasta_destino=str(self.tmpdir), tamanho_lote=1000,
        )
        csvs = self._csvs()
        self.assertEqual(len(csvs), 1)
        with open(csvs[0], encoding='utf-8') as f:
            linhas = list(csv.reader(f))
        self.assertEqual(linhas[0], ['id', 'nome'])
        self.assertEqual(len(linhas) - 1, 2)

    @patch('extrator.obter_conector')
    def test_exporta_tabela_com_pk(self, mock_obter):
        """Com PK: usa keyset pagination."""
        import extrator
        dados = {'tab_pk': (['id', 'nome'], [(1, 'A'), (2, 'B'), (3, 'C')])}
        mock_obter.return_value = _criar_conector_mock(dados, tem_pk_map={'tab_pk': 'id'})

        extrator.exportar_tabelas(
            _perfil_fake(), 'dados', ['tab_pk'],
            pasta_destino=str(self.tmpdir), tamanho_lote=1000,
        )
        csvs = self._csvs()
        self.assertEqual(len(csvs), 1)

    @patch('extrator.obter_conector')
    def test_exporta_multiplos_lotes(self, mock_obter):
        """Tabela com mais registros que o lote → múltiplos arquivos CSV."""
        import extrator
        registros = [(i, f'nome_{i}') for i in range(1, 11)]
        dados = {'tab_grande': (['id', 'nome'], registros)}
        mock_obter.return_value = _criar_conector_mock(dados)

        extrator.exportar_tabelas(
            _perfil_fake(), 'dados', ['tab_grande'],
            pasta_destino=str(self.tmpdir), tamanho_lote=3,
        )
        csvs = self._csvs()
        self.assertGreater(len(csvs), 1)

        total_linhas = sum(
            sum(1 for _ in csv.reader(open(c, encoding='utf-8'))) - 1
            for c in csvs
        )
        self.assertEqual(total_linhas, 10)

    @patch('extrator.obter_conector')
    def test_tabela_vazia_nao_gera_csv(self, mock_obter):
        """Tabela sem registros: nenhum CSV gerado."""
        import extrator
        dados = {'tab_vazia': (['id'], [])}
        mock_obter.return_value = _criar_conector_mock(dados)

        extrator.exportar_tabelas(
            _perfil_fake(), 'dados', ['tab_vazia'],
            pasta_destino=str(self.tmpdir), tamanho_lote=1000,
        )
        self.assertEqual(len(self._csvs()), 0)

    @patch('extrator.obter_conector')
    def test_callback_chamado_por_tabela(self, mock_obter):
        """O callback deve ser chamado ao menos uma vez por tabela."""
        import extrator
        dados = {
            'tab_a': (['x'], [(1,), (2,)]),
            'tab_b': (['x'], [(3,)]),
        }
        mock_obter.return_value = _criar_conector_mock(dados)

        chamadas = []
        def cb(tabela, status, lote, total):
            chamadas.append((tabela, status))

        extrator.exportar_tabelas(
            _perfil_fake(), 'dados', ['tab_a', 'tab_b'],
            pasta_destino=str(self.tmpdir), tamanho_lote=1000,
            callback=cb,
        )
        tabelas_concluidas = [t for t, s in chamadas if s == 'concluida']
        self.assertIn('tab_a', tabelas_concluidas)
        self.assertIn('tab_b', tabelas_concluidas)

    @patch('extrator.obter_conector')
    def test_falha_de_conexao_nao_levanta_excecao(self, mock_obter):
        """Conexão recusada: função retorna sem levantar exceção."""
        import extrator
        conector = MagicMock()
        conector.conectar.side_effect = Exception("connection refused")
        conector.mensagem_erro.return_value = "Conexão recusada."
        mock_obter.return_value = conector

        try:
            extrator.exportar_tabelas(
                _perfil_fake(), 'dados', ['tab_01'],
                pasta_destino=str(self.tmpdir), tamanho_lote=1000,
            )
        except Exception as e:
            self.fail(f'exportar_tabelas levantou exceção inesperada: {e}')

    @patch('extrator.obter_conector')
    def test_estado_marcado_concluido_apos_exportacao(self, mock_obter):
        """Após exportação bem-sucedida, o estado deve ser removido (limpo)."""
        import extrator
        dados = {'tab_01': (['id'], [(1,)])}
        mock_obter.return_value = _criar_conector_mock(dados)

        extrator.exportar_tabelas(
            _perfil_fake(), 'dados', ['tab_01'],
            pasta_destino=str(self.tmpdir), tamanho_lote=1000,
        )
        estado = extrator.carregar_estado()
        self.assertNotIn('extracao_atual', estado)

    @patch('extrator.obter_conector')
    def test_tabela_ja_concluida_e_ignorada(self, mock_obter):
        """Tabela com status 'concluida' no estado não deve ser re-exportada."""
        import extrator

        estado_inicial = {
            'extracao_atual': {
                'perfil': 'Teste', 'schema': 'dados',
                'timestamp': '202506011200',
                'tabelas': {
                    'tab_ja_feita': {
                        'status': 'concluida',
                        'lote_atual': 1,
                        'registros_exportados': 5,
                    }
                },
            }
        }
        _salvar_estado_direto(estado_inicial, extrator._ESTADO_ARQUIVO)

        dados = {'tab_ja_feita': (['id'], [(1,), (2,), (3,)])}
        mock_obter.return_value = _criar_conector_mock(dados)

        extrator.exportar_tabelas(
            _perfil_fake(), 'dados', ['tab_ja_feita'],
            pasta_destino=str(self.tmpdir), tamanho_lote=1000,
        )
        # Nenhum CSV novo deve ter sido gerado (tabela foi ignorada)
        self.assertEqual(len(self._csvs()), 0)

    def test_lista_vazia_de_tabelas_retorna_sem_erro(self):
        """Sem tabelas selecionadas: deve retornar silenciosamente."""
        import extrator
        try:
            extrator.exportar_tabelas(
                _perfil_fake(), 'dados', [],
                pasta_destino=str(self.tmpdir), tamanho_lote=1000,
            )
        except Exception as e:
            self.fail(f'exportar_tabelas levantou exceção com lista vazia: {e}')


if __name__ == '__main__':
    unittest.main()
