import csv
import glob
import json
import logging
import os
import re
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from connectors import obter_conector
import settings as _settings

logger = logging.getLogger('execon')

_ESTADO_ARQUIVO = Path.home() / '.execon' / 'estado_scripts.json'
TAMANHO_LOTE_PADRAO = 10000
TIMEOUT_PADRAO = 300


def ler_metadados_script(caminho):
    timeout = TIMEOUT_PADRAO
    descricao = ''
    try:
        with open(caminho, 'r', encoding='utf-8') as f:
            for linha in f:
                linha = linha.strip()
                if not linha.startswith('--'):
                    break
                m = re.match(r'--\s*TIMEOUT:\s*(\d+)', linha, re.IGNORECASE)
                if m:
                    timeout = int(m.group(1))
                    continue
                m = re.match(r'--\s*DESCRIPTION:\s*(.+)', linha, re.IGNORECASE)
                if m:
                    descricao = m.group(1).strip()
    except OSError:
        pass
    return {'timeout': timeout, 'descricao': descricao}


def listar_scripts(pasta):
    pasta = Path(pasta)
    if not pasta.exists():
        return []
    scripts = []
    for caminho in sorted(pasta.glob('*.sql')):
        meta = ler_metadados_script(caminho)
        scripts.append({
            'nome': caminho.stem,
            'caminho': str(caminho),
            **meta,
        })
    return scripts


