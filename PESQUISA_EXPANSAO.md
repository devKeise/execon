# ExeCon — Pesquisa Expandida: Técnicas de Outras Linguagens e Ecossistemas

> Pesquisa realizada em 2026-06-03 via busca web.
> Foco: o que outras linguagens (Rust, .NET, Java) e ecossistemas fazem que Python ainda não usa neste projeto.

---

## Sumário de Descobertas

| # | Descoberta | Origem | Impacto | Esforço | Versão |
|---|-----------|--------|---------|---------|--------|
| 1 | **mssql-python + bulkcopy()** — 8x mais rápido que pyodbc para SQL Server | .NET/Microsoft | Alto | Baixo | v1.1 |
| 2 | **pgcopy / cpgcopy** — COPY binário PostgreSQL via Python puro | Protocolo PG | Alto | Baixo | v1.1 |
| 3 | **DuckDB embutido** — lê CSV diretamente, escreve no PostgreSQL | SQLite-for-analytics | Alto | Médio | v1.2 |
| 4 | **Polars** — leitura e transformação de CSV 3-10x mais rápida que stdlib | Rust via PyO3 | Médio | Médio | v1.2 |
| 5 | **Hash chaining no log de auditoria** — resistência à adulteração | Compliance/SaaS | Médio | Baixo | v1.1 |
| 6 | **Apache Arrow Flight** — protocolo de transferência 10-30x mais rápido que ODBC | Big Data | Baixo | Alto | v3.0+ |

---

## 1. mssql-python + bulkcopy() — a maior descoberta para o SQL Server

### O que é

A **Microsoft lançou um novo driver Python nativo para SQL Server** (`mssql-python`, v1.4+) que
inclui um método `bulkcopy()` implementado em Rust (via `mssql-py-core`). Ele usa o protocolo
TDS bulk load nativo — o mesmo que o `SqlBulkCopy` do .NET e o `bcp.exe` usam há anos.

### Benchmarks (Microsoft Dev Blog, 2025)

| Método | Linhas/segundo |
|--------|---------------|
| pyodbc `executemany()` sem fast_executemany | ~5.000 |
| pyodbc `fast_executemany=True` | ~50.000 |
| **mssql-python `bulkcopy()`** | **~390.000** |

**8x mais rápido que pyodbc fast_executemany. 78x mais rápido que executemany padrão.**

### Por que é relevante para o ExeCon

O ExeCon planeja usar SQL Server como **destino** (Importação). Com pyodbc, mesmo com
`fast_executemany`, o limite é ~50k linhas/segundo. O `bulkcopy()` usa o protocolo nativo
sem overhead de ODBC, chegando a 390k linhas/segundo — sem precisar do driver ODBC instalado.

### Limitações conhecidas

- `cursor.execute()` com ~2000 parâmetros é ~14x mais lento que pyodbc (issue aberta)
- Ainda não tem paridade completa com pyodbc para todas as operações CRUD
- Ideal para carga em massa; para queries simples, pyodbc ainda pode ser mais rápido

### Como usar

```python
pip install mssql-python
```

```python
import mssql

conn = mssql.connect(server='srv', database='db', user='u', password='s')
cursor = conn.cursor()

# bulk copy: ~390k linhas/segundo
cursor.bulkcopy(
    table='dbo.tab_funcionarios',
    data=rows,           # lista de tuplas
    columns=col_names,   # lista de nomes de colunas
)
conn.commit()
```

### Decisão de design para o ExeCon

```
SQL Server destino:
  - Volume < 50k linhas  → pyodbc fast_executemany (já implementado, funciona)
  - Volume > 50k linhas  → mssql-python bulkcopy()
  - Sem ODBC Driver instalado → mssql-python (não precisa de ODBC)
```

---

## 2. pgcopy / cpgcopy — COPY binário para PostgreSQL

### O que é

`pgcopy` (e sua versão Cython `cpgcopy`) são bibliotecas Python que usam o **protocolo COPY
binário do PostgreSQL** diretamente, sem passar por string CSV ou SQL INSERT.

- `pgcopy`: última release novembro 2025, Python 3.9–3.14
- `cpgcopy`: ~2x mais rápido que pgcopy (implementação Cython)

### Quando usar no ExeCon

O `execute_values` do psycopg2 já é excelente para os volumes atuais (<100k linhas).
`pgcopy` compensa quando:
- Volume passa de 500k linhas por carga
- Não há necessidade de `ON CONFLICT` (upsert)
- Tipos de dados são simples (sem JSON, arrays complexos)

### Comparativo

| Método | Velocidade | ON CONFLICT | Tipos complexos |
|--------|-----------|-------------|----------------|
| `execute_values` (psycopg2) | ★★★★ | Sim | Sim |
| `copy_expert` texto (psycopg2) | ★★★★★ | Não | Limitado |
| `pgcopy` binário | ★★★★★+ | Não | Sim (via adaptadores) |
| `cpgcopy` binário Cython | ★★★★★++ | Não | Sim |

