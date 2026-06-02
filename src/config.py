import os
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

CSV_FOLDER         = os.getenv('CSV_FOLDER', 'csvs')
LOG_FOLDER         = os.getenv('LOG_FOLDER', 'logs')
LOG_RETENTION_DAYS = int(os.getenv('LOG_RETENTION_DAYS', 30))
TAMANHO_LOTE       = int(os.getenv('TAMANHO_LOTE', 10000))
