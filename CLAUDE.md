# CLAUDE.md — ExeCon

Orientações para o Claude Code ao trabalhar neste repositório.

## O que é o ExeCon

ETL desktop em Python. Extrai tabelas de um banco de origem (SQL Server do TJMS ou PostgreSQL),
salva em CSV localmente e carrega esses CSVs no PostgreSQL de homologação da empresa.
Interface gráfica com CustomTkinter. Empacotado como `.exe` via PyInstaller para Windows.

Responsável: **Keise Santos** (Intellig Tecnologia) — consultora do TJMS.

---

## Versão atual: v0.9

| Versão | O que entrou |
|---|---|
| v0.1 | Carga CSV → PostgreSQL + GUI básica |
| v0.2 | Sistema de perfis de conexão em `profiles.json` |
| v0.3 | Aba Extração: export de tabelas para CSV; camada `connectors/` |
| v0.4 | Paginação em lotes + retomada (`estado_extracao.json`) |
| v0.5 | Configurações no app; senhas via `keyring` / Windows Credential Manager |
| v0.6 | Extração via scripts SQL complexos (`script_runner.py`) |
| v0.7 | `cursor.nextset()` para múltiplos resultsets; CustomTkinter fixado ≥5.3.0; testes |
| v0.8 | Campo "Tipo" no destino (Importação); `_testar_destino` via `obter_conector()`; "Tipo" primeiro nos dois formulários |
| v0.9 | Criptografia PBKDF2 do `profiles.json`; logs em três camadas (execucao/auditoria/debug); correlation ID; modo debug parametrizável |

---

## Estrutura de arquivos

```
ExeCon/
├── CLAUDE.md                   ← este arquivo
├── PROJETO.md                  ← histórico completo de versões + decisões técnicas
├── PESQUISA_MELHORIAS.md       ← pesquisa de melhorias (threading, keyring, psycopg3…)
├── pytest.ini                  ← marcadores: unit, integracao, gui, smoke, threading, slow
├── requirements.txt            ← dependências runtime
├── requirements-dev.txt        ← pytest, pytest-timeout, pytest-mock, anthropic
├── build.bat                   ← gera dist/ExeCon.exe via PyInstaller (rodar no Windows)
├── scripts/
│   └── agente_testes.py        ← agente de testes com Claude API
├── src/
│   ├── main.py                 ← ponto de entrada; inicializa App
│   ├── app.py                  ← GUI completa (CustomTkinter); 4 abas
│   ├── loader.py               ← carrega CSV → PostgreSQL
│   ├── extrator.py             ← exporta tabelas de banco → CSV (paginado)
│   ├── script_runner.py        ← executa .sql e exporta resultado → CSV
│   ├── profiles.py             ← CRUD de perfis de banco (~/.execon/profiles.json)
│   ├── settings.py             ← config geral via platformdirs (sem .env)
│   ├── credentials.py          ← senhas via keyring > cryptography > plaintext
│   ├── logger.py               ← log diário com limpeza automática
│   ├── config.py               ← leitura legacy do .env (mantido para compatibilidade)
│   └── connectors/
│       ├── __init__.py         ← obter_conector(tipo) → instância
│       ├── base.py             ← ConectorBase: interface + mensagem_erro()
│       ├── postgres.py         ← ConectorPostgreSQL (psycopg2)
│       └── sqlserver.py        ← ConectorSQLServer (pyodbc); _PYODBC_OK flag
└── tests/
    ├── conftest.py             ← fixtures + auto-skip de integracao/gui
    ├── test_connectors.py      ← 21 testes: mensagem_erro, factory, PostgreSQL, SQLServer
    ├── test_extrator.py        ← 11 testes: exportar_tabelas com conector mockado
    ├── test_threading.py       ← 16 testes: Queue/sentinel/callback pattern
    ├── test_smoke.py           ← 13 testes: importação de módulos em subprocess
    └── test_execon.py          ← 26 testes legados (loader, logger, derivação de nome)
```

---

## Stack técnica

| Camada | Tecnologia |
|---|---|
| GUI | CustomTkinter ≥5.3.0 (tema escuro, janela 1100×700) |
| Banco origem | SQL Server via `pyodbc` + ODBC Driver 17 |
| Banco destino | PostgreSQL via `psycopg2-binary` |
| Credenciais | `keyring` → `cryptography` → plaintext (fallback) |
| Config | `platformdirs` → AppData/Local/ExeCon (Windows) |
| CSV | stdlib `csv`; colunas todas como TEXT no destino |
| Threading | Thread + `queue.Queue` + sentinel `__DONE__`; widgets só pela main thread via `after()` |
| Empacotamento | PyInstaller `--onefile --windowed` |
| Testes | pytest 7.4+ com marcadores; agente IA em `scripts/agente_testes.py` |

---

## Padrões importantes do código

