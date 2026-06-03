#!/usr/bin/env python3
"""
agente_testes.py — Agente de testes inteligente do ExeCon.

Executa pytest, analisa falhas automaticamente e sugere correções usando Claude.

Uso:
    python scripts/agente_testes.py                  # unitários + smoke (padrão)
    python scripts/agente_testes.py -m smoke         # só smoke tests
    python scripts/agente_testes.py -m threading     # só threading
    python scripts/agente_testes.py --full           # inclui integração (requer banco)
    python scripts/agente_testes.py --no-ai          # sem API, só mostra falhas formatadas
    python scripts/agente_testes.py --watch          # re-executa ao detectar mudança em src/

Variável de ambiente necessária para análise com IA:
    ANTHROPIC_API_KEY=sk-ant-...
"""

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# ──────────────────────────────────────────────────────────────────────────────
# Paths
# ──────────────────────────────────────────────────────────────────────────────

_ROOT  = Path(__file__).parent.parent
_SRC   = _ROOT / 'src'
_TESTS = _ROOT / 'tests'

# ──────────────────────────────────────────────────────────────────────────────
# Cores ANSI (desabilitado no Windows sem ANSICON/WT)
# ──────────────────────────────────────────────────────────────────────────────

def _suporta_cor():
    if os.environ.get('NO_COLOR'):
        return False
    if os.name == 'nt':
        return bool(os.environ.get('WT_SESSION') or os.environ.get('ANSICON'))
    return True

_COR = _suporta_cor()

def _c(codigo, texto):
    return f'\033[{codigo}m{texto}\033[0m' if _COR else texto

def verde(t):   return _c('92', t)
def vermelho(t): return _c('91', t)
def amarelo(t): return _c('93', t)
def azul(t):    return _c('94', t)
def cinza(t):   return _c('90', t)
def negrito(t): return _c('1', t)
def ciano(t):   return _c('96', t)


# ──────────────────────────────────────────────────────────────────────────────
# Execução do pytest
# ──────────────────────────────────────────────────────────────────────────────

def executar_pytest(marcadores=None, full=False):
    """
    Roda pytest e retorna (returncode, output_completo).
    """
    cmd = [
        sys.executable, '-m', 'pytest',
        '--tb=short', '-v', '--no-header', '-q',
    ]
    if marcadores:
        cmd += ['-m', marcadores]
    elif not full:
        cmd += ['-m', 'not integracao']

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=str(_ROOT),
    )
    return result.returncode, result.stdout + result.stderr


# ──────────────────────────────────────────────────────────────────────────────
# Parser de saída do pytest
# ──────────────────────────────────────────────────────────────────────────────

def parse_resultado(output):
    """
    Extrai do output do pytest:
        - passados, falhos, ignorados, erros
        - lista de falhas com nome + traceback completo

    Retorna dict com as informações.
    """
    # Contagens: "5 passed, 2 failed, 1 skipped"
    resumo_match = re.search(
        r'(\d+) passed|(\d+) failed|(\d+) skipped|(\d+) error',
        output
    )
    passados  = len(re.findall(r'(\d+) passed', output))
    falhos    = sum(int(x) for x in re.findall(r'(\d+) failed', output))
    ignorados = sum(int(x) for x in re.findall(r'(\d+) skipped', output))
    erros     = sum(int(x) for x in re.findall(r'(\d+) error', output))
    # Números reais
    m = re.search(r'(\d+) passed', output)
    n_passados = int(m.group(1)) if m else 0
    m = re.search(r'(\d+) failed', output)
    n_falhos = int(m.group(1)) if m else 0
    m = re.search(r'(\d+) skipped', output)
    n_ignorados = int(m.group(1)) if m else 0

    # Blocos de falha: cada bloco começa com "___ NomeTeste ___"
    falhas = []
    blocos = re.split(r'_{5,}', output)
    for i, bloco in enumerate(blocos):
        # Cabeçalho do bloco: "_ NomeTeste _" após split
        nome_match = re.match(r'\s*(.+?)\s*_*\s*\n', bloco)
        if nome_match and ('FAILED' in output or 'ERROR' in output):
            nome = nome_match.group(1).strip()
            if '::' in nome or nome.startswith('E ') or not nome:
                continue
            falhas.append({
                'nome':      nome,
                'traceback': bloco.strip(),
            })

    # Fallback: extrai por "FAILED tests/..." lines
    if not falhas:
        for linha in output.splitlines():
            if linha.startswith('FAILED ') or linha.startswith('ERROR '):
                partes = linha.split(' ', 1)
                falhas.append({
                    'nome':      partes[1].strip() if len(partes) > 1 else linha,
                    'traceback': linha,
                })

    return {
        'passados':  n_passados,
        'falhos':    n_falhos,
        'ignorados': n_ignorados,
        'falhas':    falhas,
        'output':    output,
    }


