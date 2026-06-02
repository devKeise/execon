from .postgres import ConectorPostgreSQL
from .sqlserver import ConectorSQLServer

_CONECTORES = {
    'postgresql': ConectorPostgreSQL,
    'sqlserver':  ConectorSQLServer,
}


def obter_conector(tipo):
    cls = _CONECTORES.get(tipo)
    if cls is None:
        raise ValueError(f"Tipo de banco não suportado: '{tipo}'. Disponíveis: {list(_CONECTORES)}")
    return cls()
