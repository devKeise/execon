import json
import os
from pathlib import Path

import platformdirs

APP_NAME   = "ExeCon"
APP_AUTHOR = "Intellig"

_CONFIG_DIR  = Path(platformdirs.user_config_dir(APP_NAME, APP_AUTHOR))
_CONFIG_FILE = _CONFIG_DIR / "config.json"

_DEFAULTS = {
    "csv_folder":          "",
    "scripts_folder":      "",
    "log_folder":          "logs",
    "log_retention_days":  30,
    "tamanho_lote":        10000,
    "debug_mode":          False,
}


def config_dir() -> Path:
    return _CONFIG_DIR


def carregar() -> dict:
    if not _CONFIG_FILE.exists():
        return dict(_DEFAULTS)
    try:
        with open(_CONFIG_FILE, 'r', encoding='utf-8') as f:
            dados = json.load(f)
        return {**_DEFAULTS, **dados}
    except (json.JSONDecodeError, OSError):
        return dict(_DEFAULTS)


def salvar(config: dict):
    _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = str(_CONFIG_FILE) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    os.replace(tmp, str(_CONFIG_FILE))


def get(chave: str):
    return carregar().get(chave, _DEFAULTS.get(chave))
