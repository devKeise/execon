# ExeCon — O que outras linguagens fazem que o Python ainda não usa aqui

> Pesquisa realizada em 2026-06-03 via busca web.
> Objetivo: entender padrões de Go, .NET/C#, Java e Rust para ETL desktop
> e identificar o que é adaptável para o ExeCon.

---

## Resumo: o que cada linguagem faz de diferente

| Linguagem | Principal contribuição | Adaptável ao ExeCon? |
|-----------|----------------------|----------------------|
| **Go** | Pipeline com canais tipados + backpressure natural + cancelamento explícito | Sim — padrão de Queue já existe, falta estrutura |
| **.NET/C#** | SqlBulkCopy com batch size 5.000 + TPL Dataflow com BoundedCapacity | Sim — batch size e backpressure são configuráveis hoje |
| **Java** | HikariCP: pool size = thread pool size + validação de conexão antes de usar | Parcialmente — ExeCon não usa pool, mas a regra de tamanho é útil |
| **Rust** | Gerador/streaming zero-copy + OpenTelemetry nativo + sem GC pause | Parcialmente — generators do Python simulam o streaming; OTel é possível |

---

## 1. Go — Pipeline com canais e backpressure natural

### O que Go faz

Em Go, um pipeline ETL é uma série de **estágios conectados por canais tipados**.
Cada estágio roda em goroutines independentes. O canal tem uma capacidade máxima (`make(chan T, N)`),
e quando o canal está cheio, o produtor **bloqueia automaticamente** — isso é backpressure nativo,
sem nenhuma lógica extra.

```go
// Go: cada estágio é uma goroutine, canal com capacidade limitada
func extract(ctx context.Context) <-chan Row {
    out := make(chan Row, 500)  // buffer de 500; produtor bloqueia se consumidor estiver lento
    go func() {
        defer close(out)
        for rows.Next() {
            select {
            case <-ctx.Done(): return  // cancelamento limpo
            case out <- scanRow(rows):
            }
        }
    }()
    return out
}

func load(ctx context.Context, in <-chan Row) <-chan error {
    errc := make(chan error, 1)
    go func() {
        defer close(errc)
        batch := make([]Row, 0, 5000)
        for row := range in {
            batch = append(batch, row)
            if len(batch) == 5000 {
                if err := flush(batch); err != nil { errc <- err; return }
                batch = batch[:0]
            }
        }
        if len(batch) > 0 { flush(batch) }
    }()
    return errc
}
```

### Fan-out / Fan-in — processar N tabelas em paralelo e coletar resultados

```go
// Fan-out: distribui N tabelas para N workers
// Fan-in: coleta todos os resultados em um único canal de erros
func fanOut(tables []string, nWorkers int) <-chan Result {
    results := make(chan Result, len(tables))
    sem := make(chan struct{}, nWorkers)  // semáforo limita workers simultâneos

    for _, t := range tables {
        sem <- struct{}{}
        go func(table string) {
            defer func() { <-sem }()
            results <- processTable(table)
        }(t)
    }
    // fecha quando todos terminam
    go func() {
        for i := 0; i < nWorkers; i++ { sem <- struct{}{} }
        close(results)
    }()
    return results
}
```

### O que isso ensina para o ExeCon

O ExeCon já usa `queue.Queue` — que tem a mesma semântica de canal do Go quando criado com
`maxsize`. O que **falta** é:

1. **Backpressure explícito**: usar `queue.Queue(maxsize=500)` no lugar de `queue.Queue()` (sem limite).
   Com `maxsize`, se o loader estiver lento, o extrator para de puxar dados automaticamente —
   sem explodir memória.

2. **Cancelamento limpo propagado**: hoje o ExeCon usa thread daemon que simplesmente para quando
   o processo encerra. Go passa `context.Context` para cada função — em Python, o equivalente é
   um `threading.Event` chamado `stop_event` passado explicitamente para cada etapa do pipeline.

3. **Fan-out estruturado**: quando tivermos extração paralela, o padrão
   `ThreadPoolExecutor` + `as_completed` já é o fan-out/fan-in — só falta implementar.

**Adaptação concreta para o ExeCon:**

