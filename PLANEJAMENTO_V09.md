# ExeCon — Planejamento v0.9

> Elaborado em 2026-06-03 com base nas três pesquisas realizadas:
> `PESQUISA_MELHORIAS_V2.md`, `PESQUISA_EXPANSAO.md`, `PESQUISA_OUTRAS_LINGUAGENS.md`

---

## Por que esta versão existe

As pesquisas identificaram dois problemas estruturais que devem ser resolvidos antes de
qualquer nova funcionalidade:

1. **Dados de conexão ficam expostos** — o `profiles.json` guarda host, porta, banco e
   usuário em texto puro. As senhas passam por criptografia, mas a chave fica no mesmo disco.
   Qualquer cópia do arquivo é suficiente para ler tudo.

2. **Logs insuficientes para diagnóstico remoto** — quando o ExeCon falha em outro ambiente
   (cliente, homologação), não há forma de saber onde o pipeline travou. O log atual mistura
   tudo em um único arquivo e não tem nível de detalhe suficiente para debug.

---

## Parte 1 — Criptografia dos dados de conexão

### Situação atual

```
profiles.json (em disco, texto puro):
{
  "origens": [
    {
      "nome": "TJMS Produção",
      "host": "192.168.1.100",      ← texto puro
      "porta": "1433",              ← texto puro
      "banco": "sgp",               ← texto puro
      "usuario": "sa",              ← texto puro
      "senha": "<via keyring>"      ← criptografada, mas chave está em disco
    }
  ]
}
```

**Problema do Fernet atual**: a chave usada para criptografar as senhas fica salva em
`~/.execon/secret.key`. Se alguém copiar a pasta inteira, tem a chave e os dados — a
criptografia não protege nada.

### Solução proposta: DPAPI para tudo

**DPAPI** (Data Protection API) é um recurso nativo do Windows que criptografa dados
vinculando a chave à **conta do usuário Windows**. Sem a sessão do usuário original,
os dados são ilegíveis — e não existe arquivo de chave em disco.

O `keyring` já usa DPAPI internamente para senhas. A proposta é estender esse mecanismo
para proteger o `profiles.json` inteiro.

#### Como funcionará

```
Ao salvar perfil:
  dados → json.dumps → DPAPI.encrypt → base64 → profiles.json (binário ilegível)

Ao ler perfil:
  profiles.json → base64 → DPAPI.decrypt → json.loads → dados em memória
```

- O arquivo `profiles.json` continuará existindo, mas seu conteúdo será ilegível sem a
  sessão do usuário original.
- Em Linux (testes/CI): fallback para Fernet com chave derivada do hostname + username
  via PBKDF2 (melhor que a chave aleatória atual, mas ainda sem DPAPI).

#### O que não muda para o operador

O operador continua usando o app normalmente. Os formulários de conexão continuam iguais.
A criptografia é transparente — só o arquivo em disco muda de formato.

#### Distinção entre hash e criptografia

> **Hash** (SHA-256, MD5): transformação **irreversível**. Serve para verificar integridade
> ("este arquivo mudou?"), não para guardar dados que precisam ser recuperados.
> Usamos hash no log de auditoria para registrar a "impressão digital" do CSV gerado.
>
> **Criptografia** (DPAPI, Fernet, AES): transformação **reversível com chave**. Serve para
> guardar dados que precisam ser lidos depois — como credenciais de banco.

### Implementação planejada

```python
# src/profiles.py (novo comportamento)

import json, base64
from pathlib import Path

def _encrypt(data: str) -> str:
    """Criptografa usando DPAPI (Windows) ou Fernet (fallback)."""
    try:
        import win32crypt
        encrypted = win32crypt.CryptProtectData(
            data.encode('utf-8'), "ExeCon profiles", None, None, None, 0
        )
        return base64.b64encode(encrypted).decode('ascii')
    except ImportError:
        return _encrypt_fernet(data)  # fallback Linux/testes

def _decrypt(data: str) -> str:
    """Descriptografa usando DPAPI (Windows) ou Fernet (fallback)."""
    try:
        import win32crypt
        raw = base64.b64decode(data.encode('ascii'))
        _, decrypted = win32crypt.CryptUnprotectData(raw, None, None, None, 0)
        return decrypted.decode('utf-8')
    except ImportError:
        return _decrypt_fernet(data)

def salvar_perfis(perfis: dict, caminho: Path):
    conteudo = json.dumps(perfis, ensure_ascii=False, indent=2)
    caminho.write_text(_encrypt(conteudo), encoding='ascii')

def carregar_perfis(caminho: Path) -> dict:
    if not caminho.exists():
        return {"origens": [], "destinos": []}
    conteudo_enc = caminho.read_text(encoding='ascii')
    try:
        return json.loads(_decrypt(conteudo_enc))
    except Exception:
        # compatibilidade: tenta ler como JSON puro (migração de versões antigas)
        return json.loads(caminho.read_text(encoding='utf-8'))
```

