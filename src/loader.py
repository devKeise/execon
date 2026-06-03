import csv
import getpass
import os
import re
from contextlib import contextmanager

import psycopg2
from psycopg2 import sql
from psycopg2.extras import execute_values
import settings as _settings
from logger import log_exec as logger, registrar_auditoria, nova_execucao, correlation_id

_PADRAO_LOTE   = re.compile(r'^(.+)_lote(\d+)_(\d{12})\.csv$')
_PADRAO_AVULSO = re.compile(r'^(.+)_(\d{12})\.csv$')


def _env_path():
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, '..', '.env')


# ──────────────────────────────────────────────────────────────────────────────
# Contexto de conexão
# ──────────────────────────────────────────────────────────────────────────────

@contextmanager
def _conexao(db_config):
    conn = psycopg2.connect(
        host=db_config['host'],
        port=db_config['port'],
        dbname=db_config['dbname'],
        user=db_config['user'],
        password=db_config['password'],
        connect_timeout=10,
    )
    try:
        yield conn
    finally:
        conn.close()


# ──────────────────────────────────────────────────────────────────────────────
# Leitura de arquivos
# ──────────────────────────────────────────────────────────────────────────────

def listar_csvs(pasta):
    if not os.path.exists(pasta):
        raise FileNotFoundError(f"Pasta não encontrada: {pasta}")
    arquivos = sorted(f for f in os.listdir(pasta) if f.endswith('.csv'))
    if not arquivos:
        raise ValueError(f"Nenhum arquivo CSV encontrado em: {pasta}")
    return arquivos


def derivar_nome_tabela(nome_arquivo):
    stem = os.path.splitext(nome_arquivo)[0]
    nome = re.sub(r'_\d{12}$', '', stem)
    if not nome:
        raise ValueError(f"Não foi possível derivar nome da tabela de: {nome_arquivo}")
    return nome


def _classificar_arquivos(arquivos):
    grupos_lote = {}
    avulsos = []
    for arq in arquivos:
        m = _PADRAO_LOTE.match(arq)
        if m:
            tabela, num_lote = m.group(1), int(m.group(2))
            grupos_lote.setdefault(tabela, []).append((num_lote, arq))
        else:
            avulsos.append(arq)
    for tabela in grupos_lote:
        grupos_lote[tabela].sort()
    return grupos_lote, avulsos


def _ler_csv(caminho):
    for encoding in ('utf-8', 'latin-1'):
        try:
            with open(caminho, encoding=encoding, newline='') as f:
                reader = csv.DictReader(f)
                colunas = reader.fieldnames
                registros = list(reader)
            return colunas, registros
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Não foi possível ler o arquivo com UTF-8 ou Latin-1: {caminho}")


# ──────────────────────────────────────────────────────────────────────────────
# Operações no banco — identificadores escapados via psycopg2.sql
# ──────────────────────────────────────────────────────────────────────────────

def _garantir_schema(conn, schema):
    with conn.cursor() as cur:
        cur.execute(
            sql.SQL('CREATE SCHEMA IF NOT EXISTS {}').format(sql.Identifier(schema))
        )
    conn.commit()


def _garantir_tabela(conn, schema, tabela, colunas):
    cols_def = sql.SQL(', ').join(
        sql.SQL('{} TEXT').format(sql.Identifier(col)) for col in colunas
    )
    with conn.cursor() as cur:
        cur.execute(
            sql.SQL('CREATE TABLE IF NOT EXISTS {}.{} ({})').format(
                sql.Identifier(schema), sql.Identifier(tabela), cols_def
            )
        )
    conn.commit()


def _truncar_tabela(conn, schema, tabela):
    with conn.cursor() as cur:
        cur.execute(
            sql.SQL('TRUNCATE TABLE {}.{}').format(
                sql.Identifier(schema), sql.Identifier(tabela)
            )
        )


def _deletar_tabela(conn, schema, tabela):
    """Fallback para DELETE caso TRUNCATE não seja permitido."""
    with conn.cursor() as cur:
        cur.execute(
            sql.SQL('DELETE FROM {}.{}').format(
                sql.Identifier(schema), sql.Identifier(tabela)
            )
        )


def _limpar_tabela(conn, schema, tabela):
    """Tenta TRUNCATE; cai para DELETE se falhar."""
    try:
        _truncar_tabela(conn, schema, tabela)
    except Exception:
        conn.rollback()
        _deletar_tabela(conn, schema, tabela)


def _inserir_registros(conn, schema, tabela, colunas, registros):
    if not registros:
        return
    query = sql.SQL('INSERT INTO {}.{} ({}) VALUES %s').format(
        sql.Identifier(schema),
        sql.Identifier(tabela),
        sql.SQL(', ').join(sql.Identifier(col) for col in colunas),
    ).as_string(conn)
    valores = [tuple(r.get(col, '') for col in colunas) for r in registros]
    with conn.cursor() as cur:
        execute_values(cur, query, valores, page_size=1000)


