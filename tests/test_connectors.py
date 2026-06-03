"""
Testes dos conectores de banco de dados.

Cobertura:
    - ConectorBase.mensagem_erro  (função pura, sem DB)
    - obter_conector              (factory)
    - ConectorPostgreSQL          (métodos com mock de conexão psycopg2)
    - ConectorSQLServer           (comportamento com pyodbc ausente/sem driver)

Execução:
    pytest tests/test_connectors.py -v
"""

import sys
import os
import unittest
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))


# ==============================================================================
# TestMensagemErro — ConectorBase.mensagem_erro (função pura)
# ==============================================================================

class TestMensagemErro(unittest.TestCase):

    def _msg(self, texto):
        from connectors.base import ConectorBase
        return ConectorBase.mensagem_erro(Exception(texto))

    def test_senha_errada(self):
        msg = self._msg('password authentication failed for user "execon"')
        self.assertIn('senha', msg.lower())

    def test_autenticacao_falhou(self):
        msg = self._msg('authentication failed')
        self.assertIn('senha', msg.lower())

    def test_login_failed_sqlserver(self):
        msg = self._msg('Login failed for user "sa".')
        self.assertIn('senha', msg.lower())

    def test_host_nao_encontrado(self):
        msg = self._msg('could not translate host name "db.tjms.jus.br" to address')
        self.assertIn('host', msg.lower())

    def test_conexao_recusada(self):
        msg = self._msg('connection refused (port 5432)')
        self.assertIn('porta', msg.lower())

    def test_banco_nao_existe(self):
        msg = self._msg('database "execon_prod" does not exist')
        self.assertIn('banco', msg.lower())

    def test_timeout(self):
        msg = self._msg('connection timed out after 10 seconds')
        self.assertIn('tempo', msg.lower())

    def test_driver_odbc_ausente(self):
        msg = self._msg('driver not found: ODBC Driver 17 for SQL Server')
        self.assertIn('driver', msg.lower())

    def test_erro_desconhecido_inclui_mensagem_original(self):
        msg = self._msg('algo muito esquisito aconteceu')
        self.assertIn('algo muito esquisito', msg)


# ==============================================================================
# TestObterConector — factory obter_conector
# ==============================================================================

class TestObterConector(unittest.TestCase):

    def test_retorna_conector_postgresql(self):
        from connectors import obter_conector
        from connectors.postgres import ConectorPostgreSQL
        conector = obter_conector('postgresql')
        self.assertIsInstance(conector, ConectorPostgreSQL)

    def test_retorna_conector_sqlserver(self):
        from connectors import obter_conector
        from connectors.sqlserver import ConectorSQLServer
        conector = obter_conector('sqlserver')
        self.assertIsInstance(conector, ConectorSQLServer)

    def test_tipo_invalido_levanta_valueerror(self):
        from connectors import obter_conector
        with self.assertRaises(ValueError) as ctx:
            obter_conector('oracle')
        self.assertIn('oracle', str(ctx.exception))

    def test_tipo_vazio_levanta_valueerror(self):
        from connectors import obter_conector
        with self.assertRaises(ValueError):
            obter_conector('')


# ==============================================================================
# TestConectorPostgreSQL — métodos com conexão mockada
# ==============================================================================

class TestConectorPostgreSQL(unittest.TestCase):

    def _conn_mock(self, fetchall_return=None):
        """Cria um mock de conexão psycopg2 com cursor configurável."""
        cursor = MagicMock()
        cursor.fetchall.return_value = fetchall_return or []
        cursor.description = [('col_a',), ('col_b',)]

        conn = MagicMock()
        conn.cursor.return_value.__enter__ = lambda s: cursor
        conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        conn.cursor.return_value = cursor
        return conn, cursor

    def test_listar_schemas(self):
        from connectors.postgres import ConectorPostgreSQL
        conn, cursor = self._conn_mock(fetchall_return=[('dados',), ('public',)])
        cursor.fetchall.return_value = [('dados',), ('public',)]

        conector = ConectorPostgreSQL()
        # Monta o context manager do cursor manualmente
        cursor_cm = MagicMock()
        cursor_cm.__enter__ = MagicMock(return_value=cursor)
        cursor_cm.__exit__ = MagicMock(return_value=False)
        conn.cursor = MagicMock(return_value=cursor_cm)

        schemas = conector.listar_schemas(conn)
        self.assertIn('dados', schemas)
        self.assertIn('public', schemas)

    def test_listar_tabelas(self):
        from connectors.postgres import ConectorPostgreSQL
        cursor = MagicMock()
        cursor.fetchall.return_value = [('tab_01',), ('tab_02',)]
        cursor_cm = MagicMock()
        cursor_cm.__enter__ = MagicMock(return_value=cursor)
        cursor_cm.__exit__ = MagicMock(return_value=False)
        conn = MagicMock()
        conn.cursor = MagicMock(return_value=cursor_cm)

        conector = ConectorPostgreSQL()
        tabelas = conector.listar_tabelas(conn, 'dados')
        self.assertEqual(tabelas, ['tab_01', 'tab_02'])

    def test_obter_chave_primaria_com_pk(self):
        from connectors.postgres import ConectorPostgreSQL
        cursor = MagicMock()
        cursor.fetchall.return_value = [('id',)]
        cursor_cm = MagicMock()
        cursor_cm.__enter__ = MagicMock(return_value=cursor)
        cursor_cm.__exit__ = MagicMock(return_value=False)
        conn = MagicMock()
        conn.cursor = MagicMock(return_value=cursor_cm)

        conector = ConectorPostgreSQL()
        pk = conector.obter_chave_primaria(conn, 'dados', 'tab_01')
        self.assertEqual(pk, ['id'])

    def test_obter_chave_primaria_sem_pk(self):
        from connectors.postgres import ConectorPostgreSQL
        cursor = MagicMock()
        cursor.fetchall.return_value = []
        cursor_cm = MagicMock()
        cursor_cm.__enter__ = MagicMock(return_value=cursor)
        cursor_cm.__exit__ = MagicMock(return_value=False)
        conn = MagicMock()
        conn.cursor = MagicMock(return_value=cursor_cm)

        conector = ConectorPostgreSQL()
        pk = conector.obter_chave_primaria(conn, 'dados', 'tab_sem_pk')
        self.assertEqual(pk, [])

    def test_exportar_tabela_retorna_colunas_e_registros(self):
        from connectors.postgres import ConectorPostgreSQL
        cursor = MagicMock()
        cursor.description = [('id',), ('nome',)]
        cursor.fetchall.return_value = [(1, 'Alice'), (2, 'Bob')]
        cursor_cm = MagicMock()
        cursor_cm.__enter__ = MagicMock(return_value=cursor)
        cursor_cm.__exit__ = MagicMock(return_value=False)
        conn = MagicMock()
        conn.cursor = MagicMock(return_value=cursor_cm)

        conector = ConectorPostgreSQL()
        colunas, registros = conector.exportar_tabela(conn, 'dados', 'tab_01')
        self.assertEqual(colunas, ['id', 'nome'])
        self.assertEqual(len(registros), 2)

    def test_fechar_chama_close(self):
        from connectors.postgres import ConectorPostgreSQL
        conn = MagicMock()
        ConectorPostgreSQL().fechar(conn)
        conn.close.assert_called_once()


