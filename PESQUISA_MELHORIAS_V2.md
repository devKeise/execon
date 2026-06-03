# ExeCon — Pesquisa de Melhorias (v2)

> Pesquisa realizada em 2026-06-03. Foco: segurança, performance e logging para ETL desktop Python.
> Atualizada com buscas web em 2026-06-03 — itens marcados com ✅ foram validados por fontes externas.

---

## Resumo Executivo — Top 10 por ROI

| Prioridade | Ação | Área | Impacto | Esforço |
|-----------|------|------|---------|---------|
| 1 | `SensitiveDataFilter` em todos os handlers de log | Seg + Log | Alto | Baixo |
| 2 | Allowlist de tabelas + `psycopg2.sql.Identifier` | Segurança | Alto | Baixo |
| 3 | Sanitização CSV contra formula injection | Segurança | Alto | Baixo |
| 4 | `execute_values` substituindo `executemany` | Performance | Alto | Baixo |
| 5 | `fast_executemany=True` no pyodbc | Performance | Alto | Baixo |
| 6 | Correlation ID via `ContextVar` | Logging | Alto | Baixo |
| 7 | Log de auditoria separado com hash do CSV | Seg + Log | Médio | Baixo |
| 8 | Identidade do operador no log de auditoria | Logging | Médio | Baixo |
| 9 | Extração paralela com `ThreadPoolExecutor` (1 conn/thread) | Performance | Médio | Médio |
| 10 | Remover fallback plaintext → DPAPI via `win32crypt` | Segurança | Alto | Médio |

---

## Área 1 — Segurança

### Recomendações priorizadas

| # | Item | Impacto | Esforço | Versão sugerida |
|---|------|---------|---------|-----------------|
| S1 | `psycopg2.sql.Identifier` para nomes de tabela/coluna dinâmicos | Alto | Baixo | v1.1 |
| S2 | Allowlist de tabelas antes de qualquer query dinâmica no pyodbc | Alto | Baixo | v1.1 |
| S3 | Sanitizar células CSV: prefixar com `'` valores que iniciam com `= + - @` | Alto | Baixo | v1.1 |
| S4 | `SensitiveDataFilter` com regex para senhas, CPF, CNPJ em todos os handlers | Alto | Baixo | v1.1 |
| S5 | Remover fallback plaintext; usar DPAPI direto via `win32crypt` se keyring falhar | Alto | Médio | v1.2 |
| S6 | Usuários de banco com permissões mínimas (SELECT-only origem, INSERT-only destino) | Alto | Baixo | imediato |
| S7 | Log de auditoria separado com hash SHA-256 do CSV e identidade do operador | Médio | Médio | v1.2 |
| S8 | Validar nomes de objetos de banco contra regex `^[a-zA-Z0-9_]{1,128}$` | Médio | Baixo | v1.1 |

### Achados principais

**SQL Injection**
O risco no contexto ETL não é o clássico "campo de login", mas sim nomes de tabelas construídos
dinamicamente. Placeholders (`?`, `%s`) só funcionam para valores, não para identificadores.
`psycopg2.sql.Identifier` resolve para PostgreSQL. Para pyodbc (SQL Server) a solução é allowlist.