### Threading (nunca tocar widget de thread worker)
```python
# Worker — só envia para fila
def _worker(self):
    resultado = fazer_etl()
    self._queue.put(resultado)
    self._queue.put('__DONE__')

# Main thread — poll via after()
def _poll_queue(self):
    try:
        msg = self._queue.get_nowait()
        if msg == '__DONE__':
            return
        self._log_widget.insert('end', msg)
    except queue.Empty:
        pass
    self.after(100, self._poll_queue)
```

### Conectores — como adicionar um novo banco
1. Criar `src/connectors/meubanco.py` herdando `ConectorBase`
2. Implementar: `conectar()`, `listar_schemas()`, `listar_tabelas()`, `obter_chave_primaria()`, `exportar_tabela()`, `fechar()`
3. Registrar em `connectors/__init__.py` no dict de `obter_conector()`

### pyodbc no Linux (testes)
`pyodbc` não é importável em Linux sem ODBC system libs. O módulo usa o flag `_PYODBC_OK` para sinalizar disponibilidade. Nos testes, injetar diretamente no módulo:
```python
import connectors.sqlserver as ss_mod
ss_mod.pyodbc = MagicMock()
ss_mod._PYODBC_OK = True
# ... teste ...
```
Não usar `@patch('connectors.sqlserver.pyodbc')` — falha se o atributo não existir.

---

## Como rodar os testes

```bash
cd /workspace/ExeCon

# Tudo exceto integração (padrão; rápido ~11s)
python scripts/agente_testes.py --no-ai

# Só smoke (importações de módulo via subprocess)
python scripts/agente_testes.py -m smoke --no-ai

# Com análise automática de falhas por IA
export ANTHROPIC_API_KEY=sk-ant-...
python scripts/agente_testes.py

# Modo watch — re-executa ao salvar qualquer .py
python scripts/agente_testes.py --watch --no-ai

# pytest direto, com filtro
pytest tests/ -m "not integracao" -v
```

Marcadores disponíveis: `unit`, `integracao`, `gui`, `smoke`, `threading`, `slow`

Testes de integração requerem banco real + `--run-integration`. Testes GUI requerem
display (`$DISPLAY` ou `$WAYLAND_DISPLAY`) ou flag `--run-gui`.

---

## Próximos passos planejados (v0.9+)

### v0.9 — Segurança e Logs (planejada)
Ver detalhes completos em `PLANEJAMENTO_V09.md`.

- **Criptografia DPAPI do `profiles.json`**: hoje o arquivo fica em texto puro. Com DPAPI
  (Windows nativo), o arquivo inteiro é criptografado e vinculado à conta do usuário — sem
  chave em disco. Fallback Fernet melhorado (PBKDF2) para Linux/testes.
- **Sistema de logs em três camadas**:
  - `execucao/` — o que aconteceu: tabelas, linhas, duração, erros. Rotação 30 dias.
  - `auditoria/` — quem acessou o quê e quando, com hash SHA-256 do CSV. Nunca apagar.
  - `debug/` — tudo: queries SQL, timing, stack traces. Ativado via checkbox em Configurações.
- **Correlation ID**: código curto gerado a cada execução do pipeline. Aparece em todas as
  mensagens dos três logs, permitindo filtrar tudo de uma execução específica.
- **SensitiveDataFilter**: filtro automático que mascara senhas e CPFs em todos os logs.

### Backlog (v1.0+)
- **Performance de inserção**: `execute_values` para PostgreSQL (10x mais rápido); `fast_executemany` para SQL Server
- **Backpressure**: `Queue(maxsize=3)` — impede que extrator sobrecarregue memória se loader estiver lento
- **Isolamento de erro por tabela**: falha em 1 tabela não para as demais (hoje para tudo)
- **Extração paralela**: até 4 tabelas simultâneas com `ThreadPoolExecutor`
- **`loader.py` multi-banco**: refatorar para `obter_conector()` em vez de psycopg2 direto
- **Scripts parametrizados (Opção B)**: placeholders `{data_inicio}` nos `.sql` viram campos na GUI
- **Migração psycopg2 → psycopg3**: avaliar quando volumes chegarem a >100k linhas/lote

---

## Onde encontrar mais contexto

- `PROJETO.md` — histórico completo de versões, decisões técnicas, layout da GUI
- `PLANEJAMENTO_V09.md` — plano detalhado para v0.9 (criptografia + logs) + resumo simplificado das pesquisas
- `PESQUISA_MELHORIAS_V2.md` — segurança (S1-S8), performance (P1-P9), logging (L1-L8)
- `PESQUISA_EXPANSAO.md` — ferramentas novas: mssql-python, DuckDB, pgcopy, Polars, Arrow Flight
- `PESQUISA_OUTRAS_LINGUAGENS.md` — padrões de Go, .NET, Java e Rust adaptáveis ao Python
- Código de cada módulo é a fonte de verdade; os documentos explicam o porquê das decisões
