import csv
import getpass
import json
import os
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from connectors import obter_conector
import settings as _settings
from logger import log_exec as logger, registrar_auditoria, nova_execucao, sha256_arquivo, correlation_id

_ESTADO_ARQUIVO = Path.home() / '.execon' / 'estado_extracao.json'
TAMANHO_LOTE_PADRAO = 10000


# ──────────────────────────────────────────────────────────────────────────────
# Estado de extração (retomada)
# ──────────────────────────────────────────────────────────────────────────────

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


def tem_extracao_pendente():
    estado = carregar_estado()
    ext = estado.get('extracao_atual', {})
    tabelas = ext.get('tabelas', {})
    return any(v.get('status') != 'concluida' for v in tabelas.values())


def resumo_estado_pendente():
    estado = carregar_estado()
    ext = estado.get('extracao_atual', {})
    tabelas = ext.get('tabelas', {})
    concluidas = sum(1 for v in tabelas.values() if v.get('status') == 'concluida')
    total = len(tabelas)
    perfil = ext.get('perfil', '?')
    schema = ext.get('schema', '?')
    return f"{perfil} / {schema} — {concluidas}/{total} tabelas concluídas"


# ──────────────────────────────────────────────────────────────────────────────
# Exportação principal
# ──────────────────────────────────────────────────────────────────────────────

def exportar_tabelas(perfil_origem, schema, tabelas, pasta_destino=None,
                     tamanho_lote=None, callback=None):
    pasta_destino = pasta_destino or _settings.get('csv_folder') or 'csvs'
    tamanho_lote  = tamanho_lote  or int(_settings.get('tamanho_lote') or TAMANHO_LOTE_PADRAO)
    if not tabelas:
        logger.error("Nenhuma tabela selecionada para exportação.")
        return

    conector = obter_conector(perfil_origem['tipo'])
    estado = carregar_estado()

    # Recupera ou inicia o estado da extração atual
    ext = estado.get('extracao_atual', {})
    if not ext or ext.get('perfil') != perfil_origem['nome'] or ext.get('schema') != schema:
        ext = {
            'perfil':    perfil_origem['nome'],
            'schema':    schema,
            'timestamp': datetime.now().strftime('%Y%m%d%H%M'),
            'tabelas':   {},
        }
    timestamp = ext['timestamp']

    run_id = nova_execucao()
    logger.info('=' * 60)
    logger.info(f'ExeCon v0.9 — Iniciando exportação [corr={run_id}]')
    logger.info(f'Origem: {perfil_origem["nome"]} — schema: {schema}')
    logger.info(f'Tabelas: {len(tabelas)} | Lote: {tamanho_lote:,} registros')

    @contextmanager
    def _abrir():
        c = conector.conectar(perfil_origem)
        conector.iniciar_snapshot(c)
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
        for tabela in tabelas:
            est = ext['tabelas'].get(tabela, {})

            if est.get('status') == 'concluida':
                logger.info(f'Ignorando (já concluída): {tabela}')
                if callback:
                    callback(tabela, 'concluida',
                             est.get('lote_atual', 0),
                             est.get('registros_exportados', 0))
                continue

            logger.info(f'Exportando: {schema}.{tabela}')
            try:
                colunas_pk = conector.obter_chave_primaria(conn, schema, tabela)
                tem_pk = bool(colunas_pk)
                coluna_pk = colunas_pk[0] if tem_pk else None

                lote_atual      = est.get('lote_atual', 0)
                ultimo_valor    = est.get('ultimo_valor_pk')
                offset_atual    = est.get('offset_atual', 0)
                total_exportado = est.get('registros_exportados', 0)

                if lote_atual > 0:
                    logger.info(f'Retomando {tabela} a partir do lote {lote_atual + 1}...')

                while True:
                    if tem_pk:
                        colunas, registros = conector.exportar_lote_keyset(
                            conn, schema, tabela, coluna_pk, ultimo_valor, tamanho_lote
                        )
                    else:
                        colunas, registros = conector.exportar_lote_offset(
                            conn, schema, tabela, offset_atual, tamanho_lote
                        )

                    if not registros:
                        break

                    lote_atual += 1
                    nome_arquivo = f'{tabela}_lote{lote_atual:03d}_{timestamp}.csv'
                    caminho = os.path.join(pasta_destino, nome_arquivo)

                    with open(caminho, 'w', encoding='utf-8', newline='') as f:
                        writer = csv.writer(f, quoting=csv.QUOTE_ALL)
                        writer.writerow(colunas)
                        writer.writerows(registros)

                    sha = sha256_arquivo(caminho)
                    total_exportado += len(registros)

                    if tem_pk:
                        pk_idx = colunas.index(coluna_pk)
                        ultimo_valor = registros[-1][pk_idx]
                    else:
                        offset_atual += len(registros)

                    # Checkpoint atômico após cada lote
                    ext['tabelas'][tabela] = {
                        'status':               'em_progresso',
                        'tem_pk':               tem_pk,
                        'coluna_pk':            coluna_pk,
                        'ultimo_valor_pk':      str(ultimo_valor) if ultimo_valor is not None else None,
                        'offset_atual':         offset_atual,
                        'lote_atual':           lote_atual,
                        'registros_exportados': total_exportado,
                    }
                    estado['extracao_atual'] = ext
                    _salvar_estado(estado)

                    logger.info(
                        f'{tabela} — lote {lote_atual:03d}: '
                        f'{len(registros):,} registros ({total_exportado:,} acumulados)'
                    )
                    logger.debug(f'{tabela} — lote {lote_atual:03d}: sha256={sha} arquivo={nome_arquivo}')
                    registrar_auditoria(
                        'EXTRACT',
                        usuario=getpass.getuser(),
                        origem=perfil_origem['nome'],
                        schema=schema,
                        tabela=tabela,
                        lote=lote_atual,
                        linhas=len(registros),
                        arquivo=nome_arquivo,
                        sha256=sha,
                        corr=correlation_id(),
                    )
                    if callback:
                        callback(tabela, 'em_progresso', lote_atual, total_exportado)

                    if len(registros) < tamanho_lote:
                        break  # último lote

                # Marca tabela como concluída
                ext['tabelas'][tabela] = {
                    **ext['tabelas'].get(tabela, {}),
                    'status':               'concluida',
                    'lote_atual':           lote_atual,
                    'registros_exportados': total_exportado,
                }
                estado['extracao_atual'] = ext
                _salvar_estado(estado)

                logger.info(
                    f'Concluída: {tabela} — {lote_atual} lote(s), {total_exportado:,} registro(s)'
                )
                if callback:
                    callback(tabela, 'concluida', lote_atual, total_exportado)

            except Exception as e:
                logger.error(f'Erro ao exportar {tabela}: {e}')
                erros += 1

    finally:
        conn_ctx.__exit__(None, None, None)

    # Limpa estado se tudo concluído sem erros
    if not erros and all(
        v.get('status') == 'concluida'
        for v in ext['tabelas'].values()
    ):
        estado.pop('extracao_atual', None)
        _salvar_estado(estado)

    sucesso = len(tabelas) - erros
    logger.info('=' * 60)
    logger.info(
        f'Exportação finalizada. {sucesso}/{len(tabelas)} tabela(s) exportada(s), {erros} erro(s).'
    )
