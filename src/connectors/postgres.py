import psycopg2
import psycopg2.extensions
from .base import ConectorBase


class ConectorPostgreSQL(ConectorBase):

    def conectar(self, perfil):
        return psycopg2.connect(
            host=perfil['host'],
            port=int(perfil['porta']),
            dbname=perfil['banco'],
            user=perfil['usuario'],
            password=perfil['senha'],
            connect_timeout=10,
        )

    def iniciar_snapshot(self, conn):
        conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_SERIALIZABLE)

    def listar_schemas(self, conn):
        with conn.cursor() as cur:
            cur.execute("""
                SELECT schema_name FROM information_schema.schemata
                WHERE schema_name NOT IN ('pg_catalog','information_schema','pg_toast')
                ORDER BY schema_name
            """)
            return [r[0] for r in cur.fetchall()]

    def listar_tabelas(self, conn, schema):
        with conn.cursor() as cur:
            cur.execute("""
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = %s AND table_type = 'BASE TABLE'
                ORDER BY table_name
            """, (schema,))
            return [r[0] for r in cur.fetchall()]

    def obter_chave_primaria(self, conn, schema, tabela):
        with conn.cursor() as cur:
            cur.execute("""
                SELECT kcu.column_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                    ON tc.constraint_name = kcu.constraint_name
                    AND tc.table_schema   = kcu.table_schema
                WHERE tc.constraint_type = 'PRIMARY KEY'
                  AND tc.table_schema    = %s
                  AND tc.table_name      = %s
                ORDER BY kcu.ordinal_position
            """, (schema, tabela))
            return [r[0] for r in cur.fetchall()]

    def exportar_lote_keyset(self, conn, schema, tabela, coluna_pk, ultimo_valor, tamanho):
        with conn.cursor() as cur:
            if ultimo_valor is None:
                cur.execute(
                    f'SELECT * FROM "{schema}"."{tabela}" ORDER BY "{coluna_pk}" LIMIT %s',
                    (tamanho,)
                )
            else:
                cur.execute(
                    f'SELECT * FROM "{schema}"."{tabela}" WHERE "{coluna_pk}" > %s ORDER BY "{coluna_pk}" LIMIT %s',
                    (ultimo_valor, tamanho)
                )
            colunas = [d[0] for d in cur.description]
            return colunas, cur.fetchall()

    def exportar_lote_offset(self, conn, schema, tabela, offset, tamanho):
        with conn.cursor() as cur:
            cur.execute(
                f'SELECT * FROM "{schema}"."{tabela}" ORDER BY 1 LIMIT %s OFFSET %s',
                (tamanho, offset)
            )
            colunas = [d[0] for d in cur.description]
            return colunas, cur.fetchall()

    def exportar_tabela(self, conn, schema, tabela):
        with conn.cursor() as cur:
            cur.execute(f'SELECT * FROM "{schema}"."{tabela}"')
            colunas = [d[0] for d in cur.description]
            return colunas, cur.fetchall()

    def fechar(self, conn):
        conn.close()