# ==============================================================================
# TestConectorSQLServer — comportamento com pyodbc ausente ou sem driver
# ==============================================================================

class TestConectorSQLServer(unittest.TestCase):

    def test_conectar_sem_pyodbc_levanta_runtime_error(self):
        from connectors import sqlserver as ss_mod
        original = ss_mod._PYODBC_OK
        try:
            ss_mod._PYODBC_OK = False
            from connectors.sqlserver import ConectorSQLServer
            conector = ConectorSQLServer()
            with self.assertRaises(RuntimeError) as ctx:
                conector.conectar({'host': 'x', 'porta': '1433', 'banco': 'db',
                                   'usuario': 'u', 'senha': 's'})
            self.assertIn('pyodbc', str(ctx.exception).lower())
        finally:
            ss_mod._PYODBC_OK = original

    def test_conectar_sem_driver_odbc_levanta_runtime_error(self):
        """Sem drivers ODBC instalados: deve levantar RuntimeError."""
        import connectors.sqlserver as ss_mod
        from connectors.sqlserver import ConectorSQLServer

        mock_pyodbc = MagicMock()
        mock_pyodbc.drivers.return_value = []

        original_pyodbc = getattr(ss_mod, 'pyodbc', MagicMock())
        original_ok = ss_mod._PYODBC_OK
        ss_mod.pyodbc = mock_pyodbc
        ss_mod._PYODBC_OK = True
        try:
            conector = ConectorSQLServer()
            with self.assertRaises(RuntimeError) as ctx:
                conector.conectar({'host': 'x', 'porta': '1433', 'banco': 'db',
                                   'usuario': 'u', 'senha': 's'})
            self.assertIn('ODBC', str(ctx.exception))
        finally:
            ss_mod.pyodbc = original_pyodbc
            ss_mod._PYODBC_OK = original_ok

    def test_conectar_usa_driver_mais_recente(self):
        """Quando há vários drivers ODBC, usa o último após ordenação."""
        import connectors.sqlserver as ss_mod
        from connectors.sqlserver import ConectorSQLServer

        mock_pyodbc = MagicMock()
        mock_pyodbc.drivers.return_value = [
            'ODBC Driver 17 for SQL Server',
            'ODBC Driver 18 for SQL Server',
        ]
        mock_conn = MagicMock()
        mock_pyodbc.connect.return_value = mock_conn

        original_pyodbc = getattr(ss_mod, 'pyodbc', MagicMock())
        original_ok = ss_mod._PYODBC_OK
        ss_mod.pyodbc = mock_pyodbc
        ss_mod._PYODBC_OK = True
        try:
            conector = ConectorSQLServer()
            conector.conectar({'host': 'srv', 'porta': '1433', 'banco': 'db',
                               'usuario': 'u', 'senha': 's'})
            conn_str = mock_pyodbc.connect.call_args[0][0]
            self.assertIn('ODBC Driver 18', conn_str)
        finally:
            ss_mod.pyodbc = original_pyodbc
            ss_mod._PYODBC_OK = original_ok

    def test_fechar_chama_close(self):
        from connectors.sqlserver import ConectorSQLServer
        conn = MagicMock()
        ConectorSQLServer().fechar(conn)
        conn.close.assert_called_once()


if __name__ == '__main__':
    unittest.main()