**CSV Injection / Formula Injection ✅ (OWASP confirmado)**
([OWASP CSV Injection](https://owasp.org/www-community/attacks/CSV_Injection), [Cyber Chief](https://www.cyberchief.ai/2024/09/csv-formula-injection-attacks.html)):
Células que começam com `= + - @ \t \r` são interpretadas como fórmulas pelo Excel/LibreOffice/Google Sheets.
Prefixar com `'` (apóstrofo) é a abordagem padrão da indústria — preserva o dado original para o usuário.
Atenção extra: atacante pode inserir separador de campo no meio do valor para iniciar nova célula
com o caractere perigoso na posição 0 — `quoting=csv.QUOTE_ALL` mitiga isso.

**Credenciais**
O fallback `cryptography (Fernet)` atual armazena a chave de criptografia no disco — se a chave
fica em plaintext, o Fernet é apenas ofuscação. Substituir por DPAPI (`win32crypt`) que vincula
a chave ao usuário Windows (sem chave em disco).

**Connection Strings em logs**
Logs de exceção do pyodbc/psycopg2 incluem a connection string completa (com senha) na mensagem
de erro. É o vetor mais comum de leak de credenciais em apps desktop.

### Trechos de código

**S1 — Identificadores dinâmicos seguros no psycopg2:**
```python
from psycopg2 import sql

def extract_table(conn, schema: str, table: str):
    query = sql.SQL("SELECT * FROM {schema}.{table}").format(
        schema=sql.Identifier(schema),
        table=sql.Identifier(table),
    )
    with conn.cursor() as cur:
        cur.execute(query)
        return cur.fetchall()
```

**S2 — Allowlist para pyodbc (SQL Server):**
```python
ALLOWED_TABLES = frozenset({"funcionarios", "cargos", "lotacoes", "contratos"})

def safe_table_name(name: str) -> str:
    if name not in ALLOWED_TABLES:
        raise ValueError(f"Tabela '{name}' não está na allowlist de extração.")
    return f"[{name}]"
```

**S3 — Sanitização CSV contra formula injection:**
```python
FORMULA_PREFIXES = ('=', '+', '-', '@', '\t', '\r')

def sanitize_cell(value: str) -> str:
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value

def write_safe_csv(path, rows, headers):
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f, quoting=csv.QUOTE_ALL)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([sanitize_cell(str(v)) if v is not None else '' for v in row])
```

**S4 — Mascaramento de senhas em logs:**
```python
import logging, re

class SensitiveDataFilter(logging.Filter):
    _PATTERNS = [
        (re.compile(r'(PWD|Password|password)=([^;}\s]+)', re.IGNORECASE), r'\1=***'),
        (re.compile(r'(password=)[^\s&"]+', re.IGNORECASE), r'\1***'),
        (re.compile(r'\b\d{11}\b'), '***CPF***'),
    ]
    def filter(self, record):
        msg = str(record.getMessage())
        for pattern, replacement in self._PATTERNS:
            msg = pattern.sub(replacement, msg)
        record.msg = msg
        record.args = ()
        return True
```

**S5 — DPAPI como fallback superior ao Fernet:**
```python
def dpapi_protect(plaintext: str) -> bytes:
    import win32crypt
    return win32crypt.CryptProtectData(plaintext.encode('utf-8'), "ExeCon", None, None, None, 0)

def dpapi_unprotect(ciphertext: bytes) -> str:
    import win32crypt
    _, data = win32crypt.CryptUnprotectData(ciphertext, None, None, None, 0)
    return data.decode('utf-8')
```

---

## Área 2 — Performance

### Recomendações priorizadas

| # | Item | Impacto | Esforço | Versão sugerida |
|---|------|---------|---------|-----------------|
| P1 | Substituir `executemany` por `execute_values` no psycopg2 | Alto | Baixo | v1.1 |
| P2 | Habilitar `fast_executemany=True` no pyodbc (com fallback de tipos) | Alto | Baixo | v1.1 |
| P3 | Uma conexão por thread — não usar pool para desktop com poucas threads | Alto | — | decisão arquitetural |
| P4 | `ThreadPoolExecutor(max_workers=4)` para extrair tabelas em paralelo | Médio | Médio | v1.2 |
| P5 | Manter CSV intermediário e paginação de 10k — não migrar para stream | Médio | — | decisão arquitetural |
| P6 | Keyset pagination para >100k linhas (evitar OFFSET O(n)) | Médio | Médio | v2.0 |
| P7 | `copy_expert` apenas se >500k linhas sem necessidade de upsert | Baixo | Médio | v2.0 |
| P8 | Migração psycopg2 → psycopg3: produção-ready desde 2021, ~3x mais rápido em leituras | Médio | Médio | v2.0 |
| P9 | Não comprimir CSV em SSD local | Baixo | — | não implementar |

### Achados principais

**execute_values vs copy_expert (benchmarks validados ✅)**

Benchmarks reais ([Confessions of a Data Guy](https://www.confessionsofadataguy.com/performance-testing-postgres-inserts-with-python/), [Naysan Saran](https://naysan.ca/2020/05/09/pandas-to-postgresql-using-psycopg2-bulk-insert-performance-benchmark/)):

| Método | Benchmark real | Observação |
|--------|---------------|------------|
| `execute()` em loop | baseline lento | Nunca usar para bulk |
| `executemany()` | ~5-7x mais rápido | Ainda lento |
| `execute_values()` | ~28s para dataset de teste | Ótimo equilíbrio; suporta ON CONFLICT |
| `copy_expert()` (binário) | ~2.4s para o mesmo dataset | ~10x mais rápido; sem ON CONFLICT |

Conclusão para o ExeCon: `execute_values` é o ponto ideal — volumes atuais (<100k linhas) não
justificam a complexidade do COPY. Para >500k linhas sem upsert, migrar para `copy_expert`.
Pipeline que levava 4 minutos com `pandas.to_sql()` caiu para 18 segundos com COPY em produção.

**fast_executemany (pyodbc) — limitações validadas ✅**
([Jon Morisi SQL Blog](http://jonmorisissqlblog.blogspot.com/2021/05/python-pyodbc-and-batch-inserts-to-sql.html), [GitHub pyodbc Wiki](https://github.com/mkleehammer/pyodbc/wiki/Features-beyond-the-DB-API)):
- **Somente Microsoft ODBC Driver for SQL Server** — FreeTDS pode **crashar o Python**
- **Tamanho de batch ideal: ~400 linhas** — acima de ~450 linhas pode ter instabilidades
- Quebra com **tabelas temporárias locais** (`#temp`) — usar globais (`##temp`) ou evitar
- Erros de conversão de tipo `varchar → numeric` são comuns — validar tipos antes
- **Não funciona com autocommit=True** — garantir que está desligado

**Connection pooling em desktop**
1 conexão por thread é mais simples e mais seguro do que pool para 1-4 threads ETL.

**Extração paralela**
pyodbc e psycopg2: conexões não são thread-safe — cada thread cria a sua. `ThreadPoolExecutor`
com `max_workers=min(n_tabelas, 4)` elimina o bottleneck de I/O em LAN.

### Trechos de código

**P1 — execute_values para bulk INSERT:**
```python
from psycopg2.extras import execute_values

def load_to_postgres(conn, table, columns, rows):
    col_str = ', '.join(f'"{c}"' for c in columns)
    query = f'INSERT INTO "{table}" ({col_str}) VALUES %s ON CONFLICT DO NOTHING'
    with conn.cursor() as cur:
        execute_values(cur, query, rows, page_size=1000)
    conn.commit()
```

**P2 — fast_executemany com fallback:**
```python
def load_to_sqlserver(conn, table, columns, rows):
    cursor = conn.cursor()
    cursor.fast_executemany = True
    placeholders = ', '.join(['?'] * len(columns))
    col_str = ', '.join(f'[{c}]' for c in columns)
    query = f"INSERT INTO [dbo].[{table}] ({col_str}) VALUES ({placeholders})"
    try:
        cursor.executemany(query, rows)
        conn.commit()
    except Exception:
        conn.rollback()
        cursor.fast_executemany = False
        cursor.executemany(query, rows)
        conn.commit()
```

**P4 — Extração paralela thread-safe:**
```python
from concurrent.futures import ThreadPoolExecutor, as_completed

def extract_all_parallel(conn_str, output_dir, tables):
    def extract_one(table):
        conn = pyodbc.connect(conn_str)  # conexão exclusiva por thread
        try:
            # ... extrai e salva CSV ...
            return {"table": table, "rows": row_count, "error": None}
        except Exception as e:
            return {"table": table, "rows": 0, "error": str(e)}
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=min(len(tables), 4)) as executor:
        futures = {executor.submit(extract_one, t): t for t in tables}
        return [f.result() for f in as_completed(futures)]
```

---

## Área 3 — Logging

### Recomendações priorizadas

| # | Item | Impacto | Esforço | Versão sugerida |
|---|------|---------|---------|-----------------|
| L1 | Correlation ID via `contextvars.ContextVar` | Alto | Baixo | v1.1 |
| L2 | Separar `execon.operacao` e `execon.auditoria` (arquivos distintos) | Alto | Baixo | v1.1 |
| L3 | `SensitiveDataFilter` em todos os handlers (ver S4) | Alto | Baixo | v1.1 |
| L4 | Hash SHA-256 do CSV no log de auditoria | Médio | Baixo | v1.1 |
| L5 | Identidade do operador (`getpass.getuser()`) no início de cada pipeline | Médio | Baixo | v1.1 |
| L6 | Notificação Windows (winotify/ctypes) em erros críticos | Médio | Baixo | v1.2 |
| L7 | `structlog` com renderizador condicional (human em dev, JSON no .exe) | Médio | Médio | v1.2 |
| L8 | Log de auditoria append-only, sem deleção automática (≠ operação com 30 dias) | Médio | Baixo | v1.1 |

### Achados principais

**Structured logging**
`structlog` é valioso quando logs são consumidos por ferramentas externas (Splunk, Loki).
Para app desktop standalone com logs lidos por humanos, JSON puro prejudica legibilidade.
Ponto médio: `structlog` com `ConsoleRenderer` em desenvolvimento, `JSONRenderer` no `.exe`.

**O que registrar em cada etapa**

| Etapa | O que registrar |
|-------|----------------|
| Extract start | correlation_id, tabela, filtros, timestamp |
| Extract end | linhas extraídas, duração, caminho CSV, hash SHA-256 |
| Load start | tabela destino, modo (INSERT/UPSERT/TRUNCATE+INSERT) |
| Load end | linhas inseridas, linhas ignoradas (ON CONFLICT), duração |
| Erro | tipo, mensagem mascarada, stack trace, correlation_id |

**Log operação vs auditoria**
- **Operação**: diagnóstico técnico — rotação diária, 30 dias de retenção
- **Auditoria**: quem acessou quais dados — append-only, **nunca deletar automaticamente**

### Trechos de código

**L1 — Correlation ID:**
```python
from contextvars import ContextVar
import uuid, logging

_correlation_id: ContextVar[str] = ContextVar('correlation_id', default='-')

class CorrelationIdFilter(logging.Filter):
    def filter(self, record):
        record.correlation_id = _correlation_id.get()
        return True

def new_pipeline_run() -> str:
    run_id = str(uuid.uuid4())[:8]
    _correlation_id.set(run_id)
    return run_id

LOG_FORMAT = '%(asctime)s [%(correlation_id)s] %(levelname)-8s %(name)s — %(message)s'
```

**L2 — Separação operação / auditoria:**
```python
import logging.handlers, hashlib, getpass
from datetime import datetime, timezone

def setup_logging(log_dir):
    # Operação: rotação diária, 30 dias
    op = logging.getLogger('execon.operacao')
    h = logging.handlers.TimedRotatingFileHandler(
        log_dir / 'operacao.log', when='midnight', backupCount=30, encoding='utf-8')
    h.setFormatter(logging.Formatter(LOG_FORMAT))
    h.addFilter(CorrelationIdFilter())
    h.addFilter(SensitiveDataFilter())
    op.addHandler(h)

    # Auditoria: append-only, sem rotação automática
    audit = logging.getLogger('execon.auditoria')
    ah = logging.FileHandler(log_dir / 'auditoria.log', mode='a', encoding='utf-8')
    ah.setFormatter(logging.Formatter('%(asctime)s\t%(message)s'))
    audit.addHandler(ah)
    audit.propagate = False
    return op, audit

def audit_extract(audit_logger, table, csv_path, row_count):
    sha = hashlib.sha256(open(csv_path, 'rb').read()).hexdigest()[:16]
    audit_logger.info(
        f"EXTRACT\tuser={getpass.getuser()}\ttable={table}\trows={row_count}"
        f"\tcorr={_correlation_id.get()}\tsha256={sha}"
    )
```

**L6 — Notificação Windows sem dependência extra:**
```python
import ctypes, threading

def notify_windows(title, message, error=False):
    def _show():
        flags = 0x10 if error else 0x40  # MB_ICONERROR | MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(0, message, title, flags)
    threading.Thread(target=_show, daemon=True).start()
```