# ──────────────────────────────────────────────────────────────────────────────
# Carga principal
# ──────────────────────────────────────────────────────────────────────────────

def executar_carga(csv_folder=None, db_config=None, callback_progresso=None):
    _csv_folder = csv_folder or _settings.get('csv_folder') or 'csvs'

    if db_config is None:
        raise ValueError("db_config é obrigatório — selecione um perfil de destino.")

    schema = db_config.get('schema', 'dados')

    run_id = nova_execucao()
    logger.info('=' * 60)
    logger.info(f'ExeCon v0.9 — Iniciando carga de dados [corr={run_id}]')

    try:
        arquivos = listar_csvs(_csv_folder)
    except (FileNotFoundError, ValueError) as e:
        logger.error(str(e))
        return

    logger.info(f'Pasta lida: {_csv_folder} — {len(arquivos)} arquivo(s)')

    try:
        with _conexao(db_config) as conn:
            logger.info(f'Conectado em {db_config["host"]}/{db_config["dbname"]}')

            _garantir_schema(conn, schema)
            logger.info(f'Schema "{schema}" verificado/criado')

            grupos_lote, avulsos = _classificar_arquivos(arquivos)
            total_tabelas = len(grupos_lote) + len(avulsos)
            concluidas = 0
            erros = 0

            # ── Arquivos de lote ──
            for tabela, lotes in grupos_lote.items():
                logger.info(f'Tabela {tabela}: {len(lotes)} lote(s)')
                try:
                    _, primeiro_arq = lotes[0]
                    colunas, _ = _ler_csv(os.path.join(_csv_folder, primeiro_arq))
                    _garantir_tabela(conn, schema, tabela, colunas)
                    _limpar_tabela(conn, schema, tabela)
                    logger.info(f'Dados anteriores removidos: {schema}.{tabela}')

                    total_inserido = 0
                    for num_lote, arq in lotes:
                        colunas, registros = _ler_csv(os.path.join(_csv_folder, arq))
                        _inserir_registros(conn, schema, tabela, colunas, registros)
                        total_inserido += len(registros)
                        logger.info(
                            f'  lote {num_lote:03d}: {len(registros):,} registros '
                            f'({total_inserido:,} acumulados)'
                        )

                    conn.commit()  # commit único por tabela
                    concluidas += 1
                    logger.info(f'Salvo: {schema}.{tabela} — {total_inserido:,} registro(s) total')
                    registrar_auditoria(
                        'LOAD',
                        usuario=getpass.getuser(),
                        destino=db_config.get('nome', db_config.get('host', '?')),
                        schema=schema,
                        tabela=tabela,
                        linhas=total_inserido,
                        corr=correlation_id(),
                    )
                    if callback_progresso:
                        callback_progresso(concluidas, total_tabelas)
                except Exception as e:
                    conn.rollback()
                    logger.error(f'Erro ao carregar lotes de {tabela}: {e}')
                    erros += 1

            # ── Arquivos avulsos ──
            for nome_arquivo in avulsos:
                try:
                    tabela = derivar_nome_tabela(nome_arquivo)
                except ValueError as e:
                    logger.error(str(e))
                    erros += 1
                    continue

                caminho = os.path.join(_csv_folder, nome_arquivo)
                logger.info(f'Lendo arquivo: {nome_arquivo}')
                try:
                    colunas, registros = _ler_csv(caminho)
                    _garantir_tabela(conn, schema, tabela, colunas)
                    _limpar_tabela(conn, schema, tabela)
                    _inserir_registros(conn, schema, tabela, colunas, registros)
                    conn.commit()  # commit único por tabela
                    concluidas += 1
                    logger.info(f'Salvo: {schema}.{tabela} — {len(registros):,} registro(s)')
                    registrar_auditoria(
                        'LOAD',
                        usuario=getpass.getuser(),
                        destino=db_config.get('nome', db_config.get('host', '?')),
                        schema=schema,
                        tabela=tabela,
                        linhas=len(registros),
                        corr=correlation_id(),
                    )
                    if callback_progresso:
                        callback_progresso(concluidas, total_tabelas)
                except Exception as e:
                    conn.rollback()
                    logger.error(f'Erro ao carregar {nome_arquivo}: {e}')
                    erros += 1

    except Exception as e:
        logger.error(f'Falha de conexão com o banco: {e}')
        return

    logger.info('=' * 60)
    logger.info(
        f'Carga finalizada. {concluidas}/{total_tabelas} tabela(s) processada(s), {erros} erro(s).'
    )
