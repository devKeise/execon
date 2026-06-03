import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

import customtkinter as ctk
import settings
from logger import setup_logger
from app import ExeConApp

if __name__ == '__main__':
    setup_logger(debug_mode=bool(settings.get('debug_mode')))
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    app = ExeConApp()
    app.mainloop()
