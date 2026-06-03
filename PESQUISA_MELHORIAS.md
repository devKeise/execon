# ExeCon — Pesquisa de Melhorias e Inconsistências

> Pesquisa realizada em 2026-06-03 com base nas tecnologias do projeto (CustomTkinter, pyodbc, psycopg2, Python threading).

---

## Resumo Executivo

| # | Item | Prioridade | Status |
|---|---|---|---|
| 1 | Credenciais via `keyring` | Alta | ✅ Implementado (v0.5) |
| 2 | `cursor.nextset()` para múltiplos resultsets | Alta | ✅ Implementado (v0.7) |
| 3 | Auditoria de threading — sem updates de widget fora da main thread | Alta | ✅ Conforme |
| 4 | CustomTkinter ≥ 5.3.0 | Média | ✅ Implementado (v0.7) |
| 5 | Migração psycopg2 → psycopg3 | Média | 📋 Avaliação futura (v0.8+) |
| 6 | CSV → Parquet | Baixa | ✅ Mantido CSV (volumes não justificam) |

---

## Item 1 — Credenciais via `keyring`

### Problema identificado
Credenciais de banco em `profiles.json` plain-text: risco de segurança e potencial violação da LGPD em ambiente corporativo (TJMS).

### Solução
Biblioteca `keyring` usa o **Windows Credential Manager** (DPAPI), criptografando senhas com a chave do usuário Windows. Nenhuma senha fica em disco em texto claro.

### Hierarquia de backends (implementada em `credentials.py`)
1. **keyring** → Windows Credential Manager / libsecret / macOS Keychain
2. **cryptography (Fernet)** → arquivo local criptografado (`credentials.enc` + `.ckey`)
3. **plaintext** → último recurso se cryptography não disponível

### Onde verificar
- [src/credentials.py](src/credentials.py) — gerenciamento completo de senhas
- [src/profiles.py](src/profiles.py) — separação senha/dados: senhas nunca gravadas em `profiles.json`
- Aba **Configurações** exibe o backend ativo (ex: "Windows Credential Manager")

### Status: ✅ Implementado em v0.5

---

## Item 2 — `cursor.nextset()` para múltiplos resultsets

### Problema identificado
Scripts SQL complexos — especialmente stored procedures e scripts com múltiplos statements — podem retornar resultsets intermediários antes do `SELECT` principal. O pyodbc fica "preso" no primeiro resultset (possivelmente vazio ou com contagem de linhas), fazendo `cursor.description` retornar `None` e causando `AttributeError`.

O `SET NOCOUNT ON` que injetamos resolve o caso mais comum (contagem de linhas afetadas), mas **não** resolve:
- Stored procedures que retornam status codes antes dos dados
- Scripts com múltiplos `SELECT` onde o primeiro é informativo
- Qualquer resultset sem colunas antes do resultset principal

### Solução
Loop `cursor.nextset()` após `cursor.execute()` que avança até o primeiro resultset com `description` (colunas):

```python
cursor.execute(sql)

# Avança ao primeiro resultset com colunas (múltiplos resultsets / stored procedures)
while cursor.description is None:
    if not cursor.nextset():
        break

if cursor.description is None:
    logger.warning(f'{nome}: nenhum resultset com dados — nenhum CSV gerado')
    # marca como concluído com 0 registros e continua
```

### Onde verificar
- [src/script_runner.py](src/script_runner.py) linha ~170 — loop nextset implementado

### Status: ✅ Implementado em v0.7

---

## Item 3 — Threading + CustomTkinter

### Regra fundamental
Tkinter (e CustomTkinter) **não é thread-safe**. Qualquer `widget.configure()` chamado fora da main thread causa crashes silenciosos ou `RuntimeError: main thread is not in main loop` no Windows.

### Padrão correto (Queue + after)
```python
# Worker thread — NUNCA toca widgets
def worker():
    resultado = fazer_etl()
    queue.put(resultado)

# Main thread — poll via after()
def check_queue():
    try:
        resultado = queue.get_nowait()
        label.configure(text=str(resultado))   # seguro: main thread
    except queue.Empty:
        pass
    root.after(100, check_queue)
```

### Auditoria do `app.py`
Todos os pontos críticos verificados como **conformes**:

| Local | Método | Status |
|---|---|---|
| `_run_carregar_tabelas` | `self.after(0, lambda: self._exibir_tabelas(...))` | ✅ |
| `_callback_scripts` | `self.after(0, _update)` | ✅ |
| `_callback_progresso` | `self.after(0, _update)` | ✅ |
| `_callback_progresso_carga` | `self.after(0, _update)` | ✅ |
| `_poll_queue` | chamado via `self.after(100, ...)` da main thread | ✅ |

