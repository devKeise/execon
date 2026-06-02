"""
Testes do ExeCon — cobertura de unidade e integração.

Execução:
    pytest tests/test_execon.py -v                        # todos
    pytest tests/test_execon.py -v -m "not integracao"   # só unitários (~0.5s)
    pytest tests/test_execon.py -v -m integracao          # só integração (requer banco)
"""

import csv
import json
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path

import pytest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from loader import (
    _deletar_tabela,
    _garantir_schema,
    _garantir_tabela,
    _inserir_registros,
    _ler_csv,
    _classificar_arquivos,
    derivar_nome_tabela,
    executar_carga,
    listar_csvs,
)
import profiles
from extrator import carregar_estado, tem_extracao_pendente, _salvar_estado


# ==============================================================================
# Fixtures de banco (integração)
# ==============================================================================

def _conexao_teste():
    import psycopg2
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'), override=True)
    return psycopg2.connect(
        host='204.216.184.244',
        port=5432,
        dbname='sfinge',
        user='postgres',
        password='#1qaz2wsx!',
        connect_timeout=5,
    )

_DB_CONFIG_TESTE = {
    'host':     '204.216.184.244',
    'port':     5432,
    'dbname':   'sfinge',
    'user':     'postgres',
    'password': '#1qaz2wsx!',
    'schema':   'dados',
}


# ==============================================================================
# Testes unitários — derivar_nome_tabela
# ==============================================================================

class TestDerivarNomeTabela(unittest.TestCase):

    def test_padrao_normal(self):
        self.assertEqual(
            derivar_nome_tabela('tab_01_cargo_funcao_202606011109.csv'),
            'tab_01_cargo_funcao'
        )

    def test_nome_com_multiplos_underscores(self):
        self.assertEqual(
            derivar_nome_tabela('tab_10_agente_publico_202606011109.csv'),
            'tab_10_agente_publico'
        )

    def test_sem_timestamp(self):
        self.assertEqual(
            derivar_nome_tabela('tab_01_cargo_funcao.csv'),
            'tab_01_cargo_funcao'
        )

    def test_arquivo_sem_extensao_csv(self):
        resultado = derivar_nome_tabela('tab_03_quadro_vagas_202606011109.csv')
        self.assertEqual(resultado, 'tab_03_quadro_vagas')

    def test_nome_resultante_vazio_levanta_excecao(self):
        # '_202606011109.csv' → stem '_202606011109' → regex remove '_\d{12}' → '' → ValueError
        with self.assertRaises(ValueError):
            derivar_nome_tabela('_202606011109.csv')


# ==============================================================================
# Testes unitários — listar_csvs
# ==============================================================================

class TestListarCsvs(unittest.TestCase):

    def test_pasta_inexistente(self):
        with self.assertRaises(FileNotFoundError):
            listar_csvs('/caminho/que/nao/existe')

    def test_pasta_vazia(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                listar_csvs(tmp)

    def test_pasta_sem_csvs(self):
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, 'arquivo.txt'), 'w').close()
            with self.assertRaises(ValueError):
                listar_csvs(tmp)

    def test_retorna_apenas_csvs(self):
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, 'dados_202606011109.csv'), 'w').close()
            open(os.path.join(tmp, 'outro.txt'), 'w').close()
            arquivos = listar_csvs(tmp)
            self.assertEqual(arquivos, ['dados_202606011109.csv'])

    def test_retorna_ordenado(self):
        with tempfile.TemporaryDirectory() as tmp:
            for nome in ['tab_c_202606011109.csv', 'tab_a_202606011109.csv', 'tab_b_202606011109.csv']:
                open(os.path.join(tmp, nome), 'w').close()
            arquivos = listar_csvs(tmp)
            self.assertEqual(arquivos, sorted(arquivos))


# ==============================================================================
# Testes unitários — _ler_csv
# ==============================================================================