### Como usar

```python
pip install pgcopy
```

```python
from pgcopy import CopyManager
import psycopg2

conn = psycopg2.connect(...)
columns = ('id', 'nome', 'data_admissao', 'ativo')
mgr = CopyManager(conn, 'dados.tab_funcionarios', columns)
mgr.copy(rows)  # rows: lista de tuplas com tipos Python nativos
conn.commit()
```

---

## 3. DuckDB embutido — o "SQLite para analytics" que lê CSV nativo

### O que é

DuckDB é um banco de dados analítico **embutido** (sem servidor, sem instalação, funciona dentro
do processo Python). Pensa nele como "SQLite, mas para análise de dados em vez de transações".

### Por que é interessante para o ExeCon

O fluxo atual do ExeCon é:
```
CSV no disco → loader.py (lê linha a linha com csv stdlib) → psycopg2 INSERT
```

Com DuckDB, pode virar:
```
CSV no disco → DuckDB SQL direto → PostgreSQL (via extensão postgres_scanner)
```

DuckDB consegue:
- **Ler CSV diretamente com SQL**: `SELECT * FROM 'csvs/tab_10_funcionarios_*.csv'`
- **Inferir tipos automaticamente** (sem tudo como TEXT)
- **Agregar múltiplos arquivos de lote com glob**: `*.csv`
- **Escrever direto no PostgreSQL** via `postgres_scanner` sem psycopg2

### Benchmarks (2025)

| Operação | pandas/csv stdlib | DuckDB |
|----------|-----------------|--------|
| Ler 1M linhas CSV | baseline | 3-10x mais rápido |
| Aggregation query em CSV | baseline | 10-100x mais rápido |
| Consumo de memória | alto | 30-60% menor (streaming) |

### Caso de uso concreto para ExeCon

```python
import duckdb

conn = duckdb.connect()

# Lê todos os lotes de uma tabela de uma vez (glob)
conn.execute("""
    INSTALL postgres;
    LOAD postgres;
    
    -- Lê todos os CSVs de lote e insere direto no PostgreSQL
    COPY (
        SELECT * FROM read_csv_auto('csvs/tab_10_agente_publico_*.csv')
    )
    TO 'postgres://postgres:senha@204.216.184.244/sfinge' (SCHEMA 'dados', TABLE 'tab_10_agente_publico');
""")
```

### Decisão de design

Para **v1.2+**, vale explorar DuckDB como substituto do `loader.py` para a aba Carga:
- Simplifica muito o código (glob nativo, inferência de tipos)
- Mais rápido para volumes maiores
- Mantém CSV como intermediário (sem mudar a arquitetura)
- Risco: extensão `postgres_scanner` ainda em maturação para todos os cenários de tipo

---

## 4. Polars — leitura de CSV em Rust via Python

### O que é

Polars é um DataFrame engine escrito em Rust, exposto para Python via PyO3. Para o ExeCon,
o interesse é principalmente na **leitura e processamento de CSV**, que hoje usa `csv` stdlib.

### Quando faz diferença no ExeCon

Para os volumes atuais (<10k linhas por arquivo), a diferença é imperceptível.
Para lotes futuros de 100k+ linhas:

| Operação | csv stdlib | Polars |
|----------|-----------|--------|
| Ler 100k linhas CSV | baseline | 3-10x mais rápido |
| Inferência de tipos | manual | automática |
| Memória | alta (tudo em lista) | baixa (streaming + lazy) |
| Filtros/transformações | Python loops | Rust vetorizado |

### Pattern para ETL com Polars

```python
import polars as pl

# Lê todos os lotes de uma vez com lazy evaluation
df = (
    pl.scan_csv('csvs/tab_10_agente_publico_*.csv')
    .with_columns([
        pl.col('data_admissao').str.to_date('%Y-%m-%d'),
        pl.col('cd_orgao').cast(pl.Int32),
    ])
    .collect()
)

# Converte para lista de tuplas para psycopg2
rows = df.rows()
```

### Decisão de design

Polars resolve um problema que o ExeCon **ainda não tem** (volumes pequenos).
Candidato para v2.0+ se os volumes crescerem.

---

## 5. Hash chaining no log de auditoria

### O que é e de onde vem

Técnica usada em sistemas financeiros, SaaS de compliance e blockchains. Cada entrada do
log de auditoria contém o **hash SHA-256 da entrada anterior**, formando uma cadeia. Qualquer
adulteração de uma entrada quebra todas as seguintes.

### Implementação mínima para o ExeCon

