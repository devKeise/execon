import csv
import logging
import os
import re

import psycopg2
from dotenv import load_dotenv

logger = logging.getLogger('execon')

# Padrão de arquivo de lote: <tabela>_lote<NNN>_<timestamp>.csv
_PADRAO_LOTE = re.compile(r'^(.+)_lote(\d+)_(\d{12})\.csv$')
# Padrão de arquivo avulso: <tabela>_<timestamp>.csv
_PADRAO_AVULSO = re.compile(r'^(.+)_(\d{12})\.csv$')


def _env_path():
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, '..', '.env')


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
    """
    Separa arquivos de lote dos avulsos.
    Retorna:
      grupos_lote: dict {tabela: [(num_lote, arquivo), ...]} ordenado por lote
      avulsos:     list de nomes de arquivo sem número de lote
    """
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


def _garantir_schema(conn, schema):
    with conn.cursor() as cur:
        cur.execute(f'CREATE SCHEMA IF NOT EXISTS {schema}')
    conn.commit()


def _garantir_tabela(conn, schema, tabela, colunas):
    cols_def = ', '.join(f'"{col}" TEXT' for col in colunas)
    with conn.cursor() as cur:
        cur.execute(f'CREATE TABLE IF NOT EXISTS {schema}."{tabela}" ({cols_def})')
    conn.commit()


def _inserir_registros(conn, schema, tabela, colunas, registros):
    cols_quoted = ', '.join(f'"{col}"' for col in colunas)
    placeholders = ', '.join(['%s'] * len(colunas))
    with conn.cursor() as cur:
        if registros:
            valores = [tuple(r.get(col, '') for col in colunas) for r in registros]
            cur.executemany(
                f'INSERT INTO {schema}."{tabela}" ({cols_quoted}) VALUES ({placeholders})',
                valores
            )
    conn.commit()


def _deletar_tabela(conn, schema, tabela):
    with conn.cursor() as cur:
        cur.execute(f'DELETE FROM {schema}."{tabela}"')
    conn.commit()


def executar_carga(csv_folder=None, db_config=None):
    load_dotenv(override=True)
    _csv_folder = csv_folder or os.getenv('CSV_FOLDER', 'csvs')

    if db_config is None:
        db_config = {
            'host':     os.getenv('DB_HOST'),
            'port':     int(os.getenv('DB_PORT', 5432)),
            'dbname':   os.getenv('DB_NAME'),
            'user':     os.getenv('DB_USER'),
            'password': os.getenv('DB_PASSWORD'),
            'schema':   os.getenv('DB_SCHEMA', 'dados'),
        }

    schema = db_config.get('schema', 'dados')

    logger.info('=' * 60)
    logger.info('ExeCon — Iniciando carga de dados')

    try:
        arquivos = listar_csvs(_csv_folder)
    except (FileNotFoundError, ValueError) as e:
        logger.error(str(e))
        return

    logger.info(f'Pasta lida: {_csv_folder} — {len(arquivos)} arquivo(s)')

    try:
        conn = psycopg2.connect(
            host=db_config['host'], port=db_config['port'],
            dbname=db_config['dbname'], user=db_config['user'],
            password=db_config['password'], connect_timeout=10,
        )
    except Exception as e:
        logger.error(f'Falha de conexão com o banco: {e}')
        return

    logger.info(f'Conectado em {db_config["host"]}/{db_config["dbname"]}')

    erros = 0
    try:
        _garantir_schema(conn, schema)
        logger.info(f'Schema "{schema}" verificado/criado')

        grupos_lote, avulsos = _classificar_arquivos(arquivos)

        # ── Arquivos de lote: DELETE uma vez por tabela, INSERT todos os lotes ──
        for tabela, lotes in grupos_lote.items():
            logger.info(f'Tabela {tabela}: {len(lotes)} lote(s) encontrado(s)')
            try:
                # Descobre colunas no primeiro lote
                _, primeiro_arq = lotes[0]
                colunas, _ = _ler_csv(os.path.join(_csv_folder, primeiro_arq))
                _garantir_tabela(conn, schema, tabela, colunas)
                _deletar_tabela(conn, schema, tabela)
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

                logger.info(f'Salvo: {schema}.{tabela} — {total_inserido:,} registro(s) total')
            except Exception as e:
                logger.error(f'Erro ao carregar lotes de {tabela}: {e}')
                conn.rollback()
                erros += 1

        # ── Arquivos avulsos: comportamento original ──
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
                logger.info(f'Verificando tabela no destino: {schema}.{tabela}')
                _garantir_tabela(conn, schema, tabela, colunas)
                _deletar_tabela(conn, schema, tabela)
                _inserir_registros(conn, schema, tabela, colunas, registros)
                logger.info(f'Salvo: {schema}.{tabela} — {len(registros):,} registro(s)')
            except Exception as e:
                logger.error(f'Erro ao carregar {nome_arquivo}: {e}')
                conn.rollback()
                erros += 1

    finally:
        conn.close()

    total_tabelas = len(grupos_lote) + len(avulsos)
    sucesso = total_tabelas - erros
    logger.info('=' * 60)
    logger.info(f'Carga finalizada. {sucesso}/{total_tabelas} tabela(s) processada(s), {erros} erro(s).')
