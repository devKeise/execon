# ExeCon — Executor de Carga de Dados

## Histórico de Versões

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
- [ ] Arquivo `.env` na mesma pasta do `ExeCon.exe`
- [ ] Pasta `csvs/` na mesma pasta do `ExeCon.exe`
- [ ] Acesso de rede ao PostgreSQL de homologação da empresa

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

## Status das Fases

| Fase | Descrição | Status |
|---|---|---|
| Fase 2 | Carga CSV → PostgreSQL (linha de comando) | ✅ Concluída e testada |
| Fase 3 | Interface gráfica + geração do .exe | ✅ Concluída |
| Fase 4 | Sistema de perfis de conexão | ✅ Concluída (v0.2) |
| Fase 1 | Extração automática + visual reformulado | ✅ Concluída (v0.3) |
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
