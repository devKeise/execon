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

# Aponta settings para pasta temporária durante testes (evita poluir AppData do usuário)
import settings as _settings_mod
_TEST_DIR = Path(tempfile.mkdtemp(prefix='execon_test_'))
_settings_mod._CONFIG_DIR  = _TEST_DIR
_settings_mod._CONFIG_FILE = _TEST_DIR / 'config.json'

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

def _carregar_config_teste():
    """Carrega credenciais do .env.test ou variáveis de ambiente. Skipa se não configurado."""
    env_test = os.path.join(os.path.dirname(__file__), '..', '.env.test')
    if os.path.exists(env_test):
        from dotenv import load_dotenv
        load_dotenv(env_test, override=True)
    host = os.getenv('TEST_DB_HOST')
    if not host:
        pytest.skip("Credenciais de teste não configuradas. Crie .env.test a partir de .env.test.example")
    return {
        'host':     host,
        'port':     int(os.getenv('TEST_DB_PORT', 5432)),
        'dbname':   os.getenv('TEST_DB_NAME'),
        'user':     os.getenv('TEST_DB_USER'),
        'password': os.getenv('TEST_DB_PASSWORD'),
        'schema':   'dados',
    }


def _conexao_teste():
    import psycopg2
    cfg = _carregar_config_teste()
    return psycopg2.connect(
        host=cfg['host'], port=cfg['port'], dbname=cfg['dbname'],
        user=cfg['user'], password=cfg['password'], connect_timeout=5,
    )


def _db_config_teste():
    return _carregar_config_teste()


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
# Testes unitários — settings
# ==============================================================================

class TestSettings(unittest.TestCase):

    def setUp(self):
        import settings
        self._orig_dir  = settings._CONFIG_DIR
        self._orig_file = settings._CONFIG_FILE
        self._tmp = Path(tempfile.mkdtemp(prefix='execon_settings_'))
        settings._CONFIG_DIR  = self._tmp
        settings._CONFIG_FILE = self._tmp / 'config.json'

    def tearDown(self):
        import settings
        settings._CONFIG_DIR  = self._orig_dir
        settings._CONFIG_FILE = self._orig_file

    def test_retorna_defaults_sem_arquivo(self):
        import settings
        cfg = settings.carregar()
        self.assertEqual(cfg['tamanho_lote'], 10000)
        self.assertEqual(cfg['csv_folder'], '')  # sem padrão — usuário configura

    def test_salvar_e_carregar(self):
        import settings
        settings.salvar({'csv_folder': '/dados', 'tamanho_lote': 5000,
                         'scripts_folder': 'scripts', 'log_folder': 'logs',
                         'log_retention_days': 15})
        cfg = settings.carregar()
        self.assertEqual(cfg['csv_folder'], '/dados')
        self.assertEqual(cfg['tamanho_lote'], 5000)

    def test_merge_com_defaults_em_chaves_ausentes(self):
        import settings
        settings.salvar({'csv_folder': '/custom'})
        cfg = settings.carregar()
        self.assertIn('tamanho_lote', cfg)  # default preenchido

    def test_get_retorna_valor(self):
        import settings
        settings.salvar({'tamanho_lote': 999, 'csv_folder': 'x',
                         'scripts_folder': 'y', 'log_folder': 'z',
                         'log_retention_days': 7})
        self.assertEqual(settings.get('tamanho_lote'), 999)


# ==============================================================================
# Testes unitários — credentials
# ==============================================================================

