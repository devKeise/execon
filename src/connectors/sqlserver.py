from .base import ConectorBase

try:
    import pyodbc
    _PYODBC_OK = True
except ImportError:
    _PYODBC_OK = False


class ConectorSQLServer(ConectorBase):

    def conectar(self, perfil):
        if not _PYODBC_OK:
            raise RuntimeError("pyodbc não está instalado. Execute: pip install pyodbc")
        drivers = [d for d in pyodbc.drivers() if 'SQL Server' in d]
        if not drivers:
            raise RuntimeError(
                "Nenhum driver ODBC para SQL Server encontrado. "
                "Instale o 'ODBC Driver 17 for SQL Server' da Microsoft."
            )
        driver = sorted(drivers)[-1]
        conn_str = (
            f"DRIVER={{{driver}}};"
            f"SERVER={perfil['host']},{perfil['porta']};"
            f"DATABASE={perfil['banco']};"
            f"UID={perfil['usuario']};"
            f"PWD={perfil['senha']};"
            "Connection Timeout=10;"
            "Encrypt=yes;"
            "TrustServerCertificate=yes;"
        )
        return pyodbc.connect(conn_str)

    def iniciar_snapshot(self, conn):
        cursor = conn.cursor()
        try:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL SNAPSHOT")
        except Exception:
            # SNAPSHOT não habilitado no banco — usa READ COMMITTED
            try:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            except Exception:
                pass

    def listar_schemas(self, conn):
        cursor = conn.cursor()
        cursor.execute("""
            SELECT DISTINCT TABLE_SCHEMA FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_TYPE = 'BASE TABLE' ORDER BY TABLE_SCHEMA
        """)
        return [r[0] for r in cursor.fetchall()]

    def listar_tabelas(self, conn, schema):
        cursor = conn.cursor()
        cursor.execute("""
            SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = ? AND TABLE_TYPE = 'BASE TABLE'
            ORDER BY TABLE_NAME
        """, schema)
        return [r[0] for r in cursor.fetchall()]

    def obter_chave_primaria(self, conn, schema, tabela):
        cursor = conn.cursor()
        cursor.execute("""
            SELECT kcu.COLUMN_NAME
            FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
            JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
                ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME
                AND tc.TABLE_SCHEMA   = kcu.TABLE_SCHEMA
            WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
              AND tc.TABLE_SCHEMA    = ?
              AND tc.TABLE_NAME      = ?
            ORDER BY kcu.ORDINAL_POSITION
        """, schema, tabela)
        return [r[0] for r in cursor.fetchall()]

    def exportar_lote_keyset(self, conn, schema, tabela, coluna_pk, ultimo_valor, tamanho):
        cursor = conn.cursor()
        if ultimo_valor is None:
            cursor.execute(
                f'SELECT TOP(?) * FROM [{schema}].[{tabela}] ORDER BY [{coluna_pk}]',
                tamanho
            )
        else:
            cursor.execute(
                f'SELECT TOP(?) * FROM [{schema}].[{tabela}] WHERE [{coluna_pk}] > ? ORDER BY [{coluna_pk}]',
                tamanho, ultimo_valor
            )
        colunas = [d[0] for d in cursor.description]
        return colunas, [tuple(r) for r in cursor.fetchall()]

    def exportar_lote_offset(self, conn, schema, tabela, offset, tamanho):
        cursor = conn.cursor()
        cursor.execute(
            f'SELECT * FROM [{schema}].[{tabela}] ORDER BY (SELECT NULL) OFFSET ? ROWS FETCH NEXT ? ROWS ONLY',
            offset, tamanho
        )
        colunas = [d[0] for d in cursor.description]
        return colunas, [tuple(r) for r in cursor.fetchall()]

    def exportar_tabela(self, conn, schema, tabela):
        cursor = conn.cursor()
        cursor.execute(f'SELECT * FROM [{schema}].[{tabela}]')
        colunas = [d[0] for d in cursor.description]
        return colunas, [tuple(r) for r in cursor.fetchall()]

    def fechar(self, conn):
        conn.close()
