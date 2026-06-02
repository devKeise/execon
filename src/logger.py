import logging
import os
from datetime import datetime, timedelta

import settings as _settings


def _log_folder():
    return _settings.get('log_folder') or 'logs'


def _retention_days():
    return int(_settings.get('log_retention_days') or 30)


def setup_logger():
    log_folder = _log_folder()
    os.makedirs(log_folder, exist_ok=True)
    _limpar_logs_antigos()

    log_file = os.path.join(log_folder, f"execon_{datetime.now().strftime('%Y-%m-%d')}.log")

    logger = logging.getLogger('execon')
    logger.setLevel(logging.INFO)

    formatter = logging.Formatter(
        fmt='%(asctime)s [%(levelname)s] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


def _limpar_logs_antigos():
    log_folder = _log_folder()
    if not os.path.exists(log_folder):
        return
    limite = datetime.now() - timedelta(days=_retention_days())
    for arquivo in os.listdir(log_folder):
        if arquivo.startswith('execon_') and arquivo.endswith('.log'):
            caminho = os.path.join(log_folder, arquivo)
            try:
                if datetime.fromtimestamp(os.path.getmtime(caminho)) < limite:
                    os.remove(caminho)
            except OSError:
                pass
