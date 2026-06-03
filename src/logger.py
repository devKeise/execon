"""
Sistema de logs em três camadas:
  execucao/  — o que aconteceu (INFO, rotação 30 dias)
  auditoria/ — quem acessou o quê (INFO, append-only, nunca apagar)
  debug/     — tudo com timing (DEBUG, rotação 7 dias, só quando debug_mode=True)

Uso:
    from logger import log_exec, log_audit, nova_execucao, registrar_auditoria, setup_logger
"""

import hashlib
import logging
import logging.handlers
import os
import re
import uuid
from contextvars import ContextVar
from datetime import datetime, timedelta
from pathlib import Path

import settings as _settings

_correlation_id: ContextVar[str] = ContextVar('correlation_id', default='-')

log_exec  = logging.getLogger('execon')
log_audit = logging.getLogger('execon.auditoria')


# ── Filtros ───────────────────────────────────────────────────────────────────

class CorrelationIdFilter(logging.Filter):
    def filter(self, record):
        record.correlation_id = _correlation_id.get()
        return True


class SensitiveDataFilter(logging.Filter):
    _PATTERNS = [
        (re.compile(r'(PWD|Password|password|senha)=([^;}\s\'"]+)', re.IGNORECASE), r'\1=***'),
        (re.compile(r'(://[^:]+:)([^@]+)(@)', re.IGNORECASE), r'\1***\3'),
        (re.compile(r'\b\d{11}\b'), '***CPF***'),
    ]

    def filter(self, record):
        msg = record.getMessage()
        for pattern, replacement in self._PATTERNS:
            msg = pattern.sub(replacement, msg)
        record.msg = msg
        record.args = ()
        return True


# ── API pública ───────────────────────────────────────────────────────────────

def nova_execucao() -> str:
    """Gera novo correlation ID. Chamar no início de cada operação de pipeline."""
    run_id = uuid.uuid4().hex[:6]
    _correlation_id.set(run_id)
    return run_id


def correlation_id() -> str:
    return _correlation_id.get()


def registrar_auditoria(evento: str, **campos):
    """Grava entrada no log de auditoria. Campos são pares chave=valor."""
    partes = '\t'.join(f'{k}={v}' for k, v in campos.items())
    log_audit.info(f'{evento}\t{partes}')


def sha256_arquivo(caminho: str) -> str:
    """Retorna os primeiros 16 chars do SHA-256 de um arquivo."""
    h = hashlib.sha256()
    with open(caminho, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()[:16]


# ── Setup ─────────────────────────────────────────────────────────────────────

def setup_logger(debug_mode: bool = False):
    log_dir = Path(_settings.get('log_folder') or 'logs')

    for subdir in ('execucao', 'auditoria', 'debug'):
        (log_dir / subdir).mkdir(parents=True, exist_ok=True)

    _limpar_logs_antigos(log_dir, debug_mode)

    fmt_exec  = '%(asctime)s [%(correlation_id)s] %(levelname)-8s %(name)s — %(message)s'
    fmt_audit = '%(asctime)s\t%(message)s'
    fmt_debug = '%(asctime)s.%(msecs)03d [%(correlation_id)s] %(levelname)-5s %(name)s — %(message)s'

    corr_filter = CorrelationIdFilter()
    sens_filter = SensitiveDataFilter()

    # Remove handlers anteriores para evitar duplicação em re-chamadas
    for handler in log_exec.handlers[:]:
        log_exec.removeHandler(handler)
    for handler in log_audit.handlers[:]:
        log_audit.removeHandler(handler)

    # --- Log de Execução ---
    h_exec = logging.handlers.TimedRotatingFileHandler(
        log_dir / 'execucao' / 'execucao.log',
        when='midnight', backupCount=30, encoding='utf-8'
    )
    h_exec.setFormatter(logging.Formatter(fmt_exec, datefmt='%Y-%m-%d %H:%M:%S'))
    h_exec.addFilter(corr_filter)
    h_exec.addFilter(sens_filter)
    h_exec.setLevel(logging.INFO)
    log_exec.addHandler(h_exec)
    log_exec.setLevel(logging.DEBUG if debug_mode else logging.INFO)
    log_exec.propagate = False

    # --- Log de Auditoria ---
    h_audit = logging.FileHandler(
        log_dir / 'auditoria' / 'auditoria.log', mode='a', encoding='utf-8'
    )
    h_audit.setFormatter(logging.Formatter(fmt_audit, datefmt='%Y-%m-%dT%H:%M:%SZ'))
    h_audit.setLevel(logging.INFO)
    log_audit.addHandler(h_audit)
    log_audit.propagate = False
    log_audit.setLevel(logging.INFO)

    # --- Log de Debug (só se ativo) ---
    if debug_mode:
        h_debug = logging.handlers.TimedRotatingFileHandler(
            log_dir / 'debug' / 'debug.log',
            when='midnight', backupCount=7, encoding='utf-8'
        )
        h_debug.setFormatter(logging.Formatter(fmt_debug, datefmt='%Y-%m-%d %H:%M:%S'))
        h_debug.addFilter(corr_filter)
        h_debug.addFilter(sens_filter)
        h_debug.setLevel(logging.DEBUG)
        log_exec.addHandler(h_debug)


def _limpar_logs_antigos(log_dir: Path, debug_mode: bool):
    retention = int(_settings.get('log_retention_days') or 30)
    _limpar_pasta(log_dir / 'execucao', dias=retention)
    _limpar_pasta(log_dir / 'debug',    dias=7)
    # auditoria: nunca limpar automaticamente


def _limpar_pasta(pasta: Path, dias: int):
    if not pasta.exists():
        return
    limite = datetime.now() - timedelta(days=dias)
    for arquivo in pasta.iterdir():
        # captura execucao.log e arquivos rotacionados (execucao.log.2024-01-01)
        if arquivo.is_file() and ('.log' in arquivo.name):
            try:
                if datetime.fromtimestamp(arquivo.stat().st_mtime) < limite:
                    arquivo.unlink()
            except OSError:
                pass
