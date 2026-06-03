# ExeCon — Executor de Carga de Dados

## Histórico de Versões

### v0.9 — Segurança e Logs *(planejada)*

> Plano completo em `PLANEJAMENTO_V09.md`

**Motivação**: dados de conexão (host, porta, banco, usuário) ficam em texto puro no
`profiles.json`. Logs insuficientes para diagnóstico remoto quando o app falha fora do
ambiente de desenvolvimento.

- Criptografia DPAPI do `profiles.json` inteiro — vinculada à conta do usuário Windows, sem chave em disco
- Fallback Fernet com PBKDF2 para Linux/testes (substitui chave aleatória atual)
- Migração automática: versões antigas em texto puro são lidas e re-salvas criptografadas
- Três camadas de log: `execucao/` (30 dias), `auditoria/` (permanente), `debug/` (parametrizável)
- Correlation ID em todas as mensagens de uma mesma execução do pipeline
- `SensitiveDataFilter`: mascara senhas e CPFs automaticamente em todos os handlers
- Log de auditoria com usuário Windows (`getpass.getuser()`), perfil de origem/destino, hash SHA-256 do CSV

---

### v0.8 — Multi-banco no destino *(atual)*
- Campo "Tipo" adicionado como primeiro item no formulário de Importação (destino)
- `_testar_destino` refatorado para usar `obter_conector()` — PostgreSQL e SQL Server suportados como destino
- Campo "Tipo" movido para primeira posição também no formulário de Extração (origem)
- Perfis de destino agora armazenam o tipo (`postgresql` / `sqlserver`) junto com os demais dados

