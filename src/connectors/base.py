from abc import ABC, abstractmethod


class ConectorBase(ABC):

    @abstractmethod
    def conectar(self, perfil): pass

    @abstractmethod
    def iniciar_snapshot(self, conn):
        """Inicia modo de leitura consistente (snapshot isolation)."""

    @abstractmethod
    def listar_schemas(self, conn): pass

    @abstractmethod
    def listar_tabelas(self, conn, schema): pass

    @abstractmethod
    def obter_chave_primaria(self, conn, schema, tabela):
        """Retorna lista com o(s) nome(s) da(s) coluna(s) PK, ou [] se não houver."""

    @abstractmethod
    def exportar_lote_keyset(self, conn, schema, tabela, coluna_pk, ultimo_valor, tamanho):
        """Busca até `tamanho` registros onde pk > ultimo_valor. Retorna (colunas, registros)."""

    @abstractmethod
    def exportar_lote_offset(self, conn, schema, tabela, offset, tamanho):
        """Busca `tamanho` registros a partir de `offset`. Retorna (colunas, registros)."""

    @abstractmethod
    def exportar_tabela(self, conn, schema, tabela):
        """Exporta a tabela inteira de uma vez. Retorna (colunas, registros)."""

    @abstractmethod
    def fechar(self, conn): pass

    @staticmethod
    def mensagem_erro(e):
        msg = str(e).lower()
        if 'password' in msg or 'authentication' in msg or 'login failed' in msg:
            return "Usuário ou senha incorretos."
        if 'could not translate host name' in msg or 'name or service not known' in msg or 'no such host' in msg:
            return "Host não encontrado. Verifique o endereço informado."
        if 'connection refused' in msg or 'could not connect' in msg:
            return "Conexão recusada. Verifique o Host e a Porta."
        if 'database' in msg and ('does not exist' in msg or 'not found' in msg):
            return "Banco de dados não encontrado. Verifique o nome do banco."
        if 'timeout' in msg or 'timed out' in msg:
            return "Tempo esgotado. Verifique o Host e o acesso à rede."
        if 'ssl' in msg:
            return "Erro de SSL. Verifique as configurações de segurança do servidor."
        if 'driver' in msg:
            return "Driver ODBC não encontrado. Instale o 'ODBC Driver for SQL Server'."
        return f"Erro de conexão: {e}"