---

## Parte 2 — Sistema de logs em três camadas

### Situação atual

Um único arquivo de log (`execon.log`) com rotação diária. Mistura mensagens técnicas,
erros e informações de execução. Sem identificador por execução. Sem log de auditoria.
Sem modo debug.

### Arquitetura proposta

```
~/.execon/logs/
├── execucao/
│   └── execucao_2026-06-03.log     ← rotação diária, retém 30 dias
├── auditoria/
│   └── auditoria.log               ← append-only, nunca apagar automaticamente
└── debug/
    └── debug_2026-06-03.log        ← só existe quando DEBUG_MODE=True
```

### Log 1 — Execução (operacional)

**Para quê**: registrar o que aconteceu em cada execução — tabelas processadas,
linhas transferidas, duração, erros tratados.

**Retenção**: 30 dias, rotação diária automática.

**Formato**:
```
2026-06-03 14:32:01 [a3f7b2] INFO     extrator — Iniciando extração: 5 tabelas selecionadas
2026-06-03 14:32:03 [a3f7b2] INFO     extrator — tab_funcionarios: 1.240 linhas → lote001.csv (2.1s)
2026-06-03 14:32:08 [a3f7b2] INFO     extrator — tab_cargos: 87 linhas → lote001.csv (0.3s)
2026-06-03 14:32:08 [a3f7b2] WARNING  extrator — tab_lotacoes: falha ao extrair — continuando
2026-06-03 14:32:15 [a3f7b2] INFO     loader  — Carga concluída: 4/5 tabelas, 1.327 linhas (7.2s)
```

O código `[a3f7b2]` é o **correlation ID** — identifica todas as mensagens de uma única
execução do pipeline. Gerado automaticamente a cada execução.

### Log 2 — Auditoria

**Para quê**: registrar quem acessou quais dados e quando. Relevante para o TJMS onde os
dados são de servidores públicos — pode ser exigido em auditorias internas.

**Retenção**: nunca apagar automaticamente. Arquivo único e crescente.

**Formato** (TSV para fácil importação):
```
2026-06-03T14:32:01Z  EXTRACT  user=keise.santos  origem=TJMS_Prod  tabela=tab_funcionarios  linhas=1240  corr=a3f7b2  sha256=3f7a2b1c
2026-06-03T14:32:15Z  LOAD     user=keise.santos  destino=Homolog   tabela=tab_funcionarios  linhas=1240  corr=a3f7b2
```

O campo `sha256` é a impressão digital do arquivo CSV gerado — permite verificar
posteriormente se o arquivo foi alterado entre a extração e a carga.

### Log 3 — Debug (parametrizável)

**Para quê**: diagnóstico detalhado de falhas, especialmente em ambientes externos onde
não é possível fazer debugging interativo.

**Como ativar**: configuração `DEBUG_MODE = True` na aba Configurações do app, ou variável
de ambiente `EXECON_DEBUG=1`. Quando desativado, o arquivo não é criado.

**O que registra quando ativo**:
- Queries SQL completas (com parâmetros, sem dados sensíveis)
- Timing de cada etapa (conexão, query, fetchmany, escrita CSV, inserção)
- Stack trace completo de qualquer exceção (não só a mensagem)
- Estado do pipeline a cada batch: linhas lidas, linhas na fila, memória aproximada
- Versão do driver (pyodbc, psycopg2), string de conexão mascarada

**Retenção**: 7 dias, rotação diária (logs de debug crescem rápido).

**Formato**:
```
2026-06-03 14:32:01.234 [a3f7b2] DEBUG extrator — Conectando: host=192.168.*** port=1433 db=sgp driver=ODBC17
2026-06-03 14:32:01.891 [a3f7b2] DEBUG extrator — Conexão estabelecida em 657ms
2026-06-03 14:32:01.892 [a3f7b2] DEBUG extrator — Query: SELECT * FROM [dbo].[tab_funcionarios] WHERE [id] > 0 ORDER BY [id]
2026-06-03 14:32:02.103 [a3f7b2] DEBUG extrator — fetchmany(5000): 1240 linhas retornadas em 211ms
2026-06-03 14:32:02.891 [a3f7b2] DEBUG extrator — CSV escrito: 1240 linhas, 87KB em 788ms
```