class TestCredentials(unittest.TestCase):

    def setUp(self):
        import credentials, settings
        self._tmp = Path(tempfile.mkdtemp(prefix='execon_cred_'))
        self._orig_dir  = settings._CONFIG_DIR
        self._orig_file = settings._CONFIG_FILE
        settings._CONFIG_DIR  = self._tmp
        settings._CONFIG_FILE = self._tmp / 'config.json'
        credentials._CRED_FILE = self._tmp / 'credentials.enc'
        credentials._KEY_FILE  = self._tmp / '.ckey'

    def tearDown(self):
        import settings
        settings._CONFIG_DIR  = self._orig_dir
        settings._CONFIG_FILE = self._orig_file

    def test_salvar_e_carregar(self):
        import credentials
        credentials.salvar_senha('perfil_teste', 'senha123')
        self.assertEqual(credentials.carregar_senha('perfil_teste'), 'senha123')

    def test_excluir(self):
        import credentials
        credentials.salvar_senha('perfil_del', 'abc')
        credentials.excluir_senha('perfil_del')
        self.assertEqual(credentials.carregar_senha('perfil_del'), '')

    def test_carregar_inexistente_retorna_vazio(self):
        import credentials
        self.assertEqual(credentials.carregar_senha('nao_existe'), '')

    def test_backend_ativo_retorna_string(self):
        import credentials
        self.assertIsInstance(credentials.backend_ativo(), str)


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
        cfg = _db_config_teste()
        self._logger()
        executar_carga(csv_folder=pasta_csvs, db_config=cfg)
        import psycopg2
        conn = _conexao_teste()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema = %s",
                (cfg['schema'],)
            )
            qtd = cur.fetchone()[0]
        conn.close()
        self.assertGreater(qtd, 0)

    def test_pasta_inexistente_nao_levanta_excecao(self):
        self._logger()
        try:
            executar_carga(csv_folder='/pasta/que/nao/existe', db_config=_db_config_teste())
        except Exception as e:
            self.fail(f"executar_carga lançou exceção inesperada: {e}")

    def test_credenciais_invalidas_nao_levanta_excecao(self):
        self._logger()
        cfg = _db_config_teste()
        db_invalido = {**cfg, 'password': 'senha_errada'}
        try:
            executar_carga(csv_folder='csvs', db_config=db_invalido)
        except Exception as e:
            self.fail(f"executar_carga lançou exceção inesperada: {e}")


# ==============================================================================
# Testes unitários — logger
# ==============================================================================

class TestLogger(unittest.TestCase):

    def _patch_settings(self, tmp, retention=30):
        import settings
        orig_cfg  = settings._CONFIG_FILE
        orig_dir  = settings._CONFIG_DIR
        settings._CONFIG_DIR  = Path(tmp)
        settings._CONFIG_FILE = Path(tmp) / 'config.json'
        settings.salvar({'log_folder': tmp, 'log_retention_days': retention,
                         'csv_folder': 'csvs', 'scripts_folder': 'scripts',
                         'tamanho_lote': 10000})
        return orig_dir, orig_cfg

    def _restore_settings(self, orig_dir, orig_cfg):
        import settings
        settings._CONFIG_DIR  = orig_dir
        settings._CONFIG_FILE = orig_cfg

    def test_cria_arquivo_de_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            orig = self._patch_settings(tmp)
            try:
                import importlib, logger as logger_mod
                importlib.reload(logger_mod)
                logger_mod.setup_logger()
                # v0.9: logs em subpastas execucao/, auditoria/, debug/
                logs = []
                for subdir in ('execucao', 'auditoria', 'debug'):
                    pasta = os.path.join(tmp, subdir)
                    if os.path.exists(pasta):
                        logs += [f for f in os.listdir(pasta) if f.endswith('.log')]
                self.assertGreater(len(logs), 0)
            finally:
                self._restore_settings(*orig)

    def test_limpa_logs_antigos(self):
        with tempfile.TemporaryDirectory() as tmp:
            from datetime import datetime, timedelta
            # v0.9: logs de execução ficam em execucao/
            pasta_exec = os.path.join(tmp, 'execucao')
            os.makedirs(pasta_exec, exist_ok=True)
            antigo = os.path.join(pasta_exec, 'execucao.log.2000-01-01')
            open(antigo, 'w').close()
            data_antiga = (datetime.now() - timedelta(days=31)).timestamp()
            os.utime(antigo, (data_antiga, data_antiga))
            orig = self._patch_settings(tmp, retention=30)
            try:
                import importlib, logger as logger_mod
                importlib.reload(logger_mod)
                logger_mod.setup_logger()
                self.assertFalse(os.path.exists(antigo))
            finally:
                self._restore_settings(*orig)


# ==============================================================================
# Testes unitários — script_runner
# ==============================================================================