class TestLerCsv(unittest.TestCase):

    def test_leitura_utf8(self):
        with tempfile.NamedTemporaryFile(suffix='.csv', delete=False, mode='w', encoding='utf-8') as f:
            f.write('"nome","valor"\n"João","100"\n')
            path = f.name
        try:
            colunas, registros = _ler_csv(path)
            self.assertEqual(colunas, ['nome', 'valor'])
            self.assertEqual(registros[0]['nome'], 'João')
        finally:
            os.unlink(path)

    def test_leitura_latin1(self):
        with tempfile.NamedTemporaryFile(suffix='.csv', delete=False) as f:
            path = f.name
        with open(path, 'w', encoding='latin-1', newline='') as f:
            f.write('"nome","cidade"\n"José","São Paulo"\n')
        try:
            colunas, registros = _ler_csv(path)
            self.assertEqual(registros[0]['cidade'], 'São Paulo')
        finally:
            os.unlink(path)

    def test_csv_sem_dados(self):
        with tempfile.NamedTemporaryFile(suffix='.csv', delete=False, mode='w', encoding='utf-8') as f:
            f.write('"col1","col2"\n')
            path = f.name
        try:
            colunas, registros = _ler_csv(path)
            self.assertEqual(colunas, ['col1', 'col2'])
            self.assertEqual(registros, [])
        finally:
            os.unlink(path)

    def test_csv_com_campos_vazios(self):
        with tempfile.NamedTemporaryFile(suffix='.csv', delete=False, mode='w', encoding='utf-8') as f:
            f.write('"a","b","c"\n"1","","3"\n')
            path = f.name
        try:
            colunas, registros = _ler_csv(path)
            self.assertEqual(registros[0]['b'], '')
        finally:
            os.unlink(path)

    def test_arquivo_inexistente(self):
        with self.assertRaises(FileNotFoundError):
            _ler_csv('/nao/existe.csv')


# ==============================================================================
# Testes unitários — profiles
# ==============================================================================

class TestProfiles(unittest.TestCase):

    def setUp(self):
        self._arquivo_original = profiles._ARQUIVO
        self._tmp = tempfile.NamedTemporaryFile(suffix='.json', delete=False)
        self._tmp.close()
        profiles._ARQUIVO = Path(self._tmp.name)

    def tearDown(self):
        profiles._ARQUIVO = self._arquivo_original
        os.unlink(self._tmp.name)

    def test_carregar_arquivo_inexistente(self):
        os.unlink(self._tmp.name)
        self.assertEqual(profiles.carregar(), [])
        open(self._tmp.name, 'w').close()

    def test_salvar_e_carregar(self):
        perfis = [{'nome': 'Teste', 'host': '127.0.0.1', 'porta': '5432',
                   'banco': 'db', 'schema': 'dados', 'usuario': 'u', 'senha': 's'}]
        profiles.salvar(perfis)
        carregados = profiles.carregar()
        self.assertEqual(carregados, perfis)

    def test_carregar_json_invalido(self):
        with open(self._tmp.name, 'w') as f:
            f.write('não é json')
        self.assertEqual(profiles.carregar(), [])

    def test_salvar_multiplos_perfis(self):
        perfis = [
            {'nome': 'A', 'host': '1.1.1.1', 'porta': '5432',
             'banco': 'db1', 'schema': 'dados', 'usuario': 'u', 'senha': 's'},
            {'nome': 'B', 'host': '2.2.2.2', 'porta': '5432',
             'banco': 'db2', 'schema': 'dados', 'usuario': 'u', 'senha': 's'},
        ]
        profiles.salvar(perfis)
        self.assertEqual(len(profiles.carregar()), 2)

    def test_salvar_lista_vazia(self):
        profiles.salvar([])
        self.assertEqual(profiles.carregar(), [])


# ==============================================================================
# Testes unitários — classificação de arquivos (lotes vs avulsos)
# ==============================================================================

class TestClassificarArquivos(unittest.TestCase):

    def test_arquivo_avulso(self):
        _, avulsos = _classificar_arquivos(['tab_01_cargo_funcao_202606011109.csv'])
        self.assertEqual(avulsos, ['tab_01_cargo_funcao_202606011109.csv'])

    def test_arquivo_lote(self):
        grupos, avulsos = _classificar_arquivos(['tab_10_agente_publico_lote001_202606021400.csv'])
        self.assertIn('tab_10_agente_publico', grupos)
        self.assertEqual(avulsos, [])

    def test_multiplos_lotes_ordenados(self):
        arquivos = [
            'tab_10_lote003_202606021400.csv',
            'tab_10_lote001_202606021400.csv',
            'tab_10_lote002_202606021400.csv',
        ]
        grupos, _ = _classificar_arquivos(arquivos)
        nomes = [arq for _, arq in [(1, 'tab_10_lote001_202606021400.csv'),
                                     (2, 'tab_10_lote002_202606021400.csv'),
                                     (3, 'tab_10_lote003_202606021400.csv')]]
        self.assertEqual([a for _, a in grupos['tab_10']], nomes)

    def test_mistura_lotes_e_avulsos(self):
        arquivos = [
            'tab_01_202606011109.csv',
            'tab_10_lote001_202606021400.csv',
            'tab_10_lote002_202606021400.csv',
        ]
        grupos, avulsos = _classificar_arquivos(arquivos)
        self.assertEqual(len(grupos['tab_10']), 2)
        self.assertEqual(avulsos, ['tab_01_202606011109.csv'])


