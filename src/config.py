"""Shim de compatibilidade — lê configurações via settings.py."""
import settings as _s

_cfg = _s.carregar()

CSV_FOLDER         = _cfg['csv_folder']
SCRIPTS_FOLDER     = _cfg['scripts_folder']
LOG_FOLDER         = _cfg['log_folder']
LOG_RETENTION_DAYS = int(_cfg['log_retention_days'])
TAMANHO_LOTE       = int(_cfg['tamanho_lote'])