class TestScriptRunner(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        import script_runner as sr
        self.sr = sr
        # Redireciona arquivo de estado para pasta temporária
        self._estado_original = sr._ESTADO_ARQUIVO
        sr._ESTADO_ARQUIVO = Path(self.tmpdir) / 'estado_scripts.json'

    def tearDown(self):
        self.sr._ESTADO_ARQUIVO = self._estado_original
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _criar_script(self, nome, conteudo):
        caminho = os.path.join(self.tmpdir, nome)
        with open(caminho, 'w', encoding='utf-8') as f:
            f.write(conteudo)
        return caminho

    # ── ler_metadados_script ──────────────────────────────────────────────

    def test_metadados_padrao(self):
        """Sem comentários de metadados: retorna valores padrão"""
        caminho = self._criar_script('s.sql', 'SELECT 1')
        meta = self.sr.ler_metadados_script(caminho)
        self.assertEqual(meta['timeout'], self.sr.TIMEOUT_PADRAO)
        self.assertEqual(meta['descricao'], '')

    def test_metadados_timeout(self):
        """-- TIMEOUT: N extrai valor numérico"""
        caminho = self._criar_script('s.sql', '-- TIMEOUT: 600\nSELECT 1')
        meta = self.sr.ler_metadados_script(caminho)
        self.assertEqual(meta['timeout'], 600)

    def test_metadados_descricao(self):
        """-- DESCRIPTION: texto extrai a descrição"""
        caminho = self._criar_script('s.sql', '-- DESCRIPTION: Extrai cargos\nSELECT 1')
        meta = self.sr.ler_metadados_script(caminho)
        self.assertEqual(meta['descricao'], 'Extrai cargos')

    def test_metadados_completos(self):
        """TIMEOUT e DESCRIPTION juntos"""
        conteudo = '-- TIMEOUT: 900\n-- DESCRIPTION: Relatório completo\nSELECT 1'
        caminho = self._criar_script('s.sql', conteudo)
        meta = self.sr.ler_metadados_script(caminho)
        self.assertEqual(meta['timeout'], 900)
        self.assertEqual(meta['descricao'], 'Relatório completo')

    def test_metadados_para_no_primeiro_nao_comentario(self):
        """Metadados após código SQL (fora dos comentários iniciais) são ignorados"""
        conteudo = 'SELECT 1\n-- TIMEOUT: 999'
        caminho = self._criar_script('s.sql', conteudo)
        meta = self.sr.ler_metadados_script(caminho)
        self.assertEqual(meta['timeout'], self.sr.TIMEOUT_PADRAO)

    # ── listar_scripts ────────────────────────────────────────────────────

    def test_listar_pasta_inexistente(self):
        resultado = self.sr.listar_scripts('/pasta/que/nao/existe/jamais')
        self.assertEqual(resultado, [])

    def test_listar_pasta_vazia(self):
        resultado = self.sr.listar_scripts(self.tmpdir)
        self.assertEqual(resultado, [])

    def test_listar_ignora_nao_sql(self):
        self._criar_script('arq.txt', 'SELECT 1')
        resultado = self.sr.listar_scripts(self.tmpdir)
        self.assertEqual(resultado, [])

    def test_listar_retorna_nome_e_caminho(self):
        self._criar_script('tab_01.sql', 'SELECT 1')
        resultado = self.sr.listar_scripts(self.tmpdir)
        self.assertEqual(len(resultado), 1)
        self.assertEqual(resultado[0]['nome'], 'tab_01')
        self.assertTrue(resultado[0]['caminho'].endswith('tab_01.sql'))

    def test_listar_ordenado_alfabeticamente(self):
        for nome in ['c.sql', 'a.sql', 'b.sql']:
            self._criar_script(nome, 'SELECT 1')
        resultado = self.sr.listar_scripts(self.tmpdir)
        self.assertEqual([s['nome'] for s in resultado], ['a', 'b', 'c'])

    # ── carregar_estado / tem_scripts_pendentes / resumo ─────────────────

    def test_carregar_estado_sem_arquivo(self):
        estado = self.sr.carregar_estado()
        self.assertEqual(estado, {})

    def test_carregar_estado_arquivo_corrompido(self):
        with open(self.sr._ESTADO_ARQUIVO, 'w') as f:
            f.write('{ json invalido }}}')
        estado = self.sr.carregar_estado()
        self.assertEqual(estado, {})

    def test_tem_scripts_pendentes_sem_estado(self):
        self.assertFalse(self.sr.tem_scripts_pendentes())

    def test_tem_scripts_pendentes_com_em_progresso(self):
        estado = {'scripts': {
            's1': {'status': 'concluido'},
            's2': {'status': 'em_progresso'},
        }}
        self.sr._salvar_estado(estado)
        self.assertTrue(self.sr.tem_scripts_pendentes())

    def test_tem_scripts_pendentes_todos_concluidos(self):
        estado = {'scripts': {
            's1': {'status': 'concluido'},
            's2': {'status': 'concluido'},
        }}
        self.sr._salvar_estado(estado)
        self.assertFalse(self.sr.tem_scripts_pendentes())

    def test_resumo_scripts_pendentes_formato(self):
        estado = {'scripts': {
            's1': {'status': 'concluido'},
            's2': {'status': 'em_progresso'},
            's3': {'status': 'concluido'},
        }}
        self.sr._salvar_estado(estado)
        resumo = self.sr.resumo_scripts_pendentes()
        self.assertIn('2/3', resumo)


if __name__ == '__main__':
    unittest.main()