```python
import queue, threading

def pipeline_extracao(perfil, tabelas, pasta_destino, stop_event):
    # Canal com backpressure: extrator bloqueia se loader estiver lento
    canal = queue.Queue(maxsize=3)  # máx 3 lotes pendentes na fila

    def extrator():
        for tabela in tabelas:
            if stop_event.is_set(): break
            lote = extrair_tabela(perfil, tabela)
            canal.put(lote)   # bloqueia se canal cheio (backpressure)
        canal.put(None)       # sentinel

    def loader():
        while True:
            lote = canal.get()
            if lote is None: break
            if stop_event.is_set(): break
            carregar_lote(lote, pasta_destino)

    t_ext = threading.Thread(target=extrator, daemon=True)
    t_ldr = threading.Thread(target=loader, daemon=True)
    t_ext.start(); t_ldr.start()
    t_ext.join(); t_ldr.join()
```

---

## 2. .NET / C# — SqlBulkCopy e TPL Dataflow

### SqlBulkCopy: batch size de 5.000 (não 10.000)

O whitepaper oficial da Microsoft sobre `SqlBulkCopy` recomenda **batch size de 5.000 linhas**
como ponto ideal para SQL Server. Valores maiores aumentam a pressão de memória no servidor sem
ganho proporcional de throughput. Acima de 10.000, o ganho marginal é desprezível e o risco de
timeout aumenta.

A configuração atual do ExeCon usa 10.000 como padrão. Mudar para 5.000 reduz:
- Pico de memória no SQL Server durante a carga
- Risco de timeout em conexões lentas
- Tamanho de cada rollback em caso de erro

### TPL Dataflow com BoundedCapacity — o equivalente .NET do canal Go

```csharp
// .NET: bloco com buffer limitado = backpressure automático
var loadBlock = new ActionBlock<DataBatch>(
    async batch => await LoadToDatabase(batch),
    new ExecutionDataflowBlockOptions {
        BoundedCapacity = 3,       // máx 3 lotes pendentes → produtor bloqueia
        MaxDegreeOfParallelism = 2 // até 2 cargas simultâneas
    }
);
```

O `BoundedCapacity` é exatamente o `queue.Queue(maxsize=N)` do Python.
O `MaxDegreeOfParallelism` é o `max_workers` do `ThreadPoolExecutor`.

### Metadata table — estado no banco, não em arquivo JSON

Em .NET ETL enterprise, o estado do pipeline fica em uma **tabela de metadados** no banco
(não em arquivo JSON). Isso permite:
- Consultar progresso de várias execuções via SQL
- Retomar em caso de falha sem corrupção do arquivo
- Auditoria nativa com timestamps e row counts por execução

```sql
-- Tabela de metadados de ETL (padrão .NET)
CREATE TABLE etl_runs (
    run_id       UNIQUEIDENTIFIER DEFAULT NEWID(),
    tabela       NVARCHAR(128),
    iniciado_em  DATETIME2 DEFAULT GETUTCDATE(),
    concluido_em DATETIME2,
    linhas_lidas INT,
    linhas_carregadas INT,
    status       NVARCHAR(20),  -- 'running', 'done', 'error'
    mensagem_erro NVARCHAR(MAX)
);
```

**Para o ExeCon**: o `estado_extracao.json` atual funciona para o caso simples. Quando o
projeto tiver múltiplos usuários ou auditorias, migrar o estado para uma tabela SQLite local
(`~/.execon/estado.db`) dá as mesmas vantagens sem precisar de servidor.

### Error isolation por etapa — o que .NET faz que Python não faz aqui

No TPL Dataflow, cada bloco captura seus próprios erros e continua processando outros itens.
Uma falha em uma tabela não derruba o pipeline inteiro — fica registrada e o pipeline segue.

O ExeCon hoje para o pipeline inteiro se qualquer tabela falhar. O padrão .NET sugere:

```python
resultados = []
for tabela in tabelas:
    try:
        n = extrair_e_carregar(tabela)
        resultados.append({'tabela': tabela, 'status': 'ok', 'linhas': n})
    except Exception as e:
        resultados.append({'tabela': tabela, 'status': 'erro', 'erro': str(e)})
        logger.error(f"Falha em {tabela}: {e} — continuando")

# Resumo ao final: N/M tabelas concluídas
```

---

## 3. Java — HikariCP e a regra pool size = thread pool size

### A regra de ouro do HikariCP

HikariCP (pool de conexões mais popular em Java) estabelece uma regra matemática simples:

```
pool_size = thread_pool_size
```

Se você tem 4 threads de ETL, use 4 conexões no pool — nem mais, nem menos.
Conexões a mais ficam ociosas e ocupam recursos no servidor.
Conexões a menos causam contenção e as threads ficam esperando.

**Para o ExeCon com extração paralela** (v1.2+):
- `ThreadPoolExecutor(max_workers=4)` → cada thread cria sua própria conexão
- Nunca compartilhar conexão entre threads (pyodbc e psycopg2 não são thread-safe)
- A regra do HikariCP confirma: 4 workers = 4 conexões simultâneas é o correto

### Validação de conexão antes de usar

Em Java, o HikariCP executa uma `testQuery` antes de entregar a conexão da pool.
Isso detecta conexões mortas (timeout do servidor, restart do banco) silenciosamente.

Python não tem pool, mas o padrão é aplicável: antes de qualquer operação longa,
testar a conexão com uma query barata:

```python
def conexao_valida(conn) -> bool:
    try:
        conn.cursor().execute("SELECT 1")
        return True
    except Exception:
        return False
```

### try-with-resources → context manager Python

Java usa `try-with-resources` para garantir que conexões são fechadas mesmo em exceção.
Python já tem o equivalente perfeito com `with` — mas o ExeCon precisa garantir que
**todo** uso de conexão está dentro de um context manager:

```python
# Padrão correto — conexão sempre fechada, mesmo com exceção
with obter_conector(tipo).conectar(perfil) as conn:
    dados = extrair(conn, tabela)
# conn.close() chamado automaticamente ao sair do bloco
```

Isso requer que os conectores implementem `__enter__` e `__exit__` — hoje não implementam.

---

## 4. Rust — Streaming com generators e observabilidade

### O que Rust faz diferente

Rust não tem garbage collector. Todo processamento de dados é feito em **chunks** com iteradores
lazy que nunca materializam o dataset inteiro na memória. Isso reduz picos de memória em 80%
comparado a Python equivalente.

O padrão Rust em ETL:
```
fonte → iterador lazy → transformação → sink
       (nenhum buffer intermediário exceto o chunk em processamento)
```

### Tradução para Python com generators

Python tem `yield` — que cria generators com a mesma semântica lazy do Rust.
O ExeCon já usa `fetchmany()` para paginar, mas os dados são acumulados em lista.
Com generators, nenhum batch fica em memória além do que está sendo processado:

```python
def extrair_em_stream(conn, tabela, batch_size=5_000):
    """Generator: processa um batch por vez, sem acumular tudo na memória."""
    cursor = conn.cursor()
    cursor.execute(f"SELECT * FROM {tabela}")
    while True:
        batch = cursor.fetchmany(batch_size)
        if not batch:
            break
        yield batch   # apenas este batch está na memória agora
    cursor.close()

def carregar_em_stream(conn_destino, tabela, stream):
    """Consome o generator: nunca mais de 1 batch em memória."""
    for batch in stream:
        inserir_lote(conn_destino, tabela, batch)
        log.info(f"{tabela}: {len(batch)} linhas carregadas")

# Uso: extract e load pipelines sem acumular dados
carregar_em_stream(conn_dest, 'tab_10', extrair_em_stream(conn_orig, 'tab_10'))
```

**Impacto**: para tabelas de 1M+ linhas, a diferença entre lista e generator pode ser
centenas de MB de RAM.

### OpenTelemetry — observabilidade que Rust usa por padrão

Rust usa OpenTelemetry nativamente (via `tracing` + exportadores). Para Python, a biblioteca
`opentelemetry-sdk` implementa o mesmo padrão com trace IDs que atravessam todo o pipeline:

```python
from opentelemetry import trace

tracer = trace.get_tracer("execon.etl")

def extrair_tabela(perfil, tabela):
    with tracer.start_as_current_span("extract") as span:
        span.set_attribute("db.table", tabela)
        span.set_attribute("db.type", perfil['tipo'])
        # ... extrai ...
        span.set_attribute("rows.extracted", n_linhas)
```

Isso cria trace IDs automáticos que ligam extract → transform → load na mesma execução —
mais poderoso que o correlation ID manual que já planejamos.

---

## 5. O padrão que todas as linguagens usam: Pipeline em estágios