```python
import hashlib, json
from datetime import datetime, timezone

_ultimo_hash = '0' * 64  # hash genesis

def audit_entry(logger, evento: str, dados: dict):
    global _ultimo_hash
    
    entry = {
        'ts':        datetime.now(timezone.utc).isoformat(),
        'evento':    evento,
        'dados':     dados,
        'prev_hash': _ultimo_hash,
    }
    entry_str = json.dumps(entry, sort_keys=True, ensure_ascii=False)
    entry_hash = hashlib.sha256(entry_str.encode()).hexdigest()
    entry['hash'] = entry_hash
    _ultimo_hash = entry_hash
    
    logger.info(json.dumps(entry, ensure_ascii=False))

# Verificação de integridade da cadeia
def verificar_auditoria(caminho_log: str) -> bool:
    entries = [json.loads(l) for l in open(caminho_log) if l.strip()]
    prev = '0' * 64
    for e in entries:
        entry_sem_hash = {k: v for k, v in e.items() if k != 'hash'}
        calculado = hashlib.sha256(
            json.dumps(entry_sem_hash, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        if calculado != e['hash'] or e['prev_hash'] != prev:
            return False
        prev = e['hash']
    return True
```

### Valor para o ExeCon

O TJMS lida com dados de servidores públicos. Um log de auditoria verificável (resistente à
adulteração) tem valor real em auditorias internas e possível exigência futura de conformidade.
Esforço: baixo. Impacto em conformidade: alto.

---

## 6. Apache Arrow Flight — para volumes futuros muito grandes

### O que é

Protocolo de transferência de dados em colunas sobre gRPC, com memória zero-copy.
Comparado ao ODBC:

| Métrica | ODBC | Arrow Flight |
|---------|------|-------------|
| Formato | linha a linha | colunar (batch) |
| Serialização | texto/binário row | Arrow IPC (zero-copy) |
| Throughput (Dremio) | baseline | 20-30x mais rápido |
| Memória | alta | 80% menor |

### Por que NÃO implementar agora

- Requer que o banco de origem suporte Arrow Flight SQL (PostgreSQL não suporta nativamente;
  SQL Server também não)
- Adiciona dependência pesada (`pyarrow`, driver específico)
- Ganho real só em volumes >1M linhas com múltiplos leitores paralelos

### Relevância futura

Se o TJ migrar para um banco que suporte Arrow Flight (Apache Doris, Dremio, ClickHouse),
o ExeCon poderia substituir pyodbc/psycopg2 por um único conector Arrow Flight e ter
performance de Big Data em hardware modesto.

---

## Mapa de implementação sugerido

```
v1.1 (curto prazo — baixo esforço, alto impacto):
  ✓ mssql-python bulkcopy() para SQL Server como destino
  ✓ execute_values para PostgreSQL como destino (já na pesquisa v2)
  ✓ Hash chaining no log de auditoria

v1.2 (médio prazo):
  ✓ DuckDB para leitura de CSV → carga PostgreSQL (substitui loader.py)
  ✓ Extração paralela com ThreadPoolExecutor

v2.0 (longo prazo, se volumes crescerem):
  ✓ Polars para processamento de CSV >100k linhas
  ✓ pgcopy/cpgcopy para PostgreSQL >500k linhas
  ✓ Avaliar psycopg3

v3.0+ (se infraestrutura suportar):
  ✓ Apache Arrow Flight se bancos de origem migrarem para suporte nativo
```

---

## Referências

- [mssql-python 1.4: Bulk Copy chega ao Python — Microsoft Community Hub](https://techcommunity.microsoft.com/blog/sqlserver/mssql-python-1-4-bulk-copy-arrives---load-millions-of-rows-at-native-speed/4503171)
- [mssql-python vs pyodbc: Benchmark — Microsoft Dev Blog](https://devblogs.microsoft.com/python/mssql-python-vs-pyodbc-benchmarking-sql-server-performance/)
- [pgcopy — PyPI (release nov/2025)](https://pypi.org/project/pgcopy/)
- [cpgcopy — GitHub](https://github.com/altaurog/cpgcopy)
- [PostgreSQL COPY binary protocol — psycopg3 docs](https://www.psycopg.org/psycopg3/docs/basic/copy.html)
- [DuckDB vs SQLite vs PostgreSQL 2026 — AI2SQL](https://builder.ai2sql.io/blog/duckdb-vs-sqlite-vs-postgresql)
- [Embedded Databases 2026: DuckDB, SQLite, Polars — Kestra](https://kestra.io/blogs/embedded-databases)
- [Polars vs Pandas para ETL — DEV Community](https://dev.to/narayan_f8f2c91c99dfd33e6/polars-vs-pandas-why-your-next-etl-pipeline-should-run-on-rust-part-15-536o)
- [Apache Arrow Flight 10x mais rápido — Apache Doris](https://doris.apache.org/blog/arrow-flight-sql-in-apache-doris-for-10x-faster-data-transfer/)
- [Imutable Audit Log — Compliance by Design, Mattermost](https://mattermost.com/blog/compliance-by-design-18-tips-to-implement-tamper-proof-audit-logs/)
- [Rust ETL Pipeline guide — Medium](https://medium.com/@metin_63020/rust-a-practical-guide-to-building-an-etl-pipeline-179691ba5a83)
- [Python at 10x: Polars, PyO3 — Medium](https://medium.com/@bhagyarana80/python-at-10-polars-pyo3-and-the-death-of-the-slow-path-6a3b28741621)