# ==============================================================================
# Testes unitários — estado de extração
# ==============================================================================

class TestEstadoExtracao(unittest.TestCase):

    def setUp(self):
        import extrator
        self._arquivo_original = extrator._ESTADO_ARQUIVO
        self._tmp = tempfile.NamedTemporaryFile(suffix='.json', delete=False)
        self._tmp.close()
        extrator._ESTADO_ARQUIVO = Path(self._tmp.name)

    def tearDown(self):
        import extrator
        extrator._ESTADO_ARQUIVO = self._arquivo_original
        try:
            os.unlink(self._tmp.name)
        except FileNotFoundError:
            pass

    def test_sem_estado_nao_ha_pendencia(self):
        import extrator
        os.unlink(self._tmp.name)
        extrator._ESTADO_ARQUIVO = Path(self._tmp.name)
        self.assertFalse(tem_extracao_pendente())

    def test_estado_com_tabela_pendente(self):
        estado = {
            'extracao_atual': {
                'perfil': 'Teste', 'schema': 'dados', 'timestamp': '202606021400',
                'tabelas': {
                    'tab_01': {'status': 'concluida'},
                    'tab_02': {'status': 'em_progresso'},
                }
            }
        }
        _salvar_estado(estado)
        self.assertTrue(tem_extracao_pendente())

    def test_estado_todas_concluidas_sem_pendencia(self):
        estado = {
            'extracao_atual': {
                'perfil': 'Teste', 'schema': 'dados', 'timestamp': '202606021400',
                'tabelas': {
                    'tab_01': {'status': 'concluida'},
                    'tab_02': {'status': 'concluida'},
                }
            }
        }
        _salvar_estado(estado)
        self.assertFalse(tem_extracao_pendente())


# ==============================================================================
# Testes de integração — banco de dados
# ==============================================================================

@pytest.mark.integracao
class TestBancoDados(unittest.TestCase):

    SCHEMA_TESTE = 'dados_teste_execon'

    def setUp(self):
        self.conn = _conexao_teste()

    def tearDown(self):
        with self.conn.cursor() as cur:
            cur.execute(f'DROP SCHEMA IF EXISTS {self.SCHEMA_TESTE} CASCADE')
        self.conn.commit()
        self.conn.close()

    def test_conexao_banco(self):
        self.assertFalse(self.conn.closed)

    def test_garantir_schema_cria_se_nao_existe(self):
        _garantir_schema(self.conn, self.SCHEMA_TESTE)
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT schema_name FROM information_schema.schemata WHERE schema_name = %s",
                (self.SCHEMA_TESTE,)
            )
            self.assertIsNotNone(cur.fetchone())

    def test_garantir_schema_idempotente(self):
        _garantir_schema(self.conn, self.SCHEMA_TESTE)
        _garantir_schema(self.conn, self.SCHEMA_TESTE)

    def test_garantir_tabela_cria_colunas_como_text(self):
        _garantir_schema(self.conn, self.SCHEMA_TESTE)
        _garantir_tabela(self.conn, self.SCHEMA_TESTE, 'tab_teste', ['col_a', 'col_b', 'col_c'])
        with self.conn.cursor() as cur:
            cur.execute(
                """SELECT column_name, data_type
                   FROM information_schema.columns
                   WHERE table_schema = %s AND table_name = 'tab_teste'
                   ORDER BY ordinal_position""",
                (self.SCHEMA_TESTE,)
            )
            rows = cur.fetchall()
        self.assertEqual(len(rows), 3)
        for _, tipo in rows:
            self.assertEqual(tipo, 'text')

    def test_garantir_tabela_idempotente(self):
        _garantir_schema(self.conn, self.SCHEMA_TESTE)
        _garantir_tabela(self.conn, self.SCHEMA_TESTE, 'tab_teste', ['col_a'])
        _garantir_tabela(self.conn, self.SCHEMA_TESTE, 'tab_teste', ['col_a'])

    def test_inserir_e_deletar(self):
        _garantir_schema(self.conn, self.SCHEMA_TESTE)
        _garantir_tabela(self.conn, self.SCHEMA_TESTE, 'tab_carga', ['nome', 'valor'])
        _inserir_registros(self.conn, self.SCHEMA_TESTE, 'tab_carga', ['nome', 'valor'],
                           [{'nome': 'a', 'valor': '1'}, {'nome': 'b', 'valor': '2'}])
        with self.conn.cursor() as cur:
            cur.execute(f'SELECT count(*) FROM {self.SCHEMA_TESTE}."tab_carga"')
            self.assertEqual(cur.fetchone()[0], 2)
        _deletar_tabela(self.conn, self.SCHEMA_TESTE, 'tab_carga')
        _inserir_registros(self.conn, self.SCHEMA_TESTE, 'tab_carga', ['nome', 'valor'],
                           [{'nome': 'x', 'valor': '9'}])
        with self.conn.cursor() as cur:
            cur.execute(f'SELECT count(*) FROM {self.SCHEMA_TESTE}."tab_carga"')
            self.assertEqual(cur.fetchone()[0], 1)

    def test_inserir_tabela_vazia(self):
        _garantir_schema(self.conn, self.SCHEMA_TESTE)
        _garantir_tabela(self.conn, self.SCHEMA_TESTE, 'tab_vazia', ['col'])
        _inserir_registros(self.conn, self.SCHEMA_TESTE, 'tab_vazia', ['col'], [])
        with self.conn.cursor() as cur:
            cur.execute(f'SELECT count(*) FROM {self.SCHEMA_TESTE}."tab_vazia"')
            self.assertEqual(cur.fetchone()[0], 0)