### A arquitetura universal

Go, .NET, Java e Rust convergem para o mesmo modelo conceitual:

```
[Extrator] --canal--> [Transformador] --canal--> [Loader]
     ↓                      ↓                       ↓
  backpressure          isolamento              batch commit
  cancelamento          de erros                metadata
```

Cada estágio:
- Roda **independentemente** (thread/goroutine/task separada)
- Se comunica apenas por **fila com capacidade limitada** (backpressure)
- Pode **falhar sem derrubar** os outros estágios
- Tem seus próprios **logs com correlation ID**

### Estado atual do ExeCon vs o modelo ideal

| Componente | ExeCon hoje | Modelo ideal |
|-----------|-------------|-------------|
| Extração | Sequencial por tabela | Fan-out paralelo |
| Canal extract→load | `Queue()` sem limite | `Queue(maxsize=3)` com backpressure |
| Cancelamento | Thread daemon (abrupto) | `threading.Event` propagado |
| Erro em uma tabela | Para tudo | Isola, loga, continua |
| Estado do pipeline | JSON no disco | SQLite local (futuro) |
| Observabilidade | Log de texto | Correlation ID (planejado) |

---

## Recomendações priorizadas — vindas de outras linguagens

| # | Técnica | Origem | Impacto | Esforço | Versão |
|---|---------|--------|---------|---------|--------|
| X1 | `Queue(maxsize=3)` para backpressure entre extract e load | Go channels | Alto | Baixíssimo | v1.1 |
| X2 | Isolamento de erro por tabela (continua se uma falhar) | .NET TPL Dataflow | Alto | Baixo | v1.1 |
| X3 | Batch size padrão 5.000 (não 10.000) para SQL Server | .NET SqlBulkCopy | Médio | Baixíssimo | v1.1 |
| X4 | `threading.Event` como stop_event passado por toda a cadeia | Go context | Médio | Baixo | v1.1 |
| X5 | Generators (`yield`) para streaming sem acúmulo de memória | Rust iterators | Alto | Médio | v1.2 |
| X6 | Context managers (`__enter__`/`__exit__`) nos conectores | Java try-with-resources | Médio | Baixo | v1.2 |
| X7 | SQLite local para estado do pipeline (substitui JSON) | .NET metadata table | Médio | Médio | v1.2 |
| X8 | OpenTelemetry para trace IDs automáticos end-to-end | Rust tracing | Médio | Médio | v2.0 |

---

## Referências

- [How to Build ETL Pipelines with Parallel Workers in Go — OneUptime](https://oneuptime.com/blog/post/2026-01-25-etl-pipelines-parallel-workers-go/view)
- [Go Concurrency Patterns: Pipelines and cancellation — go.dev](https://go.dev/blog/pipelines)
- [7 Powerful Golang Concurrency Patterns 2025 — cristian curteanu](https://cristiancurteanu.com/7-powerful-golang-concurrency-patterns-that-will-transform-your-code-in-2025/)
- [SqlBulkCopy Performance Whitepaper — SQLBI](https://www.sqlbi.com/wp-content/uploads/SqlBulkCopy-Performance-1.0.pdf)
- [Advanced ETL from OLTP to Data Warehouse with C# 14](https://www.c-sharpcorner.com/article/advanced-etl-from-oltp-databases-to-a-data-warehouse-with-c-sharp-14/)
- [TPL Dataflow Pipeline Processing — Jack Vanlightly](https://jack-vanlightly.com/blog/2018/4/18/processing-pipelines-series-tpl-dataflow)
- [HikariCP Best Practices — Baeldung](https://www.baeldung.com/java-best-practices-jdbc-connection-pool)
- [Bulk Insert com Spring Boot e JDBC — Medium](https://medium.com/@AlexanderObregon/bulk-insert-optimization-with-spring-boot-and-jdbc-batching-57dd031ecad8)
- [Why Rust is the Future of ETL — Criztec](https://criztec.com/why-rust-is-the-future-of-etl/)
- [Rust Streaming ETL Pipeline — peculiar-coding-endeavours](https://www.peculiar-coding-endeavours.com/2025/rust-etl-pipeline/)
- [Monitor Data Pipelines in Rust with OpenTelemetry — Shuttle](https://www.shuttle.dev/blog/2025/09/23/monitor-data-pipelines-in-rust)