### v0.7 — Robustez e Qualidade
- `cursor.nextset()` em `script_runner.py`: suporte a scripts com múltiplos resultsets (stored procedures, scripts com statements informativos antes do SELECT principal)
- CustomTkinter fixado em `>=5.3.0`: corrige bugs de layout em `CTkTabview > CTkScrollableFrame` (Issue #2655) que causava sub-tabs cortadas no Windows
- Testes unitários para `script_runner`: `TestScriptRunner` com 10 casos cobrindo metadados, listagem e estado
- Documentação `PESQUISA_MELHORIAS.md` com análise das 6 áreas pesquisadas e status de cada uma

### v0.6 — Extração via Scripts SQL *(concluída)*
- Nova aba "Scripts" dentro de Extração para execução de queries complexas
- Suporte a scripts SQL Server com CTEs, subqueries, múltiplos JOINs
- Pasta de scripts configurável (gerenciada via aba Configurações — v0.5)
- Nome da tabela destino derivado do nome do arquivo (ex: `tab_01_cargo_funcao.sql` → tabela `tab_01_cargo_funcao`)
- `SET NOCOUNT ON` injetado automaticamente para evitar erros de múltiplos resultsets
- Streaming via `cursor.fetchmany()` — sem carregar tudo na memória
- Timeout configurável por execução (padrão: 300s, extensível via comentário `-- TIMEOUT: 600` no script)
- Estado de progresso integrado ao sistema de retomada existente
- **Opção A (implementada):** scripts estáticos — filtros editados diretamente no `.sql`
- **Opção B (futura):** scripts parametrizados — app injeta valores configuráveis de forma segura via `cursor.execute(sql, params)`

### v0.5 — Configurações no App + Segurança de Senhas *(planejada)*
- Eliminação do arquivo `.env` manual — todas as configurações gerenciadas dentro do app
- Nova aba **Configurações** com formulário para: pasta CSV, pasta scripts, pasta logs, dias de retenção, tamanho do lote
- Configurações gerais salvas em `platformdirs` → `AppData\Local\ExeCon\ExeCon\config.json` (Windows)
- Senhas dos perfis de banco migradas para o **Windows Credential Manager** via `keyring` — nunca mais em plaintext
- Perfis de banco sem senhas em `profiles.json` (dados não sensíveis permanecem em JSON)
- Fallback com `cryptography` caso `keyring` não funcione após empacotamento com PyInstaller
- `build.bat` atualizado com `--hidden-import` necessários para `keyring` funcionar no `.exe`
- Dependências adicionadas: `platformdirs`, `keyring`, `cryptography`

### v0.4 — Paginação + Retomada *(atual)*
- Extração paginada em lotes configuráveis (padrão: 10.000 registros)
- Keyset pagination (WHERE pk > ultimo_valor) para tabelas com chave primária — O(1), constante
- OFFSET/LIMIT como fallback para tabelas sem PK
- Snapshot isolation: leitura consistente mesmo com dados mudando durante a extração
- Detecção automática de chave primária por conector
- Arquivo de estado `~/.execon/estado_extracao.json` para retomada após interrupção
- Nome de arquivo com número de lote: `<tabela>_lote<NNN>_<timestamp>.csv`
- Loader atualizado: agrupa lotes por tabela, DELETE uma vez, INSERT todos os lotes em ordem
- Interface: barra de progresso por tabela + botão "Retomar extração anterior"
- Novo config `TAMANHO_LOTE` no `.env`

### v0.3 — Extração + Visual
- Fase 1 implementada: exportação de tabelas do banco de origem para CSV
- 3 abas: Carga, Extração, Importação
- Camada de conectores extensível (`connectors/`) para múltiplos bancos
- Suporte a PostgreSQL e SQL Server (pyodbc) como origem
- Aba Extração: gerenciamento de conexões de origem + seleção de schema + lista de tabelas com checkboxes + exportação para CSV
- Aba Importação: gerenciamento de conexões de destino (renomeada de Configurações)
- Perfis separados no `profiles.json`: `origens` e `destinos`
- Visual reformulado: tema escuro, header, seções com bordas arredondadas, espaçamento consistente

### v0.2 — Perfis de Conexão
- Sistema de perfis de banco de dados armazenados localmente em `~/.execon/profiles.json`
- Credenciais nunca viajam junto com o projeto ou o `.exe`
- Aba Configurações redesenhada: lista de perfis + formulário lado a lado
- Seletor de perfil ativo na aba Carga
- Comportamento ao excluir perfil: seleciona o próximo disponível; sem perfis, bloqueia botões
- Removidas variáveis de banco do `.env` (mantidas apenas `CSV_FOLDER`, `LOG_FOLDER`, `LOG_RETENTION_DAYS`)
- `loader.py` passa a receber `db_config` como parâmetro

### v0.1 — Versão Inicial
- Carga de CSVs para PostgreSQL via linha de comando e interface gráfica
- Aba Carga: seleção de pasta, log em tempo real, barra de status
- Aba Configurações: formulário único de conexão salvo em `.env`
- Log diário em arquivo com limpeza automática de 30 dias
- 26 testes (unitários + integração) com 100% de aprovação
- Executável `.exe` gerado via PyInstaller (~14 MB)

---

**Objetivo:** Automatizar a extração de tabelas do banco PostgreSQL de produção do TJ (schema `dados`)
e a carga dessas tabelas no banco PostgreSQL de homologação da empresa (schema `dados`),
permitindo simular localmente a carga que em produção viria do SQL Server.

---

## Visão Geral do Fluxo

```
[PostgreSQL Produção TJ]          [Pasta local /csvs]       [PostgreSQL Homologação Empresa]
  schema: dados              →     *.csv                →     schema: dados
  (exportação — Fase 1)            (arquivos já gerados)      (carga — Fase 2)
```

A Fase 1 foi feita manualmente por Keise e gerou os CSVs que estão na pasta.
A Fase 2 será automatizada pela aplicação ExeCon.

---

## Fase 1 — Exportação do Banco de Produção (manual → a automatizar futuramente)

> Hoje feita manualmente. Deve ser incorporada à aplicação na próxima versão.

### O que fazer
1. Conectar no PostgreSQL de **produção do TJ** (esfinge TJ)
2. Acessar o schema `dados`
3. Para cada tabela listada, exportar os dados para um arquivo CSV nomeado como:
   ```
   <nome_da_tabela>_<timestamp_YYYYMMDDHHMI>.csv
   ```
   Exemplo: `tab_10_agente_publico_202606011109.csv`

### Informações necessárias (a coletar com o TJ)
| Informação | Valor |
|---|---|
| Host PostgreSQL produção TJ | _(a preencher)_ |
| Porta | _(padrão 5432)_ |
| Banco de dados | _(a preencher)_ |
| Schema | `dados` |
| Usuário | _(a preencher)_ |
| Senha | _(a preencher)_ |

### Tabelas exportadas (identificadas nos CSVs atuais)
| Arquivo CSV | Tabela no schema dados | Colunas | Registros aprox. |
|---|---|---|---|
| tab_01_cargo_funcao | `tab_01_cargo_funcao` | 25 | 51 |
| tab_01_cargo_funcao_cargainicial | `tab_01_cargo_funcao_cargainicial` | 25 | 81 |
| tab_03_quadro_vagas | `tab_03_quadro_vagas` | 9 | 324 |
| tab_10_agente_publico | `tab_10_agente_publico` | 24 | 6.970 |
| tab_15_dados_vinculo_inativo | `tab_15_dados_vinculo_inativo` | 10 | 1.319 |
| tab_16_dados_vinculo_pensionista | `tab_16_dados_vinculo_pensionista` | 10 | 296 |

---

## Fase 2 — Carga no Banco de Homologação (a automatizar — escopo inicial)

### O que a aplicação faz
1. Lê todos os arquivos `.csv` da pasta configurada
2. Para cada arquivo, deriva o nome da tabela removendo o timestamp do nome:
   - `tab_10_agente_publico_202606011109.csv` → tabela `tab_10_agente_publico`
3. Conecta no PostgreSQL de homologação da empresa
4. Cria o schema `dados` se não existir
5. Para cada tabela:
   - Lê o cabeçalho do CSV para descobrir as colunas
   - Verifica se a tabela existe no schema `dados`
   - Se não existe: **cria** a tabela com todas as colunas como tipo `TEXT`
   - Se existe: apenas prossegue
   - **Deleta** todos os registros existentes na tabela (`DELETE FROM dados.<tabela>`)
   - **Insere** todos os registros do CSV (`INSERT INTO dados.<tabela> ...`)
6. Registra log de cada operação (tabela, qtd registros inseridos, tempo, status)

### Informações necessárias (a coletar com a empresa)
| Informação | Valor |
|---|---|
| Host PostgreSQL homologação empresa | `204.216.184.244` |
| Porta | `5432` |
| Banco de dados | `sfinge` |
| Schema destino | `dados` |
| Usuário | `postgres` |
| Senha | _(ver `.env`)_ |

### Regras de derivação do nome da tabela
- Padrão do arquivo: `<nome_tabela>_<14 dígitos timestamp>.csv`
- Regex para remover o timestamp: `_\d{12}\.csv$`
- Exemplos:
  - `tab_01_cargo_funcao_202606011109.csv` → `tab_01_cargo_funcao`
  - `tab_10_agente_publico_202606011109.csv` → `tab_10_agente_publico`

---

## Estrutura do Projeto

```
ExeCon/
├── PROJETO.md                  ← este documento
├── .env                        ← credenciais (não versionar)
├── .env.example                ← modelo de credenciais (versionar)
├── requirements.txt            ← dependências Python
├── build.bat                   ← script para gerar o .exe
├── csvs/                       ← pasta com os arquivos CSV exportados
│   ├── tab_01_cargo_funcao_202606011109.csv
│   ├── tab_01_cargo_funcao_cargainicial_202606011109.csv
│   ├── tab_03_quadro_vagas_202606011109.csv
│   ├── tab_10_agente_publico_202606011109.csv
│   ├── tab_15_dados_vinculo_inativo_202606011109.csv
│   └── tab_16_dados_vinculo_pensionista_202606011109.csv
├── logs/                       ← logs diários gerados automaticamente
└── src/
    ├── main.py                 ← ponto de entrada (GUI)
    ├── app.py                  ← interface gráfica (CustomTkinter)
    ├── loader.py               ← lógica de carga CSV → PostgreSQL
    ├── logger.py               ← configuração de log diário
    └── config.py               ← leitura do .env
```

---

## Decisões Técnicas

| Decisão | Escolha | Justificativa |
|---|---|---|
| Linguagem | Python 3 | Melhor ecossistema para ETL de CSV/banco |
| Conexão PostgreSQL | `psycopg2-binary` | Biblioteca padrão para PostgreSQL em Python |
| Leitura de CSV | `csv` (stdlib) | Sem dependência extra; arquivos têm cabeçalho padrão |
| Separador CSV | vírgula `,` | Confirmado nos arquivos existentes |
| Tipo das colunas | `TEXT` | Simplicidade; evita erros de tipo na carga |
| Credenciais | arquivo `.env` | Segurança; não versionar senhas |
| Interface gráfica | `CustomTkinter` | Aparência moderna, curva de aprendizado baixa, sem licença |
| Empacotador .exe | `PyInstaller` | Padrão da indústria, suporte nativo ao psycopg2, sem instalar Python no destino |

---

## Interface Gráfica (Fase 3)

### Layout planejado

A janela é dividida em **duas abas**:

---

**Aba 1 — Carga**
```
┌─────────────────────────────────────────────────────┐
│  ExeCon — Executor de Carga de Dados                │
├─────────────────────────────────────────────────────┤
│  [ Carga ]  [ Configurações ]                       │
├─────────────────────────────────────────────────────┤
│                                                     │
│  Pasta CSV:  [ csvs/                    ]  [ ... ]  │
│                                                     │
│                  [ Iniciar Carga ]                  │
│                                                     │
│  ┌───────────────────────────────────────────────┐  │
│  │ [INFO] Conectado em 204.216.184.244/sfinge    │  │
│  │ [INFO] Schema "dados" verificado/criado       │  │
│  │ [INFO] Lendo tab_01_cargo_funcao...           │  │
│  │ [INFO] Verificando tabela no destino...       │  │
│  │ [INFO] Salvo: dados.tab_01_cargo_funcao — OK  │  │
│  │ ...                                           │  │
│  └───────────────────────────────────────────────┘  │
│                                                     │
│  ● Carga finalizada. 6/6 tabelas — 0 erros.        │
└─────────────────────────────────────────────────────┘
```

---

**Aba 2 — Configurações**
```
┌─────────────────────────────────────────────────────┐
│  ExeCon — Executor de Carga de Dados                │
├─────────────────────────────────────────────────────┤
│  [ Carga ]  [ Configurações ]                       │
├─────────────────────────────────────────────────────┤
│                                                     │
│  Banco de Destino                                   │
│  ─────────────────────────────────────────────────  │
│  Host:     [ 204.216.184.244              ]         │
│  Porta:    [ 5432     ]                             │
│  Banco:    [ sfinge                       ]         │
│  Schema:   [ dados                        ]         │
│  Usuário:  [ postgres                     ]         │
│  Senha:    [ ••••••••••                   ]         │
│                                                     │
│  [ Testar Conexão ]          [ Salvar ]             │
│                                                     │
│  ✔ Conexão realizada com sucesso.                   │
│                                                     │
└─────────────────────────────────────────────────────┘
```

### Comportamento da interface
- **Aba Carga:**
  - Campo para selecionar a pasta dos CSVs (abre explorador de arquivos)
  - Botão **Iniciar Carga** dispara o processo em thread separada (não trava a janela)
  - Área de log exibe mensagens em tempo real com scroll automático
  - Barra de status no rodapé com cor: verde (sucesso), amarelo (erros parciais), vermelho (falha total)
  - Botão fica desabilitado durante a execução (evita duplo clique)
- **Aba Configurações:**
  - Campos pré-preenchidos com os valores do `.env`
  - Botão **Testar Conexão** tenta conectar e exibe o resultado imediatamente
  - Botão **Salvar** grava os valores no `.env` e recarrega as configurações
  - Campo senha exibe `••••••••` (oculto)

---

## Geração do Executável .exe

### Pré-requisitos (ambiente de build — Windows)
```
pip install customtkinter psycopg2-binary python-dotenv pyinstaller
```

### Comando de build
```bash
pyinstaller --onefile --windowed --name="ExeCon" src/main.py
```

### Resultado
- Arquivo `dist/ExeCon.exe` (~20-30 MB)
- Roda no Windows **sem precisar instalar Python**
- A pasta `csvs/` e o arquivo `.env` devem estar no mesmo diretório do `.exe`

---

## Pré-requisitos para Rodar (modo script)

- [ ] Python 3.8+
- [ ] `pip install -r requirements.txt`
- [ ] Acesso de rede ao PostgreSQL de homologação da empresa
- [ ] Arquivo `.env` preenchido com as credenciais

## Pré-requisitos para Rodar (modo .exe)

- [ ] Windows 10+
- [ ] Acesso de rede ao banco de dados
- [ ] **ODBC Driver 17 for SQL Server** — obrigatório apenas para usar a aba Extração com origem SQL Server; não é necessário para carregar CSVs no PostgreSQL
  - Download gratuito: https://aka.ms/odbc17
  - Instalador `.msi` da Microsoft, não requer Python nem reinicialização na maioria dos casos

---

## Perguntas em Aberto

_(todas respondidas — pronto para codificar)_

---

## Tratamento de Erros

| Tipo de erro | Comportamento |
|---|---|
| Falha de conexão com o banco | Para todo o processo imediatamente |
| Erro em uma tabela específica (CSV, permissão, lock) | Loga o erro e continua nas demais tabelas |

**Erros possíveis mapeados:**
- Pasta vazia ou sem arquivos `.csv`
- CSV com encoding diferente (UTF-8 vs Latin-1) — comum em dados brasileiros
- CSV malformado (aspas não fechadas, colunas inconsistentes)
- Nome do arquivo fora do padrão (impossível derivar nome da tabela)
- CSV sem dados (só cabeçalho)
- Host inacessível, credenciais inválidas, timeout de conexão
- Usuário sem permissão para criar schema, tabela, DELETE ou INSERT
- Nome de coluna com palavra reservada do PostgreSQL
- Tabela travada por outra sessão

---

## Decisões de Log

- Log em **arquivo** (não só console)
- Mensagens orientadas ao processo, sem detalhes de depuração:
  ```
  [INFO] Lendo pasta csvs/... 6 arquivos encontrados.
  [INFO] Lendo dados: tab_01_cargo_funcao (51 registros)
  [INFO] Verificando tabela no destino: dados.tab_01_cargo_funcao
  [INFO] Salvando dados: dados.tab_01_cargo_funcao... OK
  [ERROR] Falha ao processar tab_10_agente_publico: <mensagem>
  ```
- **Um arquivo de log por dia**: `execon_2026-06-01.log`
- **Limpeza automática**: arquivos de log com mais de 30 dias são deletados a cada execução

---

## Design — Configurações no App + Segurança de Senhas (v0.5)

### Problema
Hoje o app depende de um arquivo `.env` manual ao lado do `.exe` para configurações, e senhas ficam em plaintext no `profiles.json`. O usuário precisa editar arquivos de texto para configurar o app.

### Onde cada dado fica armazenado

```
C:\Users\usuario\AppData\Local\ExeCon\ExeCon\   ← via platformdirs
  ├── config.json      ← configurações gerais (sem dados sensíveis)
  └── profiles.json    ← perfis de banco (sem senhas)

Windows Credential Manager                       ← via keyring
  └── ExeCon / Homologação Empresa  ← senha do perfil
  └── ExeCon / TJ Produção          ← senha do perfil
```

### config.json — estrutura
```json
{
  "csv_folder": "csvs",
  "scripts_folder": "scripts",
  "log_folder": "logs",
  "log_retention_days": 30,
  "tamanho_lote": 10000
}
```

### Nova aba Configurações
```
[ ▶ Carga ] [ ⬆ Extração ] [ ⬇ Importação ] [ ⚙ Configurações ]
├─────────────────────────────────────────────────────┤
│  ╔═ Pastas ═══════════════════════════════════════╗  │
│  ║  Pasta CSV:     [ csvs/        ] [ ... ]       ║  │
│  ║  Pasta Scripts: [ scripts/     ] [ ... ]       ║  │
│  ║  Pasta Logs:    [ logs/        ] [ ... ]       ║  │
│  ╚═══════════════════════════════════════════════╝  │
│  ╔═ Processamento ════════════════════════════════╗  │
│  ║  Tamanho do lote:      [ 10000 ]               ║  │
│  ║  Retenção de logs:     [ 30    ] dias          ║  │
│  ╚═══════════════════════════════════════════════╝  │
│                    [ Salvar ]                        │
│  ✔  Configurações salvas.                           │
└─────────────────────────────────────────────────────┘
```

### Segurança das senhas
- **Salvar perfil:** dados em `profiles.json` + senha no Windows Credential Manager
- **Carregar perfil:** lê JSON + busca senha no Credential Manager
- **Excluir perfil:** remove de ambos
- **Fallback:** se `keyring` não disponível (ex: PyInstaller sem hidden-import correto), usa `cryptography` com chave derivada do nome da máquina — nunca plaintext

### Novos arquivos em v0.5
```
src/
├── settings.py      ← gerencia config.json via platformdirs
├── credentials.py   ← gerencia senhas via keyring + fallback cryptography
```

### Impacto nas classes existentes
- `profiles.py` — atualizado para usar `credentials.py` ao salvar/carregar senhas
- `app.py` — nova aba Configurações + remoção da dependência do `.env` para settings
- `config.py` — substituído por `settings.py`
- `loader.py`, `extrator.py` — leem configurações via `settings.py` em vez de `os.getenv()`

---

## Design — Extração via Scripts SQL (v0.6)


### Problema
Scripts SQL do projeto possuem CTEs, subqueries correlacionadas, múltiplos JOINs e lógica complexa de negócio que não podem ser substituídos por um simples `SELECT * FROM tabela`. O extrator atual só suporta extração por tabela.

### Estrutura de arquivos esperada

```
scripts/                              ← pasta configurável no .env (SCRIPTS_FOLDER)
  tab_01_cargo_funcao.sql            ← nome = tabela destino no PostgreSQL
  tab_03_quadro_vagas.sql
  tab_10_agente_publico.sql
  tab_14_dados_vinculo_ativo.sql
  ...
```

### Convenção de nomenclatura dos scripts

| Arquivo | Tabela destino gerada |
|---|---|
| `tab_01_cargo_funcao.sql` | `tab_01_cargo_funcao` |
| `tab_10_agente_publico.sql` | `tab_10_agente_publico` |

O nome da tabela é o nome do arquivo sem a extensão `.sql` — sem timestamp, sem sufixo de lote.

### Comentários opcionais no script (metadados inline)

```sql
-- TIMEOUT: 600
-- DESCRIPTION: Extrai cargos e funções públicas com histórico de atos

WITH T_CARGOFUNCAO AS (
  ...
)
SELECT ...
```

| Comentário | Efeito |
|---|---|
| `-- TIMEOUT: N` | Timeout da query em segundos (padrão: 300) |
| `-- DESCRIPTION: texto` | Descrição exibida na interface |

### Fluxo de execução

```
1. Lê .sql da pasta de scripts
2. Injeta SET NOCOUNT ON no início (evita erro de múltiplos resultsets)
3. Conecta no banco de origem (SQL Server ou PostgreSQL)
4. Executa o script com timeout configurado
5. Lê resultado em lotes via cursor.fetchmany(TAMANHO_LOTE)
6. Cada lote gera um arquivo: tab_01_cargo_funcao_lote001_<timestamp>.csv
7. Salva estado de retomada após cada lote
8. Ao finalizar: todos os lotes disponíveis para a Aba Carga
```

### Diferença entre extração por tabela e por script

| | Por tabela | Por script |
|---|---|---|
| Fonte | `SELECT * FROM schema.tabela` | Arquivo `.sql` customizado |
| Paginação | Keyset (PK) ou OFFSET | `cursor.fetchmany()` |
| Retomada | Por último ID ou offset | Por número de lote |
| Parâmetros | N/A | Opção A: hardcoded no .sql / Opção B (futura): injetados pelo app |
| Tabela destino | Nome da tabela selecionada | Nome do arquivo `.sql` |

### Decisão de design: Opção A vs B

**Opção A (implementada em v0.5):** filtros e parâmetros são editados diretamente no arquivo `.sql`. O app executa o script como está, sem modificação.

**Opção B (futura):** o app detecta placeholders no script (ex: `{data_inicio}`, `{cd_empresa}`) e exibe campos na interface para o usuário preencher antes de executar. Os valores são injetados via `cursor.execute(sql, params)` — sem SQL injection.

A arquitetura de v0.5 já prevê a Opção B: o módulo `script_runner.py` receberá um dicionário `params={}` que hoje é sempre vazio, mas poderá ser populado pela interface no futuro.

### Novos arquivos em v0.5

```
src/
├── script_runner.py     ← executa .sql e exporta resultado em lotes para CSV
connectors/
├── base.py              ← adiciona método executar_script()
├── postgres.py          ← implementação para PostgreSQL
├── sqlserver.py         ← implementação para SQL Server (SET NOCOUNT ON automático)
```

### Interface — nova sub-aba dentro de Extração

```
[ ▶ Carga ]  [ ⬆ Extração ]  [ ⬇ Importação ]
                    |
         [ Tabelas ]  [ Scripts ]
```

**Aba Scripts:**
```
┌─ Conexão de Origem ──────────────────────────────────┐
│  Banco:  [ TJ Produção (SQL Server)  ▼ ]             │
└──────────────────────────────────────────────────────┘

┌─ Scripts disponíveis ────────────────────────────────┐
│  Pasta: [ scripts/          ] [ ... ]                 │
│  [ Carregar lista ]                                   │
│                                                       │
│  ☑  tab_01_cargo_funcao      (600s timeout)          │
│  ☑  tab_10_agente_publico    (300s timeout)          │
│  ☐  tab_03_quadro_vagas      (300s timeout)          │
│                                                       │
│  ☑ Selecionar todos                                   │
└──────────────────────────────────────────────────────┘

             [ ⬆ Executar Scripts ]
  ⟳ tab_10_agente_publico — lote 12 (120.000 registros)
```

---

## Status das Fases

| Fase | Descrição | Status |
|---|---|---|
| Fase 2 | Carga CSV → PostgreSQL (linha de comando) | ✅ Concluída e testada |
| Fase 3 | Interface gráfica + geração do .exe | ✅ Concluída |
| Fase 4 | Sistema de perfis de conexão | ✅ Concluída (v0.2) |
| Fase 1 | Extração automática + visual reformulado | ✅ Concluída (v0.3) |
| Fase 5 | Configurações no app + segurança de senhas | ✅ Concluída (v0.5) |
| Fase 6 | Extração via scripts SQL complexos | ✅ Concluída (v0.6) |
| Fase 7 | Robustez, qualidade e documentação de melhorias | ✅ Concluída (v0.7) |
| Fase 1 | Exportação automática do banco de produção do TJ | ⏳ Fora do escopo por ora |

---

## Testes

### Cobertura
| Suite | Testes | O que cobre |
|---|---|---|
| `TestDerivarNomeTabela` | 5 | Derivação do nome da tabela a partir do nome do arquivo |
| `TestListarCsvs` | 5 | Leitura da pasta: inexistente, vazia, sem CSV, ordenação |
| `TestLerCsv` | 5 | Encoding UTF-8 e Latin-1, campos vazios, arquivo inexistente |
| `TestLogger` | 2 | Criação do arquivo de log e limpeza de logs antigos |
| `TestBancoDados` *(integração)* | 7 | Conexão, criação de schema/tabela, delete e insert |
| `TestCargaCompleta` *(integração)* | 2 | Carga end-to-end com CSVs reais e erro de pasta inexistente |

### Como executar
```bash
# Unitários — rápido (~0.4s), não exige banco
pytest tests/test_execon.py -v -m "not integracao"

# Integração — exige banco e leva ~7min (carrega os CSVs reais)
pytest tests/test_execon.py -v -m integracao

# Todos os testes
pytest tests/test_execon.py -v
```

---

## Entrega e Deploy

### Estrutura final do projeto
```
ExeCon/
├── PROJETO.md              ← documentação completa
├── .env                    ← credenciais (NÃO versionar)
├── .env.example            ← template para novos ambientes
├── requirements.txt        ← dependências Python
├── pytest.ini              ← configuração dos testes
├── build.bat               ← gera o ExeCon.exe (rodar no Windows)
├── csvs/                   ← arquivos CSV exportados
├── logs/                   ← logs diários (gerados automaticamente)
├── tests/
│   └── test_execon.py      ← 26 testes unitários e de integração
└── src/
    ├── main.py             ← ponto de entrada
    ├── app.py              ← interface gráfica (CustomTkinter)
    ├── loader.py           ← lógica de carga CSV → PostgreSQL
    ├── logger.py           ← log diário em arquivo
    └── config.py           ← leitura do .env
```

---

### Opção 1 — Rodar via Python (desenvolvimento)

**Pré-requisitos:**
- Python 3.8+
- Acesso de rede ao PostgreSQL

```bash
pip install -r requirements.txt
python src/main.py
```

---

### Opção 2 — Gerar o executável .exe (Windows)

**Pré-requisitos:**
- Python 3.8+ instalado no Windows
- Dependências instaladas: `pip install -r requirements.txt`

**Passos:**
1. Abrir o terminal na pasta `ExeCon/`
2. Executar `build.bat` (duplo clique ou via terminal)
3. O arquivo `dist/ExeCon.exe` será gerado (~20-30 MB)

---

### Opção 3 — Distribuir o .exe para outro computador

Copiar para a máquina destino apenas estes itens:

```
📁 (pasta de sua escolha)
├── ExeCon.exe       ← gerado pelo build.bat
├── .env             ← credenciais do banco
└── csvs/            ← pasta com os arquivos CSV
    ├── tab_01_cargo_funcao_XXXX.csv
    └── ...
```

**Não é necessário instalar Python ou nenhuma dependência na máquina destino.**

---

### Atualizar os CSVs (procedimento manual — Fase 1)

Enquanto a exportação automática não está implementada, o procedimento é:

1. Conectar no PostgreSQL de produção do TJ (esfinge TJ, schema `dados`)
2. Exportar cada tabela para CSV com o padrão de nome:
   ```
   <nome_tabela>_<YYYYMMDDHHMI>.csv
   ```
   Exemplo: `tab_10_agente_publico_202606011109.csv`
3. Substituir os arquivos na pasta `csvs/`
4. Abrir o `ExeCon.exe` e clicar em **Iniciar Carga**

---

### Credenciais — banco de homologação atual

| Campo | Valor |
|---|---|
| Host | `204.216.184.244` |
| Porta | `5432` |
| Banco | `sfinge` |
| Schema | `dados` |
| Usuário | `postgres` |
| Senha | *(ver `.env`)* |

> Para alterar as credenciais sem precisar recompilar o `.exe`, edite o arquivo `.env`
> ou use a aba **Configurações** dentro da própria aplicação e clique em **Salvar**.