# ==============================================================================
# Testes de integração — carga completa end-to-end
# ==============================================================================

@pytest.mark.integracao
class TestCargaCompleta(unittest.TestCase):

    def _logger(self):
        logger = logging.getLogger('execon')
        if not logger.handlers:
            logger.addHandler(logging.StreamHandler())
            logger.setLevel(logging.INFO)

    def test_executa_carga_com_csvs_reais(self):
        pasta_csvs = os.path.join(os.path.dirname(__file__), '..', 'csvs')
        if not os.path.exists(pasta_csvs):
            self.skipTest("Pasta csvs/ não encontrada")
        self._logger()
        executar_carga(csv_folder=pasta_csvs, db_config=_DB_CONFIG_TESTE)
        import psycopg2
        conn = _conexao_teste()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema = %s",
                (_DB_CONFIG_TESTE['schema'],)
            )
            qtd = cur.fetchone()[0]
        conn.close()
        self.assertGreater(qtd, 0)

    def test_pasta_inexistente_nao_levanta_excecao(self):
        self._logger()
        try:
            executar_carga(csv_folder='/pasta/que/nao/existe', db_config=_DB_CONFIG_TESTE)
        except Exception as e:
            self.fail(f"executar_carga lançou exceção inesperada: {e}")

    def test_credenciais_invalidas_nao_levanta_excecao(self):
        self._logger()
        db_invalido = {**_DB_CONFIG_TESTE, 'password': 'senha_errada'}
        try:
            executar_carga(csv_folder='csvs', db_config=db_invalido)
        except Exception as e:
            self.fail(f"executar_carga lançou exceção inesperada: {e}")


# ==============================================================================
# Testes unitários — logger
# ==============================================================================

class TestLogger(unittest.TestCase):

    def test_cria_arquivo_de_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ['LOG_FOLDER'] = tmp
            os.environ['LOG_RETENTION_DAYS'] = '30'
            import importlib
            import config
            importlib.reload(config)
            import logger as logger_mod
            importlib.reload(logger_mod)
            logger_mod.setup_logger()
            logs = [f for f in os.listdir(tmp) if f.endswith('.log')]
            self.assertGreater(len(logs), 0)

    def test_limpa_logs_antigos(self):
        with tempfile.TemporaryDirectory() as tmp:
            from datetime import datetime, timedelta
            antigo = os.path.join(tmp, 'execon_2000-01-01.log')
            open(antigo, 'w').close()
            data_antiga = (datetime.now() - timedelta(days=31)).timestamp()
            os.utime(antigo, (data_antiga, data_antiga))
            os.environ['LOG_FOLDER'] = tmp
            os.environ['LOG_RETENTION_DAYS'] = '30'
            import importlib
            import config
            importlib.reload(config)
            import logger as logger_mod
            importlib.reload(logger_mod)
            logger_mod.setup_logger()
            self.assertFalse(os.path.exists(antigo))


if __name__ == '__main__':
    unittest.main()