### Correlation ID

Cada execução do pipeline (cada vez que o operador clica "Iniciar") gera um código curto
único (`a3f7b2`). Esse código aparece em todas as mensagens dos três logs para aquela
execução. Com ele, dá para filtrar:

```bash
grep "a3f7b2" logs/execucao/execucao_2026-06-03.log   # tudo de uma execução específica
grep "a3f7b2" logs/debug/debug_2026-06-03.log          # detalhe técnico da mesma execução
```

### Proteção de dados sensíveis nos logs

Todos os handlers de log passam por um filtro automático que mascara:
- Senhas em connection strings: `Password=*** `
- CPFs (11 dígitos): `***CPF***`
- IPs internos no log de execução (mantidos só no debug, mascarados nos outros)

### Implementação planejada

```python
# src/logger.py (nova arquitetura)

import logging, logging.handlers, uuid
from contextvars import ContextVar
from pathlib import Path

_correlation_id: ContextVar[str] = ContextVar('correlation_id', default='-')

def nova_execucao() -> str:
    """Gera novo correlation ID. Chamar no início de cada pipeline."""
    run_id = uuid.uuid4().hex[:6]
    _correlation_id.set(run_id)
    return run_id

def configurar_logs(log_dir: Path, debug_mode: bool = False):
    fmt_exec  = '%(asctime)s [%(correlation_id)s] %(levelname)-8s %(name)s — %(message)s'
    fmt_audit = '%(asctime)s\t%(message)s'
    fmt_debug = '%(asctime)s.%(msecs)03d [%(correlation_id)s] %(levelname)-5s %(name)s — %(message)s'

    # --- Log de Execução ---
    log_exec = logging.getLogger('execon.execucao')
    h_exec = logging.handlers.TimedRotatingFileHandler(
        log_dir / 'execucao' / 'execucao.log',
        when='midnight', backupCount=30, encoding='utf-8'
    )
    h_exec.setFormatter(logging.Formatter(fmt_exec, datefmt='%Y-%m-%d %H:%M:%S'))
    h_exec.addFilter(CorrelationIdFilter())
    h_exec.addFilter(SensitiveDataFilter())
    log_exec.addHandler(h_exec)
    log_exec.setLevel(logging.INFO)

    # --- Log de Auditoria ---
    log_audit = logging.getLogger('execon.auditoria')
    h_audit = logging.FileHandler(
        log_dir / 'auditoria' / 'auditoria.log', mode='a', encoding='utf-8'
    )
    h_audit.setFormatter(logging.Formatter(fmt_audit, datefmt='%Y-%m-%dT%H:%M:%SZ'))
    log_audit.addHandler(h_audit)
    log_audit.propagate = False
    log_audit.setLevel(logging.INFO)

    # --- Log de Debug (só se ativo) ---
    if debug_mode:
        log_debug = logging.getLogger('execon')  # captura todos os subloggers
        h_debug = logging.handlers.TimedRotatingFileHandler(
            log_dir / 'debug' / 'debug.log',
            when='midnight', backupCount=7, encoding='utf-8'
        )
        h_debug.setFormatter(logging.Formatter(fmt_debug, datefmt='%Y-%m-%d %H:%M:%S'))
        h_debug.addFilter(CorrelationIdFilter())
        h_debug.addFilter(SensitiveDataFilter(mask_ips=False))  # IPs visíveis no debug
        log_debug.addHandler(h_debug)
        log_debug.setLevel(logging.DEBUG)
```

---

## Resumo das pesquisas (versão simplificada)

Esta seção consolida em linguagem não técnica tudo que foi levantado nas três pesquisas.

### Segurança

| Problema | Risco | Solução planejada |
|---|---|---|
| Senhas aparecem em arquivos de log | Credenciais expostas para quem abrir o log | `SensitiveDataFilter` em todos os handlers |
| Fórmulas perigosas no CSV | Excel executa comandos ao abrir o arquivo | Prefixar células com `= + - @` com apóstrofo |
| Chave do Fernet em disco | Criptografia inútil se alguém copiar a pasta | DPAPI vincula chave ao usuário Windows |
| `profiles.json` em texto puro | Qualquer cópia expõe todos os servidores | Criptografar o arquivo inteiro com DPAPI |
| Nomes de tabela montados dinamicamente | Injeção SQL via nome de tabela | Allowlist + `psycopg2.sql.Identifier` |

