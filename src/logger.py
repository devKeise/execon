import logging
import os
from datetime import datetime, timedelta

from config import LOG_FOLDER, LOG_RETENTION_DAYS


def setup_logger():
    os.makedirs(LOG_FOLDER, exist_ok=True)
    _limpar_logs_antigos()

    log_file = os.path.join(LOG_FOLDER, f"execon_{datetime.now().strftime('%Y-%m-%d')}.log")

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
    if not os.path.exists(LOG_FOLDER):
        return
    limite = datetime.now() - timedelta(days=LOG_RETENTION_DAYS)
    for arquivo in os.listdir(LOG_FOLDER):
        if arquivo.startswith('execon_') and arquivo.endswith('.log'):
            caminho = os.path.join(LOG_FOLDER, arquivo)
            try:
                if datetime.fromtimestamp(os.path.getmtime(caminho)) < limite:
                    os.remove(caminho)
            except OSError:
                pass