def carregar_estado():
    if not _ESTADO_ARQUIVO.exists():
        return {}
    try:
        with open(_ESTADO_ARQUIVO, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _salvar_estado(estado):
    _ESTADO_ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(_ESTADO_ARQUIVO) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(estado, f, indent=2, ensure_ascii=False, default=str)
    os.replace(tmp, str(_ESTADO_ARQUIVO))


def tem_scripts_pendentes():
    estado = carregar_estado()
    scripts = estado.get('scripts', {})
    return any(v.get('status') != 'concluido' for v in scripts.values())


def resumo_scripts_pendentes():
    estado = carregar_estado()
    scripts = estado.get('scripts', {})
    concluidos = sum(1 for v in scripts.values() if v.get('status') == 'concluido')
    total = len(scripts)
    return f"{concluidos}/{total} script(s) concluído(s)"


def _limpar_lotes_orfaos(nome, pasta_destino, timestamp):
    padrao = os.path.join(pasta_destino, f'{nome}_lote*_{timestamp}.csv')
    for arq in glob.glob(padrao):
        try:
            os.remove(arq)
            logger.info(f'Lote órfão removido: {os.path.basename(arq)}')
        except OSError as e:
            logger.warning(f'Não foi possível remover lote órfão {arq}: {e}')


def executar_scripts(perfil_origem, scripts_selecionados, pasta_destino=None,
                     tamanho_lote=None, callback=None):
    pasta_destino = pasta_destino or _settings.get('csv_folder') or 'csvs'
    tamanho_lote = tamanho_lote or int(_settings.get('tamanho_lote') or TAMANHO_LOTE_PADRAO)
    if not scripts_selecionados:
        logger.error('Nenhum script selecionado para execução.')
        return

    conector = obter_conector(perfil_origem['tipo'])
    estado = carregar_estado()
    if 'scripts' not in estado:
        estado['scripts'] = {}

    timestamp = datetime.now().strftime('%Y%m%d%H%M')

    logger.info('=' * 60)
    logger.info('ExeCon — Executando scripts SQL')
    logger.info(f'Origem: {perfil_origem["nome"]} — {perfil_origem["host"]}/{perfil_origem["banco"]}')
    logger.info(f'Scripts: {len(scripts_selecionados)} | Lote: {tamanho_lote:,} registros')

    @contextmanager
    def _abrir():
        c = conector.conectar(perfil_origem)
        try:
            yield c
        finally:
            conector.fechar(c)

    try:
        conn_ctx = _abrir()
        conn = conn_ctx.__enter__()
    except Exception as e:
        logger.error(f'Falha de conexão: {conector.mensagem_erro(e)}')
        return

    logger.info(f'Conectado em {perfil_origem["host"]}/{perfil_origem["banco"]}')
    os.makedirs(pasta_destino, exist_ok=True)
    erros = 0

    try:
        for script in scripts_selecionados:
            nome = script['nome']
            caminho = script['caminho']
            timeout = script.get('timeout', TIMEOUT_PADRAO)

            est = estado['scripts'].get(nome, {})
            if est.get('status') == 'concluido':
                logger.info(f'Ignorando (já concluído): {nome}')
                if callback:
                    callback(nome, 'concluido',
                             est.get('lote_atual', 0),
                             est.get('registros_exportados', 0))
                continue

            # Remove lotes parciais de execução anterior interrompida
            if est.get('status') == 'em_progresso' and est.get('timestamp'):
                _limpar_lotes_orfaos(nome, est.get('pasta_destino', pasta_destino), est['timestamp'])

            logger.info(f'Executando: {nome}.sql (timeout: {timeout}s)')

            try:
                with open(caminho, 'r', encoding='utf-8') as f:
                    sql = f.read()

                if perfil_origem['tipo'] == 'sqlserver':
                    sql = 'SET NOCOUNT ON;\n' + sql

                cursor = conn.cursor()
                if hasattr(cursor, 'timeout'):
                    cursor.timeout = timeout

                cursor.execute(sql)

                # Avança ao primeiro resultset com colunas — stored procedures e
                # scripts com statements informativos retornam resultsets vazios
                # antes do SELECT principal. SET NOCOUNT ON resolve contagem de
                # linhas afetadas, mas não esses casos.
                while cursor.description is None:
                    if not cursor.nextset():
                        break

                if cursor.description is None:
                    logger.warning(f'{nome}: nenhum resultset com dados — nenhum CSV gerado')
                    estado['scripts'][nome] = {
                        'status': 'concluido',
                        'lote_atual': 0,
                        'registros_exportados': 0,
                        'timestamp': timestamp,
                        'pasta_destino': pasta_destino,
                    }
                    _salvar_estado(estado)
                    if callback:
                        callback(nome, 'concluido', 0, 0)
                    continue

                colunas = [d[0] for d in cursor.description]

                lote_atual = 0
                total_exportado = 0

                while True:
                    registros = cursor.fetchmany(tamanho_lote)
                    if not registros:
                        break

                    lote_atual += 1
                    nome_arquivo = f'{nome}_lote{lote_atual:03d}_{timestamp}.csv'
                    caminho_csv = os.path.join(pasta_destino, nome_arquivo)

                    with open(caminho_csv, 'w', encoding='utf-8', newline='') as f:
                        writer = csv.writer(f, quoting=csv.QUOTE_ALL)
                        writer.writerow(colunas)
                        writer.writerows(registros)

                    total_exportado += len(registros)

                    estado['scripts'][nome] = {
                        'status': 'em_progresso',
                        'lote_atual': lote_atual,
                        'registros_exportados': total_exportado,
                        'timestamp': timestamp,
                        'pasta_destino': pasta_destino,
                    }
                    _salvar_estado(estado)

                    logger.info(
                        f'{nome} — lote {lote_atual:03d}: '
                        f'{len(registros):,} registros ({total_exportado:,} acumulados)'
                    )
                    if callback:
                        callback(nome, 'em_progresso', lote_atual, total_exportado)

                estado['scripts'][nome] = {
                    'status': 'concluido',
                    'lote_atual': lote_atual,
                    'registros_exportados': total_exportado,
                    'timestamp': timestamp,
                    'pasta_destino': pasta_destino,
                }
                _salvar_estado(estado)

                logger.info(
                    f'Concluído: {nome} — {lote_atual} lote(s), {total_exportado:,} registro(s)'
                )
                if callback:
                    callback(nome, 'concluido', lote_atual, total_exportado)

            except Exception as e:
                logger.error(f'Erro ao executar {nome}: {e}')
                erros += 1

    finally:
        conn_ctx.__exit__(None, None, None)

    if not erros and all(v.get('status') == 'concluido' for v in estado['scripts'].values()):
        estado.pop('scripts', None)
        _salvar_estado(estado)

    sucesso = len(scripts_selecionados) - erros
    logger.info('=' * 60)
    logger.info(
        f'Execução finalizada. {sucesso}/{len(scripts_selecionados)} '
        f'script(s) executado(s), {erros} erro(s).'
    )