# ──────────────────────────────────────────────────────────────────────────────
# Coleta de contexto de código-fonte
# ──────────────────────────────────────────────────────────────────────────────

def coletar_contexto(resultado):
    """
    Para cada falha, lê os trechos relevantes dos arquivos .py mencionados
    no traceback. Retorna dict {caminho: conteúdo}.
    """
    arquivos = {}
    output = resultado['output']

    # Extrai caminhos do traceback (src/*.py e tests/*.py)
    encontrados = re.findall(
        r'((?:src|tests)[/\\][^\s:]+\.py)(?::(\d+))?',
        output
    )
    for caminho_rel, linha_str in encontrados:
        caminho = _ROOT / caminho_rel.replace('\\', '/')
        if not caminho.exists():
            continue
        if str(caminho) in arquivos:
            continue
        conteudo = caminho.read_text(encoding='utf-8', errors='replace')
        # Limita a 200 linhas ao redor da linha do erro (economiza tokens)
        if linha_str:
            ln = int(linha_str)
            linhas = conteudo.splitlines()
            inicio = max(0, ln - 30)
            fim    = min(len(linhas), ln + 30)
            trecho = '\n'.join(
                f'{i+1:4d}  {l}' for i, l in enumerate(linhas[inicio:fim], inicio)
            )
            arquivos[caminho_rel] = trecho
        else:
            # Arquivo sem número de linha: primeiras 100 linhas
            linhas = conteudo.splitlines()[:100]
            arquivos[caminho_rel] = '\n'.join(f'{i+1:4d}  {l}' for i, l in enumerate(linhas))

    return arquivos


# ──────────────────────────────────────────────────────────────────────────────
# Análise com Claude API
# ──────────────────────────────────────────────────────────────────────────────

def _verificar_api_key():
    key = os.environ.get('ANTHROPIC_API_KEY', '')
    if not key or not key.startswith('sk-ant-'):
        return False
    return True


def analisar_com_claude(resultado, contexto):
    """
    Envia as falhas + contexto para Claude e retorna análise formatada.
    Retorna None se API key não disponível ou anthropic não instalado.
    """
    if not _verificar_api_key():
        return None

    try:
        import anthropic
    except ImportError:
        return None

    # Monta prompt com as falhas e o contexto de código
    secao_falhas = resultado['output']
    secao_codigo = ''
    for caminho, trecho in contexto.items():
        secao_codigo += f'\n### {caminho}\n```python\n{trecho}\n```\n'

    prompt = f"""Você é um especialista em testes Python analisando falhas do pytest no projeto ExeCon.

ExeCon é um ETL desktop em Python com CustomTkinter que extrai dados de SQL Server via pyodbc, salva em CSV e carrega no PostgreSQL via psycopg2.

## Output completo do pytest

```
{secao_falhas}
```

## Arquivos de código relevantes
{secao_codigo if secao_codigo else '(nenhum arquivo identificado)'}

## Sua tarefa

Para cada teste com FAILED ou ERROR:
1. **Diagnóstico** — qual é a causa raiz do erro (1-2 frases)
2. **Correção** — mostre o trecho exato a alterar (diff ou bloco de código)
3. **Prevenção** — se aplicável, como evitar essa classe de erro no futuro

Seja direto e técnico. Se a falha for no código de produção (src/), aponte o arquivo e linha. Se for no próprio teste (tests/), indique o que o teste está verificando errado."""

    client = anthropic.Anthropic()
    resposta = client.messages.create(
        model='claude-opus-4-8',
        max_tokens=2048,
        messages=[{'role': 'user', 'content': prompt}],
    )
    return resposta.content[0].text


# ──────────────────────────────────────────────────────────────────────────────
# Impressão formatada
# ──────────────────────────────────────────────────────────────────────────────

_LINHA = '─' * 60

def imprimir_cabecalho():
    print()
    print(negrito(ciano('  ⚙  ExeCon — Agente de Testes')))
    print(cinza(_LINHA))

def imprimir_resumo(resultado, duracao):
    p = resultado['passados']
    f = resultado['falhos']
    i = resultado['ignorados']
    print()
    print(cinza(_LINHA))
    partes = []
    if p: partes.append(verde(f'✔ {p} passaram'))
    if f: partes.append(vermelho(f'✘ {f} falharam'))
    if i: partes.append(cinza(f'⊘ {i} ignorados'))
    print('  ' + '   '.join(partes) + cinza(f'   ({duracao:.1f}s)'))
    print()