### Observação sobre `_poll_queue`
O sentinel `__DONE__` é sempre o **último** item colocado na fila pelo worker (após `executar_carga` retornar, incluindo todos os logs). O loop em `_poll_queue` processa todos os mensagens anteriores antes de encontrar o sentinel, garantindo que nenhum log seja perdido.

### Status: ✅ Código conforme — sem alterações necessárias

---

## Item 4 — CustomTkinter ≥ 5.3.0

### Problema identificado
- **Issue #2655** (dez/2024): dimensões incorretas ao combinar `CTkTabview > CTkScrollableFrame > widgets dinâmicos` — afeta diretamente o layout de Extração com sub-tabs
- **Issue #2690** (fev/2025): lag ao redimensionar janela com `CTkScrollableFrame`

O layout da aba Extração usa exatamente `CTkTabview > CTkScrollableFrame > CTkTabview (sub-tabs)`, combinação com bugs conhecidos em versões < 5.3.0.

### Solução
Fixar `customtkinter>=5.3.0` em `requirements.txt`.

### Onde verificar
- [requirements.txt](requirements.txt) — linha `customtkinter>=5.3.0`

### Status: ✅ Implementado em v0.7

---

## Item 5 — Migração psycopg2 → psycopg3

### Situação atual
- **psycopg2** (2.9.x): suportado com correções de bugs, sem novas funcionalidades
- **psycopg3** (`psycopg`, 3.2.x+): versão ativa com desenvolvimento contínuo

### Benchmarks (2024/2025)
| Operação | psycopg2 | psycopg3 | Ganho |
|---|---|---|---|
| Leitura de resultsets grandes | baseline | ~2x mais rápido | Protocolo binário por padrão |
| Uso de memória em leitura | baseline | ~4-5x menos | Streaming nativo |
| Bulk INSERT (`COPY`) | sem `COPY` fluente | `cursor.copy()` nativo | >>2x |

### Recomendação para ExeCon
**Não migrar agora.** Motivação:
- Volumes atuais (6 tabelas, <7k registros cada) não justificam a complexidade de migração
- A API mudou (`%s` → `$1` em alguns contextos, gerenciamento de transação diferente)
- Risco de regressão sem ganho mensurável nos volumes atuais

**Reavaliar se:**
- Volumes de INSERT no PostgreSQL chegarem a >100k linhas/lote
- psycopg2 receber indicação de EOL formal

### Status: 📋 Avaliação futura (v0.8+)

---

## Item 6 — CSV como formato intermediário

### Avaliação
| Critério | Situação atual | Limiar para mudar |
|---|---|---|
| Tamanho do lote | ~10k linhas × ~25 colunas ≈ poucos MB | >200 MB por lote |
| Releitura de checkpoints | Uma leitura sequencial por lote | Releitura frequente/parcial |
| Necessidade de tipos | Tudo como TEXT no destino | Preservação de tipos necessária |
| Inspeção manual | Sim (debug, auditoria) | — |

**Conclusão:** CSV está correto para o perfil atual do ExeCon. Parquet/Arrow trariam complexidade sem benefício mensurável.

### Status: ✅ Mantido — sem alterações

---

---

## Dependências de Sistema (não bundladas no `.exe`)

O PyInstaller empacota todas as libs Python, mas **não empacota drivers de sistema Windows**. A tabela abaixo documenta o que precisa estar instalado na máquina destino:

| Dependência | Necessário para | Download | Observação |
|---|---|---|---|
| **ODBC Driver 17 for SQL Server** | Extração — origem SQL Server | https://aka.ms/odbc17 | `.msi` gratuito da Microsoft |
| Acesso de rede ao banco | Qualquer operação de banco | — | Firewall/VPN conforme ambiente |

> **Aba Carga (CSV → PostgreSQL):** funciona sem o ODBC Driver — apenas o `.exe` é necessário.
> **Aba Extração com SQL Server:** requer ODBC Driver 17 instalado antes de abrir o app.

---

## Referências

- [CustomTkinter Issues #2655, #2690](https://github.com/TomSchimansky/CustomTkinter/issues)
- [pyodbc fetchmany — uso correto](https://github.com/mkleehammer/pyodbc/issues/896)
- [psycopg3 benchmark vs psycopg2](https://www.tigerdata.com/blog/psycopg2-vs-psycopg3-performance-benchmark)
- [Python keyring — Windows Credential Manager](https://johal.in/python-keyring-backends-secretservice-windows-credential-manager-support-2025/)
- [Tkinter threading — padrão Queue/after](https://medium.com/@daniar.achakeyev/how-to-load-data-faster-using-pyodbc-into-a-ms-sql-server-database-6c0f538dc9f9)