### Velocidade

| Oportunidade | Impacto esperado | Esforço |
|---|---|---|
| `execute_values` no PostgreSQL (P1) | 28s → 2,4s para carga típica | Baixo |
| `fast_executemany` no SQL Server (P2) | ~10x mais rápido que padrão | Baixo |
| Batch size 5.000 em vez de 10.000 (X3) | Menos timeout, menos rollback | Uma linha |
| `Queue(maxsize=3)` — backpressure (X1) | Evita estouro de memória | Uma linha |
| Extração paralela de tabelas (P4/X) | ~4x mais rápido para múltiplas tabelas | Médio |

### Melhorias de pipeline (vindas de outras linguagens)

| Técnica | Origem | O que resolve |
|---|---|---|
| Backpressure via `Queue(maxsize=3)` | Go channels | Extrator não sobrecarrega memória |
| Isolar erro por tabela | .NET TPL Dataflow | Falha em 1 tabela não para as 5 |
| `threading.Event` para cancelamento | Go context | Parada limpa em vez de abrupta |
| Generators (`yield`) para streaming | Rust iterators | Até 80% menos memória em lotes grandes |
| Context managers nos conectores | Java try-with-resources | Conexão sempre fechada, mesmo com exceção |

### Ferramentas novas descobertas

| Ferramenta | O que é | Quando usar |
|---|---|---|
| `mssql-python bulkcopy()` | Driver Microsoft em Rust: 390k linhas/s vs 50k do pyodbc | SQL Server como destino, volumes >50k linhas |
| DuckDB | Banco embutido que lê CSV com SQL e escreve no PostgreSQL | Substituir `loader.py` em versão futura |
| `pgcopy` / `cpgcopy` | COPY binário PostgreSQL via Python | PostgreSQL destino com >500k linhas sem upsert |
| `execute_values` (psycopg2) | Bulk insert otimizado, já disponível | Substituir `executemany` agora — v0.9 |
| Polars | Leitura de CSV em Rust via Python: 3-10x mais rápido | Volumes >100k linhas — futuro |

---

## Escopo v0.9

### O que entra

- [ ] Criptografia DPAPI do `profiles.json` (com migração automática de versões antigas)
- [ ] Fallback Fernet melhorado para Linux/testes (PBKDF2 em vez de chave aleatória)
- [ ] `SensitiveDataFilter` em todos os handlers de log
- [ ] Três arquivos de log separados: `execucao/`, `auditoria/`, `debug/`
- [ ] Correlation ID via `ContextVar` em todas as mensagens
- [ ] Modo debug parametrizável via aba Configurações
- [ ] Log de auditoria com hash SHA-256 do CSV e usuário Windows
- [ ] Criação automática das subpastas de log (`execucao/`, `auditoria/`, `debug/`)

### O que fica para versões seguintes

- v1.0: `execute_values` (P1), `fast_executemany` (P2), batch size 5.000 (X3), backpressure (X1)
- v1.1: Isolamento de erro por tabela (X2), extração paralela (P4)
- v1.2: Generators para streaming (X5), context managers nos conectores (X6)
- v2.0: mssql-python bulkcopy, DuckDB loader, psycopg3

### Arquivos que serão modificados

| Arquivo | Mudança |
|---|---|
| `src/profiles.py` | Adicionar `_encrypt` / `_decrypt` com DPAPI; migração automática |
| `src/logger.py` | Reescrever para três handlers + correlation ID + SensitiveDataFilter |
| `src/settings.py` | Adicionar `DEBUG_MODE` como configuração persistente |
| `src/app.py` | Checkbox "Modo debug" na aba Configurações; chamar `nova_execucao()` ao iniciar pipeline |
| `src/extrator.py` | Usar `log_exec` e `log_audit`; registrar hash do CSV |
| `src/loader.py` | Usar `log_exec` e `log_audit`; registrar linhas carregadas |

---

## Referências das pesquisas

- Segurança e logging: `PESQUISA_MELHORIAS_V2.md` (itens S1–S8, L1–L8)
- Ferramentas novas: `PESQUISA_EXPANSAO.md`
- Padrões de outras linguagens: `PESQUISA_OUTRAS_LINGUAGENS.md` (itens X1–X8)