def imprimir_falhas_raw(resultado):
    """Imprime as falhas do pytest formatadas (sem IA)."""
    if not resultado['falhos']:
        return
    print(negrito(amarelo('  Falhas detectadas:')))
    print()
    # Extrai blocos de falha do output bruto
    output = resultado['output']
    # Separa a seção "FAILURES" e "ERRORS"
    match = re.search(r'=+ (?:FAILURES|ERRORS) =+\n(.+?)(?:=+ short test summary|$)',
                      output, re.DOTALL)
    if match:
        bloco = match.group(1).strip()
        for linha in bloco.splitlines():
            if re.match(r'_{5,}', linha):
                print(cinza('  ' + _LINHA))
            elif linha.startswith('E '):
                print('  ' + vermelho(linha))
            elif re.match(r'\s*(tests|src)/', linha):
                print('  ' + amarelo(linha))
            else:
                print('  ' + linha)
        print()

def imprimir_analise_ia(analise):
    """Imprime a análise do Claude formatada."""
    print(negrito(ciano('  Análise do Agente:')))
    print(cinza('  ' + _LINHA))
    print()
    for linha in analise.splitlines():
        # Destaca headers markdown
        if linha.startswith('### ') or linha.startswith('## '):
            print('  ' + negrito(azul(linha)))
        elif linha.startswith('**') and linha.endswith('**'):
            print('  ' + negrito(linha))
        elif linha.startswith('```'):
            print('  ' + cinza(linha))
        else:
            print('  ' + linha)
    print()

def imprimir_dica_sem_key():
    print(amarelo('  ⚠  ANTHROPIC_API_KEY não configurada.'))
    print(cinza('     Para análise automática de falhas, exporte a variável:'))
    print(cinza('     export ANTHROPIC_API_KEY=sk-ant-...'))
    print()


# ──────────────────────────────────────────────────────────────────────────────
# Modo watch
# ──────────────────────────────────────────────────────────────────────────────

def _snapshot_mtimes():
    """Retorna dict {arquivo: mtime} para todos os .py em src/ e tests/."""
    snap = {}
    for pasta in (_SRC, _TESTS):
        for arq in pasta.rglob('*.py'):
            try:
                snap[str(arq)] = arq.stat().st_mtime
            except OSError:
                pass
    return snap


def modo_watch(args):
    """Re-executa os testes sempre que um arquivo .py for modificado."""
    print(negrito(ciano('  Modo watch ativo — Ctrl+C para sair')))
    print(cinza('  Monitorando src/ e tests/ ...'))
    print()
    snap_anterior = _snapshot_mtimes()
    executar_ciclo(args)

    try:
        while True:
            time.sleep(1)
            snap_atual = _snapshot_mtimes()
            alterados = [
                k for k in snap_atual
                if snap_atual[k] != snap_anterior.get(k)
            ] + [
                k for k in snap_anterior
                if k not in snap_atual
            ]
            if alterados:
                print(cinza(f'\n  Detectado: {Path(alterados[0]).name} — re-executando...\n'))
                snap_anterior = snap_atual
                executar_ciclo(args)
    except KeyboardInterrupt:
        print(cinza('\n  Watch encerrado.\n'))


# ──────────────────────────────────────────────────────────────────────────────
# Ciclo principal
# ──────────────────────────────────────────────────────────────────────────────

def executar_ciclo(args):
    imprimir_cabecalho()

    marcadores = getattr(args, 'marcador', None)
    full       = getattr(args, 'full', False)
    sem_ia     = getattr(args, 'no_ai', False)

    print(cinza(f'  Executando pytest...'))
    inicio = time.monotonic()
    returncode, output = executar_pytest(marcadores=marcadores, full=full)
    duracao = time.monotonic() - inicio

    resultado = parse_resultado(output)
    imprimir_resumo(resultado, duracao)

    if returncode == 0:
        print(verde('  Todos os testes passaram! ✔'))
        print()
        return 0

    # Há falhas
    imprimir_falhas_raw(resultado)

    if sem_ia:
        return returncode

    # Análise com IA
    if not _verificar_api_key():
        imprimir_dica_sem_key()
        return returncode

    print(cinza('  Consultando Claude para análise...'))
    contexto = coletar_contexto(resultado)
    analise = analisar_com_claude(resultado, contexto)

    if analise:
        print()
        imprimir_analise_ia(analise)
    else:
        print(amarelo('  Não foi possível obter análise da IA.'))
        print()

    return returncode


# ──────────────────────────────────────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description='Agente de testes inteligente do ExeCon.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        '-m', '--marcador',
        metavar='EXPR',
        help='Expressão de marcador pytest (ex: smoke, threading, "not slow")',
    )
    parser.add_argument(
        '--full',
        action='store_true',
        help='Inclui testes de integração (requer banco de dados)',
    )
    parser.add_argument(
        '--no-ai',
        action='store_true',
        dest='no_ai',
        help='Desabilita análise com Claude API',
    )
    parser.add_argument(
        '--watch',
        action='store_true',
        help='Re-executa ao detectar mudança em src/ ou tests/',
    )
    args = parser.parse_args()

    if args.watch:
        modo_watch(args)
        sys.exit(0)

    sys.exit(executar_ciclo(args))


if __name__ == '__main__':
    main()
