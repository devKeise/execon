import logging
import os
import queue
import threading
from tkinter import filedialog

import customtkinter as ctk

import profiles
import settings
import credentials
from connectors import obter_conector

APP_VERSION = "v0.9"
TIPOS_BANCO = ["postgresql", "sqlserver"]
LABELS_TIPO = {"postgresql": "PostgreSQL", "sqlserver": "SQL Server"}


# ──────────────────────────────────────────────────────────────────────────────
# Helpers visuais
# ──────────────────────────────────────────────────────────────────────────────

def _card(parent, **kwargs):
    return ctk.CTkFrame(parent, corner_radius=10, border_width=1,
                        border_color=("gray70", "gray30"), **kwargs)


def _titulo(parent, text, **kwargs):
    return ctk.CTkLabel(parent, text=text, font=ctk.CTkFont(size=13, weight="bold"), **kwargs)


def _separador(parent, **kw):
    return ctk.CTkFrame(parent, height=1, fg_color=("gray70", "gray35"), **kw)


# ──────────────────────────────────────────────────────────────────────────────
# App principal
# ──────────────────────────────────────────────────────────────────────────────

class ExeConApp(ctk.CTk):

    def __init__(self):
        super().__init__()
        self.title("ExeCon")
        self.geometry("820x640")
        self.resizable(False, False)

        # Estado — origens
        self._origens = profiles.carregar_origens()
        self._idx_origem = 0 if self._origens else -1

        # Estado — destinos
        self._destinos = profiles.carregar_destinos()
        self._idx_destino = 0 if self._destinos else -1

        # Estado — aba Carga
        self._origem_carga = self._origens[0]['nome'] if self._origens else None
        self._destino_carga = self._destinos[0]['nome'] if self._destinos else None

        # Estado — exportação
        self._conn_extracao = None
        self._conector_extracao = None
        self._vars_tabelas = {}
        self._vars_scripts = {}

        self._log_queue = queue.Queue()
        self._setup_log_handler()
        self._build_ui()
        self._sincronizar_carga()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_header()

        self.tabview = ctk.CTkTabview(self, corner_radius=10)
        self.tabview.grid(row=1, column=0, padx=16, pady=(0, 16), sticky="nsew")
        self.tabview.add("  ▶  Carga  ")
        self.tabview.add("  ⬇  Extração  ")
        self.tabview.add("  ⬆  Importação  ")
        self.tabview.add("  ⚙  Configurações  ")

        self._build_aba_carga()
        self._build_aba_extracao()
        self._build_aba_importacao()
        self._build_aba_configuracoes()

    def _build_header(self):
        header = ctk.CTkFrame(self, corner_radius=0, height=52,
                              fg_color=("gray85", "gray20"))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        header.grid_propagate(False)

        ctk.CTkLabel(
            header, text="  ExeCon — Executor de Carga de Dados",
            font=ctk.CTkFont(size=15, weight="bold"), anchor="w"
        ).grid(row=0, column=0, sticky="w", padx=16, pady=14)

        ctk.CTkLabel(
            header, text=f"{APP_VERSION}  ",
            font=ctk.CTkFont(size=11), text_color=("gray50", "gray60"), anchor="e"
        ).grid(row=0, column=1, sticky="e", padx=16)

    # ── Aba Carga ─────────────────────────────────────────────────────────────

    def _build_aba_carga(self):
        tab = self.tabview.tab("  ▶  Carga  ")
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(6, weight=1)

        # Card Pasta CSV — row 0
        card_pasta = _card(tab)
        card_pasta.grid(row=0, column=0, sticky="ew", pady=(8, 6))
        card_pasta.grid_columnconfigure(1, weight=1)

        _titulo(card_pasta, "  Pasta CSV").grid(
            row=0, column=0, columnspan=3, sticky="w", padx=12, pady=(10, 4))
        ctk.CTkLabel(card_pasta, text="Pasta:", anchor="e").grid(
            row=1, column=0, padx=(12, 8), pady=(0, 10), sticky="e")
        frame_pasta = ctk.CTkFrame(card_pasta, fg_color="transparent")
        frame_pasta.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(0, 10), padx=(0, 12))
        frame_pasta.grid_columnconfigure(0, weight=1)
        self.entry_pasta = ctk.CTkEntry(frame_pasta, placeholder_text="Selecione a pasta com os arquivos CSV...")
        csv_salvo = settings.get('csv_folder') or ''
        if csv_salvo:
            self.entry_pasta.insert(0, csv_salvo)
        self.entry_pasta.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkButton(
            frame_pasta, text="...", width=36, command=self._selecionar_pasta
        ).grid(row=0, column=1)

        # Card Banco Destino — row 1
        card_dest = _card(tab)
        card_dest.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        card_dest.grid_columnconfigure(1, weight=1)

        _titulo(card_dest, "  Banco Destino").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 4))
        ctk.CTkLabel(card_dest, text="Banco:", anchor="e").grid(
            row=1, column=0, padx=(12, 8), pady=(0, 10), sticky="e")
        self._opt_destino = ctk.CTkOptionMenu(
            card_dest, command=self._ao_mudar_destino_carga)
        self._opt_destino.grid(row=1, column=1, sticky="w", pady=(0, 10))

        # Card Banco Origem (opcional) — row 2
        card_orig = _card(tab)
        card_orig.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        card_orig.grid_columnconfigure(1, weight=1)

        _titulo(card_orig, "  Banco Origem (opcional)").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 4))
        ctk.CTkLabel(
            card_orig,
            text="Usado apenas para rastreabilidade — não é necessário para carregar CSVs.",
            text_color="gray55", anchor="w", font=ctk.CTkFont(size=11)
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 4))
        ctk.CTkLabel(card_orig, text="Banco:", anchor="e").grid(
            row=2, column=0, padx=(12, 8), pady=(0, 10), sticky="e")
        self._opt_origem = ctk.CTkOptionMenu(
            card_orig, command=lambda v: setattr(self, '_origem_carga', v))
        self._opt_origem.grid(row=2, column=1, sticky="w", pady=(0, 10))

        # Aviso de configuração pendente — row 3 (linha própria, sem sobreposição)
        self._lbl_sem_perfil_carga = ctk.CTkLabel(tab, text="", text_color="orange", anchor="w")
        self._lbl_sem_perfil_carga.grid(row=3, column=0, sticky="ew", padx=4, pady=(2, 0))

        # Botão principal — row 4 (separado do label de aviso)
        self.btn_iniciar = ctk.CTkButton(
            tab, text="▶  Iniciar Carga", height=42, width=220,
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._iniciar_carga
        )
        self.btn_iniciar.grid(row=4, column=0, pady=6)

        # Barra de progresso — row 5
        self.progressbar_carga = ctk.CTkProgressBar(tab)
        self.progressbar_carga.set(0)
        self.progressbar_carga.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(0, 4))

        # Log — row 6 (expande)
        self.log_box = ctk.CTkTextbox(tab, font=("Courier New", 11), wrap="none")
        self.log_box.grid(row=6, column=0, sticky="nsew", pady=(0, 6))
        # Permite seleção e cópia (Ctrl+C, Ctrl+A) mas bloqueia digitação
        self.log_box._textbox.bind(
            "<Key>",
            lambda e: "break" if not (e.state & 4) else None
        )

        # Status — row 7
        self.lbl_status = ctk.CTkLabel(tab, text="Aguardando.", anchor="w",
                                       font=ctk.CTkFont(size=12))
        self.lbl_status.grid(row=7, column=0, sticky="ew", pady=(0, 4))

    # ── Aba Extração ──────────────────────────────────────────────────────────

    def _build_aba_extracao(self):
        tab = self.tabview.tab("  ⬇  Extração  ")
        tab.grid_columnconfigure(1, weight=1)
        tab.grid_rowconfigure(0, weight=1)

        # Painel esquerdo
        frame_esq = ctk.CTkFrame(tab, width=185, corner_radius=10)
        frame_esq.grid(row=0, column=0, sticky="nsew", padx=(0, 10), pady=4)
        frame_esq.grid_propagate(False)
        frame_esq.grid_rowconfigure(1, weight=1)
        frame_esq.grid_columnconfigure(0, weight=1)

        _titulo(frame_esq, "  Conexões de Origem").grid(row=0, column=0, sticky="w", padx=8, pady=(10, 4))

        self._frame_lista_orig = ctk.CTkScrollableFrame(frame_esq, fg_color="transparent")
        self._frame_lista_orig.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 4))
        self._frame_lista_orig.grid_columnconfigure(0, weight=1)

        ctk.CTkButton(frame_esq, text="+ Nova Conexão", height=32,
                      command=self._novo_origem).grid(row=2, column=0, sticky="ew", padx=8, pady=8)

        # Painel direito — rolável para acomodar configuração + sub-tabs
        frame_dir = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        frame_dir.grid(row=0, column=1, sticky="nsew", pady=4)
        frame_dir.grid_columnconfigure(0, weight=1)

        # Card configuração
        card_cfg = _card(frame_dir)
        card_cfg.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        card_cfg.grid_columnconfigure(1, weight=1)

        _titulo(card_cfg, "  Configuração").grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 6))

        campos_orig = [
            ("Tipo:",    "tipo",    False),
            ("Nome:",    "nome",    False),
            ("Host:",    "host",    False),
            ("Porta:",   "porta",   False),
            ("Banco:",   "banco",   False),
            ("Schema:",  "schema",  False),
            ("Usuário:", "usuario", False),
            ("Senha:",   "senha",   True),
        ]
        self._entries_orig = {}
        for i, (label, key, is_pw) in enumerate(campos_orig):
            ctk.CTkLabel(card_cfg, text=label, anchor="e").grid(
                row=i + 1, column=0, padx=(12, 8), pady=4, sticky="e")
            if key == 'tipo':
                w = ctk.CTkOptionMenu(card_cfg, values=list(LABELS_TIPO.values()),
                                      command=lambda v, k='tipo': None)
                w.set(LABELS_TIPO['postgresql'])
            else:
                w = ctk.CTkEntry(card_cfg, show="•" if is_pw else "")
            w.grid(row=i + 1, column=1, sticky="ew", pady=4, padx=(0, 12))
            self._entries_orig[key] = w

        frame_btns_orig = ctk.CTkFrame(card_cfg, fg_color="transparent")
        frame_btns_orig.grid(row=len(campos_orig) + 1, column=0, columnspan=2, pady=(8, 10))
        ctk.CTkButton(frame_btns_orig, text="Testar", width=90,
                      command=self._testar_origem).grid(row=0, column=0, padx=5)
        ctk.CTkButton(frame_btns_orig, text="Salvar", width=90,
                      command=self._salvar_origem).grid(row=0, column=1, padx=5)
        self.btn_excluir_orig = ctk.CTkButton(
            frame_btns_orig, text="Excluir", width=90,
            fg_color="#c0392b", hover_color="#922b21",
            command=self._excluir_origem)
        self.btn_excluir_orig.grid(row=0, column=2, padx=5)

        self.lbl_orig_status = ctk.CTkLabel(card_cfg, text="", anchor="center")
        self.lbl_orig_status.grid(row=len(campos_orig) + 2, column=0, columnspan=2, pady=(0, 8))

        # Sub-tabs: Tabelas | Scripts
        sub_tabs = ctk.CTkTabview(frame_dir, corner_radius=8, height=260)
        sub_tabs.grid(row=1, column=0, sticky="ew")
        sub_tabs.add("  Tabelas  ")
        sub_tabs.add("  Scripts  ")

        self._build_sub_tabelas(sub_tabs.tab("  Tabelas  "))
        self._build_sub_scripts(sub_tabs.tab("  Scripts  "))

        self._verificar_estado_pendente()
        self._sincronizar_origens()

    def _build_sub_tabelas(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        frame_schema = ctk.CTkFrame(tab, fg_color="transparent")
        frame_schema.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 4))
        frame_schema.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame_schema, text="Schema:", anchor="e").grid(
            row=0, column=0, padx=(0, 8), sticky="e")
        self._entry_schema_exp = ctk.CTkEntry(frame_schema, placeholder_text="dados")
        self._entry_schema_exp.grid(row=0, column=1, sticky="ew")
        self.btn_carregar_tabelas = ctk.CTkButton(
            frame_schema, text="Carregar tabelas", width=130,
            command=self._carregar_tabelas)
        self.btn_carregar_tabelas.grid(row=0, column=2, padx=(8, 0))

        # Cabeçalho de seleção (oculto até carregar)
        self._frame_sel_header = ctk.CTkFrame(tab, fg_color="transparent")
        self._frame_sel_header.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 4))
        self._var_todas = ctk.BooleanVar(value=False)
        self._chk_todas = ctk.CTkCheckBox(
            self._frame_sel_header, text="Selecionar todas",
            variable=self._var_todas, command=self._ao_mudar_selecionar_todas)
        self._chk_todas.pack(side="left")
        self.lbl_qtd_tabelas = ctk.CTkLabel(
            self._frame_sel_header, text="", text_color="gray60")
        self.lbl_qtd_tabelas.pack(side="right")
        self._frame_sel_header.grid_remove()

        # Lista de tabelas
        self._frame_tabelas = ctk.CTkScrollableFrame(tab, height=130)
        self._frame_tabelas.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 8))
        self._frame_tabelas.grid_columnconfigure(0, weight=1)

        self._lbl_placeholder_tabelas = ctk.CTkLabel(
            self._frame_tabelas,
            text="Informe o schema e clique em \"Carregar tabelas\" para listar as tabelas disponíveis.",
            text_color="gray55", wraplength=400, justify="center"
        )
        self._lbl_placeholder_tabelas.grid(row=0, column=0, pady=20, padx=10)

        # Ações
        frame_btn_exp = ctk.CTkFrame(tab, fg_color="transparent")
        frame_btn_exp.grid(row=3, column=0, pady=(0, 8))
        frame_btn_exp.grid_columnconfigure(0, weight=1)

        frame_acoes = ctk.CTkFrame(frame_btn_exp, fg_color="transparent")
        frame_acoes.grid(row=0, column=0)

        self.btn_exportar = ctk.CTkButton(
            frame_acoes, text="⬇  Exportar para CSV", height=38,
            font=ctk.CTkFont(size=13, weight="bold"),
            state="disabled", command=self._exportar_csv)
        self.btn_exportar.grid(row=0, column=0, padx=6)

        self.btn_retomar = ctk.CTkButton(
            frame_acoes, text="↺  Retomar extração anterior", height=38,
            fg_color=("#2980b9", "#1a6fa8"), hover_color=("#1f6391", "#155a8a"),
            command=self._retomar_extracao)
        self.btn_retomar.grid(row=0, column=1, padx=6)

        self.lbl_progresso_exp = ctk.CTkLabel(
            frame_btn_exp, text="", anchor="center", text_color="gray60")
        self.lbl_progresso_exp.grid(row=1, column=0, pady=(4, 0))

        self.lbl_exp_status = ctk.CTkLabel(frame_btn_exp, text="", anchor="center")
        self.lbl_exp_status.grid(row=2, column=0, pady=(2, 0))

    def _build_sub_scripts(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        # Seletor de pasta
        frame_pasta = ctk.CTkFrame(tab, fg_color="transparent")
        frame_pasta.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 4))
        frame_pasta.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame_pasta, text="Pasta scripts:", anchor="e").grid(
            row=0, column=0, padx=(0, 8))
        self._entry_pasta_scripts = ctk.CTkEntry(
            frame_pasta, placeholder_text="Selecione a pasta com os scripts .sql...")
        pasta_scripts = settings.get('scripts_folder') or ''
        if pasta_scripts:
            self._entry_pasta_scripts.insert(0, pasta_scripts)
        self._entry_pasta_scripts.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        ctk.CTkButton(
            frame_pasta, text="...", width=36,
            command=self._selecionar_pasta_scripts
        ).grid(row=0, column=2, padx=(0, 8))
        self.btn_carregar_scripts = ctk.CTkButton(
            frame_pasta, text="Carregar lista", width=120,
            command=self._carregar_scripts)
        self.btn_carregar_scripts.grid(row=0, column=3)

        # Cabeçalho de seleção (oculto até carregar)
        self._frame_sel_scripts_header = ctk.CTkFrame(tab, fg_color="transparent")
        self._frame_sel_scripts_header.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 4))
        self._var_todos_scripts = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            self._frame_sel_scripts_header, text="Selecionar todos",
            variable=self._var_todos_scripts, command=self._ao_selecionar_todos_scripts
        ).pack(side="left")
        self._lbl_qtd_scripts = ctk.CTkLabel(
            self._frame_sel_scripts_header, text="", text_color="gray60")
        self._lbl_qtd_scripts.pack(side="right")
        self._frame_sel_scripts_header.grid_remove()

        # Lista de scripts
        self._frame_scripts = ctk.CTkScrollableFrame(tab, height=130)
        self._frame_scripts.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 8))
        self._frame_scripts.grid_columnconfigure(0, weight=1)

        self._lbl_placeholder_scripts = ctk.CTkLabel(
            self._frame_scripts,
            text="Informe a pasta e clique em \"Carregar lista\" para listar os scripts disponíveis.",
            text_color="gray55", wraplength=380, justify="center"
        )
        self._lbl_placeholder_scripts.grid(row=0, column=0, pady=20, padx=10)

        # Ações
        frame_btn_scr = ctk.CTkFrame(tab, fg_color="transparent")
        frame_btn_scr.grid(row=3, column=0, pady=(0, 8))

        self.btn_executar_scripts = ctk.CTkButton(
            frame_btn_scr, text="⬇  Executar Scripts", height=38,
            font=ctk.CTkFont(size=13, weight="bold"),
            state="disabled", command=self._executar_scripts)
        self.btn_executar_scripts.pack(side="left", padx=6)

        self.lbl_progresso_scripts = ctk.CTkLabel(
            tab, text="", anchor="center", text_color="gray60")
        self.lbl_progresso_scripts.grid(row=4, column=0, pady=(0, 2))

        self.lbl_scripts_status = ctk.CTkLabel(tab, text="", anchor="center")
        self.lbl_scripts_status.grid(row=5, column=0, pady=(0, 4))

    # ── Aba Importação ────────────────────────────────────────────────────────

    def _build_aba_importacao(self):
        tab = self.tabview.tab("  ⬆  Importação  ")
        tab.grid_columnconfigure(1, weight=1)
        tab.grid_rowconfigure(0, weight=1)

        # Painel esquerdo
        frame_esq = ctk.CTkFrame(tab, width=185, corner_radius=10)
        frame_esq.grid(row=0, column=0, sticky="nsew", padx=(0, 10), pady=4)
        frame_esq.grid_propagate(False)
        frame_esq.grid_rowconfigure(1, weight=1)
        frame_esq.grid_columnconfigure(0, weight=1)

        _titulo(frame_esq, "  Conexões de Destino").grid(row=0, column=0, sticky="w", padx=8, pady=(10, 4))

        self._frame_lista_dest = ctk.CTkScrollableFrame(frame_esq, fg_color="transparent")
        self._frame_lista_dest.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 4))
        self._frame_lista_dest.grid_columnconfigure(0, weight=1)

        ctk.CTkButton(frame_esq, text="+ Nova Conexão", height=32,
                      command=self._novo_destino).grid(row=2, column=0, sticky="ew", padx=8, pady=8)

        # Painel direito
        frame_dir = ctk.CTkFrame(tab, fg_color="transparent")
        frame_dir.grid(row=0, column=1, sticky="nsew", pady=4)
        frame_dir.grid_columnconfigure(0, weight=1)

        card_cfg = _card(frame_dir)
        card_cfg.grid(row=0, column=0, sticky="ew")
        card_cfg.grid_columnconfigure(1, weight=1)

        _titulo(card_cfg, "  Configuração").grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 6))

        campos_dest = [
            ("Tipo:",    "tipo",    False),
            ("Nome:",    "nome",    False),
            ("Host:",    "host",    False),
            ("Porta:",   "porta",   False),
            ("Banco:",   "banco",   False),
            ("Schema:",  "schema",  False),
            ("Usuário:", "usuario", False),
            ("Senha:",   "senha",   True),
        ]
        self._entries_dest = {}
        for i, (label, key, is_pw) in enumerate(campos_dest):
            ctk.CTkLabel(card_cfg, text=label, anchor="e").grid(
                row=i + 1, column=0, padx=(12, 8), pady=5, sticky="e")
            if key == 'tipo':
                w = ctk.CTkOptionMenu(card_cfg, values=list(LABELS_TIPO.values()),
                                      command=lambda v, k='tipo': None)
                w.set(LABELS_TIPO['postgresql'])
            else:
                w = ctk.CTkEntry(card_cfg, show="•" if is_pw else "")
            w.grid(row=i + 1, column=1, sticky="ew", pady=5, padx=(0, 12))
            self._entries_dest[key] = w

        frame_btns_dest = ctk.CTkFrame(card_cfg, fg_color="transparent")
        frame_btns_dest.grid(row=len(campos_dest) + 1, column=0, columnspan=2, pady=(8, 10))
        ctk.CTkButton(frame_btns_dest, text="Testar", width=90,
                      command=self._testar_destino).grid(row=0, column=0, padx=5)
        ctk.CTkButton(frame_btns_dest, text="Salvar", width=90,
                      command=self._salvar_destino).grid(row=0, column=1, padx=5)
        self.btn_excluir_dest = ctk.CTkButton(
            frame_btns_dest, text="Excluir", width=90,
            fg_color="#c0392b", hover_color="#922b21",
            command=self._excluir_destino)
        self.btn_excluir_dest.grid(row=0, column=2, padx=5)

        self.lbl_dest_status = ctk.CTkLabel(card_cfg, text="", anchor="center")
        self.lbl_dest_status.grid(row=len(campos_dest) + 2, column=0, columnspan=2, pady=(0, 8))

        self._sincronizar_destinos()

    # ── Aba Configurações ─────────────────────────────────────────────────────

    def _build_aba_configuracoes(self):
        tab = self.tabview.tab("  ⚙  Configurações  ")
        tab.grid_columnconfigure(0, weight=1)

        cfg = settings.carregar()

        # Card Pastas
        card_pastas = _card(tab)
        card_pastas.grid(row=0, column=0, sticky="ew", pady=(8, 6))
        card_pastas.grid_columnconfigure(1, weight=1)

        _titulo(card_pastas, "  Pastas").grid(
            row=0, column=0, columnspan=3, sticky="w", padx=12, pady=(10, 6))

        pastas = [
            ("Pasta CSV:",     "csv_folder"),
            ("Pasta Scripts:", "scripts_folder"),
            ("Pasta Logs:",    "log_folder"),
        ]
        self._entries_cfg = {}
        for i, (label, key) in enumerate(pastas):
            ctk.CTkLabel(card_pastas, text=label, anchor="e").grid(
                row=i + 1, column=0, padx=(12, 8), pady=6, sticky="e")
            entry = ctk.CTkEntry(card_pastas)
            entry.insert(0, cfg.get(key, ''))
            entry.grid(row=i + 1, column=1, sticky="ew", pady=6)
            ctk.CTkButton(
                card_pastas, text="...", width=36,
                command=lambda k=key: self._selecionar_pasta_cfg(k)
            ).grid(row=i + 1, column=2, padx=(8, 12), pady=6)
            self._entries_cfg[key] = entry

        # Card Processamento
        card_proc = _card(tab)
        card_proc.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        card_proc.grid_columnconfigure(1, weight=1)

        _titulo(card_proc, "  Processamento").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 6))

        numericos = [
            ("Tamanho do lote:",      "tamanho_lote"),
            ("Retenção de logs (dias):", "log_retention_days"),
        ]
        for i, (label, key) in enumerate(numericos):
            ctk.CTkLabel(card_proc, text=label, anchor="e").grid(
                row=i + 1, column=0, padx=(12, 8), pady=6, sticky="e")
            entry = ctk.CTkEntry(card_proc, width=120)
            entry.insert(0, str(cfg.get(key, '')))
            entry.grid(row=i + 1, column=1, sticky="w", pady=6, padx=(0, 12))
            self._entries_cfg[key] = entry

        self._chk_debug_mode = ctk.CTkCheckBox(
            card_proc, text="Modo debug  (log detalhado em logs/debug/)")
        if cfg.get('debug_mode'):
            self._chk_debug_mode.select()
        self._chk_debug_mode.grid(
            row=len(numericos) + 1, column=0, columnspan=2,
            padx=12, pady=(2, 10), sticky="w")

        # Rodapé discreto de segurança
        ctk.CTkLabel(
            tab,
            text=f"Senhas: {credentials.backend_ativo()}",
            anchor="w", text_color="gray50",
            font=ctk.CTkFont(size=11)
        ).grid(row=2, column=0, sticky="w", padx=4, pady=(0, 4))

        # Botão salvar
        frame_btn = ctk.CTkFrame(tab, fg_color="transparent")
        frame_btn.grid(row=3, column=0, pady=(0, 4))
        ctk.CTkButton(
            frame_btn, text="Salvar", width=130, height=36,
            command=self._salvar_configuracoes
        ).pack(side="left", padx=8)
        self.lbl_cfg_status = ctk.CTkLabel(frame_btn, text="", width=250, anchor="w")
        self.lbl_cfg_status.pack(side="left")

    def _selecionar_pasta_cfg(self, chave: str):
        pasta = filedialog.askdirectory()
        if pasta:
            self._entries_cfg[chave].delete(0, "end")
            self._entries_cfg[chave].insert(0, pasta)

    def _salvar_configuracoes(self):
        for key in ('tamanho_lote', 'log_retention_days'):
            val = self._entries_cfg[key].get().strip()
            try:
                int(val)
            except ValueError:
                self.lbl_cfg_status.configure(
                    text=f"✘  '{key}' deve ser um número inteiro.", text_color="red")
                return

        nova_cfg = {k: e.get().strip() for k, e in self._entries_cfg.items()}
        nova_cfg['tamanho_lote']      = int(nova_cfg['tamanho_lote'])
        nova_cfg['log_retention_days'] = int(nova_cfg['log_retention_days'])
        nova_cfg['debug_mode']        = bool(self._chk_debug_mode.get())

        settings.salvar(nova_cfg)

        from logger import setup_logger as _setup_logger
        _setup_logger(debug_mode=nova_cfg['debug_mode'])

        # Atualiza pasta CSV na aba Carga se foi preenchida
        if nova_cfg['csv_folder']:
            self.entry_pasta.delete(0, "end")
            self.entry_pasta.insert(0, nova_cfg['csv_folder'])
        self._atualizar_botao_carga()

        self.lbl_cfg_status.configure(
            text="✔  Configurações salvas.", text_color="green")

    # ── Sincronização de estado ───────────────────────────────────────────────

    def _ao_mudar_destino_carga(self, valor):
        self._destino_carga = valor
        self._atualizar_botao_carga()

    def _atualizar_botao_carga(self):
        tem_destino = bool(self._destinos) and bool(self._destino_carga)
        tem_pasta   = bool(self.entry_pasta.get().strip()) if hasattr(self, 'entry_pasta') else False
        tem_origem  = bool(self._origens)
        pode_carregar = tem_destino and (tem_pasta or tem_origem)
        self.btn_iniciar.configure(state="normal" if pode_carregar else "disabled")

        avisos = []
        if not tem_destino:
            avisos.append("Configure um banco destino na aba Importação.")
        elif not tem_pasta and not tem_origem:
            avisos.append("Informe a pasta CSV ou configure um banco de origem na aba Extração.")
        self._lbl_sem_perfil_carga.configure(text=" ".join(avisos))

    def _sincronizar_carga(self):
        nomes_orig = [p['nome'] for p in self._origens]
        nomes_dest = [p['nome'] for p in self._destinos]

        if nomes_orig:
            self._opt_origem.configure(values=nomes_orig, state="normal")
            if self._origem_carga not in nomes_orig:
                self._origem_carga = nomes_orig[0]
            self._opt_origem.set(self._origem_carga)
        else:
            self._opt_origem.configure(values=["Nenhuma origem configurada"], state="disabled")
            self._opt_origem.set("Nenhuma origem configurada")

        if nomes_dest:
            self._opt_destino.configure(values=nomes_dest, state="normal")
            if self._destino_carga not in nomes_dest:
                self._destino_carga = nomes_dest[0]
            self._opt_destino.set(self._destino_carga)
        else:
            self._opt_destino.configure(values=["Nenhum destino configurado"], state="disabled")
            self._opt_destino.set("Nenhum destino configurado")

        self._atualizar_botao_carga()

    def _sincronizar_origens(self):
        self._rebuild_lista(self._frame_lista_orig, self._origens,
                            self._idx_origem, self._selecionar_origem)
        if self._origens and 0 <= self._idx_origem < len(self._origens):
            self._preencher_form_orig(self._origens[self._idx_origem])
            self.btn_excluir_orig.configure(state="normal")
        else:
            self._limpar_form(self._entries_orig)
            self.btn_excluir_orig.configure(state="disabled")
        self._sincronizar_carga()

    def _sincronizar_destinos(self):
        self._rebuild_lista(self._frame_lista_dest, self._destinos,
                            self._idx_destino, self._selecionar_destino)
        if self._destinos and 0 <= self._idx_destino < len(self._destinos):
            self._preencher_form_dest(self._destinos[self._idx_destino])
            self.btn_excluir_dest.configure(state="normal")
        else:
            self._limpar_form(self._entries_dest)
            self.btn_excluir_dest.configure(state="disabled")
        self._sincronizar_carga()

    @staticmethod
    def _rebuild_lista(frame, perfis, idx_sel, cmd_sel):
        for w in frame.winfo_children():
            w.destroy()
        for i, p in enumerate(perfis):
            sel = (i == idx_sel)
            ctk.CTkButton(
                frame, text=p['nome'], anchor="w", height=30,
                fg_color=("gray70", "gray35") if sel else "transparent",
                hover_color=("gray65", "gray40"),
                text_color=("black", "white"),
                command=lambda idx=i: cmd_sel(idx)
            ).grid(row=i, column=0, sticky="ew", padx=2, pady=2)

    # ── Ações — Extração ──────────────────────────────────────────────────────

    def _selecionar_origem(self, idx):
        self._idx_origem = idx
        self.lbl_orig_status.configure(text="")
        self._sincronizar_origens()

    def _novo_origem(self):
        self._idx_origem = -1
        self._limpar_form(self._entries_orig)
        self._entries_orig['tipo'].set(LABELS_TIPO['postgresql'])
        self.btn_excluir_orig.configure(state="disabled")
        self.lbl_orig_status.configure(text="")
        self._rebuild_lista(self._frame_lista_orig, self._origens, -1, self._selecionar_origem)
        self._entries_orig['nome'].focus()

    def _preencher_form_orig(self, p):
        for key, w in self._entries_orig.items():
            val = p.get(key, '')
            if key == 'tipo':
                w.set(LABELS_TIPO.get(val, LABELS_TIPO['postgresql']))
            else:
                w.delete(0, "end")
                w.insert(0, val)

    def _validar_form_orig(self):
        obrigatorios = [('nome', 'Nome'), ('host', 'Host'), ('porta', 'Porta'),
                        ('banco', 'Banco'), ('usuario', 'Usuário')]
        for key, label in obrigatorios:
            if not self._entries_orig[key].get().strip():
                return f"O campo {label} é obrigatório."
        porta = self._entries_orig['porta'].get().strip()
        try:
            p = int(porta)
        except ValueError:
            return "A Porta deve ser um número válido (ex: 1433 para SQL Server, 5432 para PostgreSQL)."
        if not (1 <= p <= 65535):
            return "A Porta deve estar entre 1 e 65535."
        return None

    def _salvar_origem(self):
        erro = self._validar_form_orig()
        if erro:
            self.lbl_orig_status.configure(text=f"✘  {erro}", text_color="red")
            return
        nome = self._entries_orig['nome'].get().strip()
        for i, p in enumerate(self._origens):
            if p['nome'] == nome and i != self._idx_origem:
                self.lbl_orig_status.configure(
                    text=f"✘  Já existe uma origem com o nome \"{nome}\".", text_color="red")
                return
        tipo_label = self._entries_orig['tipo'].get()
        tipo_key = next(k for k, v in LABELS_TIPO.items() if v == tipo_label)
        novo = {k: (w.get().strip() if k != 'tipo' else tipo_key)
                for k, w in self._entries_orig.items()}
        if 0 <= self._idx_origem < len(self._origens):
            nome_ant = self._origens[self._idx_origem]['nome']
            self._origens[self._idx_origem] = novo
            if self._origem_carga == nome_ant:
                self._origem_carga = novo['nome']
        else:
            self._origens.append(novo)
            self._idx_origem = len(self._origens) - 1
            if not self._origem_carga:
                self._origem_carga = novo['nome']
        profiles.salvar_origens(self._origens)
        self._sincronizar_origens()
        self.lbl_orig_status.configure(text="✔  Origem salva.", text_color="green")

    def _excluir_origem(self):
        if not (0 <= self._idx_origem < len(self._origens)):
            return
        nome = self._origens[self._idx_origem]['nome']
        self._origens.pop(self._idx_origem)
        profiles.salvar_origens(self._origens)
        if self._origens:
            self._idx_origem = min(self._idx_origem, len(self._origens) - 1)
            if self._origem_carga == nome:
                self._origem_carga = self._origens[self._idx_origem]['nome']
        else:
            self._idx_origem = -1
            self._origem_carga = None
        self._sincronizar_origens()
        self.lbl_orig_status.configure(text="✔  Origem excluída.", text_color="orange")

    def _testar_origem(self):
        erro = self._validar_form_orig()
        if erro:
            self.lbl_orig_status.configure(text=f"✘  {erro}", text_color="red")
            return
        self.lbl_orig_status.configure(text="Testando conexão...", text_color="gray")
        self.update()
        tipo_label = self._entries_orig['tipo'].get()
        tipo_key = next(k for k, v in LABELS_TIPO.items() if v == tipo_label)
        perfil = {k: (w.get().strip() if k != 'tipo' else tipo_key)
                  for k, w in self._entries_orig.items()}
        try:
            c = obter_conector(tipo_key)
            conn = c.conectar(perfil)
            c.fechar(conn)
            self.lbl_orig_status.configure(text="✔  Conexão realizada com sucesso.", text_color="green")
        except Exception as e:
            from connectors.base import ConectorBase
            self.lbl_orig_status.configure(text=f"✘  {ConectorBase.mensagem_erro(e)}", text_color="red")

    def _carregar_tabelas(self):
        if self._idx_origem < 0 or self._idx_origem >= len(self._origens):
            self.lbl_exp_status.configure(text="✘  Selecione uma origem.", text_color="red")
            return
        schema = self._entry_schema_exp.get().strip() or 'dados'
        perfil = self._origens[self._idx_origem]
        self.btn_carregar_tabelas.configure(state="disabled", text="Carregando...")
        self.lbl_exp_status.configure(text="", text_color="gray")
        threading.Thread(target=self._run_carregar_tabelas,
                         args=(perfil, schema), daemon=True).start()

    def _run_carregar_tabelas(self, perfil, schema):
        try:
            c = obter_conector(perfil['tipo'])
            conn = c.conectar(perfil)
            tabelas = c.listar_tabelas(conn, schema)
            c.fechar(conn)
            self.after(0, lambda: self._exibir_tabelas(tabelas))
        except Exception as e:
            from connectors.base import ConectorBase
            msg = ConectorBase.mensagem_erro(e)
            self.after(0, lambda: (
                self.lbl_exp_status.configure(text=f"✘  {msg}", text_color="red"),
                self.btn_carregar_tabelas.configure(state="normal", text="Carregar tabelas")
            ))

    def _exibir_tabelas(self, tabelas):
        for w in self._frame_tabelas.winfo_children():
            w.destroy()
        self._vars_tabelas = {}

        if not tabelas:
            self._frame_sel_header.grid_remove()
            ctk.CTkLabel(
                self._frame_tabelas,
                text="Nenhuma tabela encontrada neste schema.",
                text_color="gray55"
            ).grid(row=0, column=0, pady=20)
            self.btn_exportar.configure(state="disabled")
            self.lbl_exp_status.configure(text="Nenhuma tabela encontrada.", text_color="orange")
        else:
            self._frame_sel_header.grid()
            for i, nome in enumerate(tabelas):
                var = ctk.BooleanVar(value=True)
                ctk.CTkCheckBox(
                    self._frame_tabelas, text=nome, variable=var
                ).grid(row=i, column=0, sticky="w", padx=8, pady=2)
                self._vars_tabelas[nome] = var
            self._var_todas.set(True)
            self.lbl_qtd_tabelas.configure(text=f"{len(tabelas)} tabela(s)")
            self.btn_exportar.configure(state="normal")
            self.lbl_exp_status.configure(
                text=f"✔  {len(tabelas)} tabela(s) encontrada(s).", text_color="green")

        self.btn_carregar_tabelas.configure(state="normal", text="Carregar tabelas")

    def _ao_mudar_selecionar_todas(self):
        val = self._var_todas.get()
        for var in self._vars_tabelas.values():
            var.set(val)

    # ── Ações — Scripts ───────────────────────────────────────────────────────

    def _selecionar_pasta_scripts(self):
        pasta = filedialog.askdirectory()
        if pasta:
            self._entry_pasta_scripts.delete(0, "end")
            self._entry_pasta_scripts.insert(0, pasta)

    def _carregar_scripts(self):
        pasta = self._entry_pasta_scripts.get().strip()
        if not pasta:
            self.lbl_scripts_status.configure(
                text="✘  Informe a pasta de scripts.", text_color="red")
            return
        import script_runner
        scripts = script_runner.listar_scripts(pasta)
        self._exibir_scripts(scripts)

    def _exibir_scripts(self, scripts):
        for w in self._frame_scripts.winfo_children():
            w.destroy()
        self._vars_scripts = {}

        if not scripts:
            self._frame_sel_scripts_header.grid_remove()
            ctk.CTkLabel(
                self._frame_scripts,
                text="Nenhum script .sql encontrado nesta pasta.",
                text_color="gray55"
            ).grid(row=0, column=0, pady=20)
            self.btn_executar_scripts.configure(state="disabled")
            self.lbl_scripts_status.configure(
                text="Nenhum script encontrado.", text_color="orange")
            return

        self._frame_sel_scripts_header.grid()
        for i, script in enumerate(scripts):
            var = ctk.BooleanVar(value=True)
            label = script['nome']
            if script.get('descricao'):
                label += f"  —  {script['descricao']}"
            label += f"  ({script.get('timeout', 300)}s)"
            ctk.CTkCheckBox(
                self._frame_scripts, text=label, variable=var
            ).grid(row=i, column=0, sticky="w", padx=8, pady=2)
            self._vars_scripts[script['nome']] = (var, script)

        self._var_todos_scripts.set(True)
        self._lbl_qtd_scripts.configure(text=f"{len(scripts)} script(s)")
        self.btn_executar_scripts.configure(state="normal")
        self.lbl_scripts_status.configure(
            text=f"✔  {len(scripts)} script(s) encontrado(s).", text_color="green")

    def _ao_selecionar_todos_scripts(self):
        val = self._var_todos_scripts.get()
        for var, _ in self._vars_scripts.values():
            var.set(val)

    def _executar_scripts(self):
        if self._idx_origem < 0 or self._idx_origem >= len(self._origens):
            self.lbl_scripts_status.configure(
                text="✘  Selecione uma conexão de origem.", text_color="red")
            return
        selecionados = [
            script for _, (var, script) in self._vars_scripts.items() if var.get()
        ]
        if not selecionados:
            self.lbl_scripts_status.configure(
                text="✘  Selecione ao menos um script.", text_color="red")
            return
        perfil = self._origens[self._idx_origem]
        pasta = settings.get('csv_folder') or 'csvs'
        from config import TAMANHO_LOTE
        self.btn_executar_scripts.configure(state="disabled", text="Executando...")
        self.lbl_progresso_scripts.configure(text="Iniciando execução...", text_color="gray60")
        self.lbl_scripts_status.configure(text="")
        threading.Thread(
            target=self._run_executar_scripts,
            args=(perfil, selecionados, pasta, TAMANHO_LOTE),
            daemon=True
        ).start()
        self.after(100, self._poll_queue)

    def _run_executar_scripts(self, perfil, scripts, pasta, tamanho_lote):
        import script_runner
        script_runner.executar_scripts(perfil, scripts, pasta,
                                       tamanho_lote=tamanho_lote,
                                       callback=self._callback_scripts)
        self._log_queue.put(("__DONE_SCRIPTS__", None))

    def _callback_scripts(self, nome, status, lote, registros):
        def _update():
            if status == 'concluido':
                texto = f"✔  {nome} — {lote} lote(s), {registros:,} registros"
                cor = "green"
            elif status == 'em_progresso':
                texto = f"⟳  {nome} — lote {lote} ({registros:,} registros exportados)"
                cor = "gray70"
            else:
                texto = f"✘  {nome} — erro"
                cor = "red"
            self.lbl_progresso_scripts.configure(text=texto, text_color=cor)
        self.after(0, _update)

    def _verificar_estado_pendente(self):
        from extrator import tem_extracao_pendente, resumo_estado_pendente
        if tem_extracao_pendente():
            resumo = resumo_estado_pendente()
            self.btn_retomar.configure(state="normal")
            self.lbl_exp_status.configure(
                text=f"Extração anterior pendente: {resumo}", text_color="orange"
            )
        else:
            self.btn_retomar.configure(state="disabled")

    def _exportar_csv(self):
        selecionadas = [t for t, v in self._vars_tabelas.items() if v.get()]
        if not selecionadas:
            self.lbl_exp_status.configure(text="✘  Selecione ao menos uma tabela.", text_color="red")
            return
        self._iniciar_exportacao(selecionadas)

    def _retomar_extracao(self):
        from extrator import carregar_estado
        estado = carregar_estado()
        ext = estado.get('extracao_atual', {})
        tabelas_pendentes = [
            t for t, v in ext.get('tabelas', {}).items()
            if v.get('status') != 'concluida'
        ]
        if not tabelas_pendentes:
            self.lbl_exp_status.configure(text="Nenhuma tabela pendente encontrada.", text_color="orange")
            return

        # Tenta usar o perfil de origem original
        perfil_nome = ext.get('perfil')
        perfil = next((p for p in self._origens if p['nome'] == perfil_nome), None)
        if not perfil and self._origens:
            perfil = self._origens[self._idx_origem] if self._idx_origem >= 0 else None
        if not perfil:
            self.lbl_exp_status.configure(text="✘  Perfil de origem não encontrado.", text_color="red")
            return

        schema = ext.get('schema', self._entry_schema_exp.get().strip() or 'dados')
        self._entry_schema_exp.delete(0, "end")
        self._entry_schema_exp.insert(0, schema)
        logger.info(f'Retomando extração: {len(tabelas_pendentes)} tabela(s) pendente(s)')
        self._iniciar_exportacao(tabelas_pendentes, perfil_override=perfil, schema_override=schema)

    def _iniciar_exportacao(self, tabelas, perfil_override=None, schema_override=None):
        if self._idx_origem < 0 and perfil_override is None:
            self.lbl_exp_status.configure(text="✘  Selecione uma origem.", text_color="red")
            return
        perfil = perfil_override or self._origens[self._idx_origem]
        schema = schema_override or self._entry_schema_exp.get().strip() or 'dados'
        pasta = self.entry_pasta.get() if hasattr(self, 'entry_pasta') else 'csvs'
        from config import TAMANHO_LOTE
        self.btn_exportar.configure(state="disabled", text="Exportando...")
        self.btn_retomar.configure(state="disabled")
        self.lbl_progresso_exp.configure(text="Iniciando exportação...", text_color="gray60")
        self.lbl_exp_status.configure(text="")
        threading.Thread(
            target=self._run_exportar,
            args=(perfil, schema, tabelas, pasta, TAMANHO_LOTE),
            daemon=True
        ).start()
        self.after(100, self._poll_queue)

    def _run_exportar(self, perfil, schema, tabelas, pasta, tamanho_lote):
        from extrator import exportar_tabelas
        exportar_tabelas(perfil, schema, tabelas, pasta,
                         tamanho_lote=tamanho_lote,
                         callback=self._callback_progresso)
        self._log_queue.put(("__DONE_EXP__", None))

    def _callback_progresso(self, tabela, status, lote, registros):
        def _update():
            if status == 'concluida':
                texto = f"✔  {tabela} — {lote} lote(s), {registros:,} registros"
                cor = "green"
            elif status == 'em_progresso':
                texto = f"⟳  {tabela} — lote {lote} ({registros:,} registros exportados)"
                cor = "gray70"
            else:
                texto = f"✘  {tabela} — erro"
                cor = "red"
            self.lbl_progresso_exp.configure(text=texto, text_color=cor)
        self.after(0, _update)

    # ── Ações — Importação ────────────────────────────────────────────────────

    def _selecionar_destino(self, idx):
        self._idx_destino = idx
        self.lbl_dest_status.configure(text="")
        self._sincronizar_destinos()

    def _novo_destino(self):
        self._idx_destino = -1
        self._limpar_form(self._entries_dest)
        self._entries_dest['tipo'].set(LABELS_TIPO['postgresql'])
        self.btn_excluir_dest.configure(state="disabled")
        self.lbl_dest_status.configure(text="")
        self._rebuild_lista(self._frame_lista_dest, self._destinos, -1, self._selecionar_destino)
        self._entries_dest['nome'].focus()

    def _preencher_form_dest(self, p):
        for key, w in self._entries_dest.items():
            if key == 'tipo':
                w.set(LABELS_TIPO.get(p.get(key, 'postgresql'), LABELS_TIPO['postgresql']))
            else:
                w.delete(0, "end")
                w.insert(0, p.get(key, ''))

    def _validar_form_dest(self):
        obrigatorios = [('nome', 'Nome'), ('host', 'Host'), ('porta', 'Porta'),
                        ('banco', 'Banco'), ('usuario', 'Usuário')]
        for key, label in obrigatorios:
            if not self._entries_dest[key].get().strip():
                return f"O campo {label} é obrigatório."
        porta = self._entries_dest['porta'].get().strip()
        try:
            p = int(porta)
        except ValueError:
            return "A Porta deve ser um número válido (ex: 5432)."
        if not (1 <= p <= 65535):
            return "A Porta deve estar entre 1 e 65535."
        return None

    def _salvar_destino(self):
        erro = self._validar_form_dest()
        if erro:
            self.lbl_dest_status.configure(text=f"✘  {erro}", text_color="red")
            return
        nome = self._entries_dest['nome'].get().strip()
        for i, p in enumerate(self._destinos):
            if p['nome'] == nome and i != self._idx_destino:
                self.lbl_dest_status.configure(
                    text=f"✘  Já existe um destino com o nome \"{nome}\".", text_color="red")
                return
        tipo_label = self._entries_dest['tipo'].get()
        tipo_key = next(k for k, v in LABELS_TIPO.items() if v == tipo_label)
        novo = {k: (w.get().strip() if k != 'tipo' else tipo_key)
                for k, w in self._entries_dest.items()}
        if 0 <= self._idx_destino < len(self._destinos):
            nome_ant = self._destinos[self._idx_destino]['nome']
            self._destinos[self._idx_destino] = novo
            if self._destino_carga == nome_ant:
                self._destino_carga = novo['nome']
        else:
            self._destinos.append(novo)
            self._idx_destino = len(self._destinos) - 1
            if not self._destino_carga:
                self._destino_carga = novo['nome']
        profiles.salvar_destinos(self._destinos)
        self._sincronizar_destinos()
        self.lbl_dest_status.configure(text="✔  Destino salvo.", text_color="green")

    def _excluir_destino(self):
        if not (0 <= self._idx_destino < len(self._destinos)):
            return
        nome = self._destinos[self._idx_destino]['nome']
        self._destinos.pop(self._idx_destino)
        profiles.salvar_destinos(self._destinos)
        if self._destinos:
            self._idx_destino = min(self._idx_destino, len(self._destinos) - 1)
            if self._destino_carga == nome:
                self._destino_carga = self._destinos[self._idx_destino]['nome']
        else:
            self._idx_destino = -1
            self._destino_carga = None
        self._sincronizar_destinos()
        self.lbl_dest_status.configure(text="✔  Destino excluído.", text_color="orange")

    def _testar_destino(self):
        erro = self._validar_form_dest()
        if erro:
            self.lbl_dest_status.configure(text=f"✘  {erro}", text_color="red")
            return
        self.lbl_dest_status.configure(text="Testando conexão...", text_color="gray")
        self.update()
        tipo_label = self._entries_dest['tipo'].get()
        tipo_key = next(k for k, v in LABELS_TIPO.items() if v == tipo_label)
        perfil = {k: (w.get().strip() if k != 'tipo' else tipo_key)
                  for k, w in self._entries_dest.items()}
        try:
            c = obter_conector(tipo_key)
            conn = c.conectar(perfil)
            c.fechar(conn)
            self.lbl_dest_status.configure(text="✔  Conexão realizada com sucesso.", text_color="green")
        except Exception as e:
            from connectors.base import ConectorBase
            self.lbl_dest_status.configure(text=f"✘  {ConectorBase.mensagem_erro(e)}", text_color="red")

    # ── Ações — Carga ─────────────────────────────────────────────────────────

    def _selecionar_pasta(self):
        pasta = filedialog.askdirectory()
        if pasta:
            self.entry_pasta.delete(0, "end")
            self.entry_pasta.insert(0, pasta)
            self._atualizar_botao_carga()

    def _iniciar_carga(self):
        destino = next((p for p in self._destinos if p['nome'] == self._destino_carga), None)
        if not destino:
            self.lbl_status.configure(text="Destino não encontrado.", text_color="red")
            return

        dialogo = _DialogConfirmacao(
            self,
            f"Esta operação irá apagar todos os dados existentes nas tabelas "
            f"do banco \"{destino['nome']}\" antes de importar.\n\nDeseja continuar?"
        )
        if not dialogo.resultado:
            return

        self.btn_iniciar.configure(state="disabled", text="Carregando...")
        self.lbl_status.configure(text="Executando...", text_color="gray")
        self.progressbar_carga.set(0)
        self._limpar_log()
        db_config = {
            'host': destino['host'], 'port': int(destino['porta']),
            'dbname': destino['banco'], 'user': destino['usuario'],
            'password': destino['senha'], 'schema': destino.get('schema', 'dados'),
        }
        threading.Thread(target=self._run_loader,
                         args=(self.entry_pasta.get(), db_config), daemon=True).start()
        self.after(100, self._poll_queue)

    def _run_loader(self, csv_folder, db_config):
        from loader import executar_carga
        executar_carga(
            csv_folder=csv_folder,
            db_config=db_config,
            callback_progresso=self._callback_progresso_carga,
        )
        self._log_queue.put(("__DONE__", None))

    def _callback_progresso_carga(self, concluidas, total):
        def _update():
            self.progressbar_carga.set(concluidas / total if total > 0 else 0)
        self.after(0, _update)

    # ── Log e fila ────────────────────────────────────────────────────────────

    def _poll_queue(self):
        while True:
            try:
                msg, level = self._log_queue.get_nowait()
            except queue.Empty:
                break
            if msg == "__DONE__":
                self.btn_iniciar.configure(state="normal", text="▶  Iniciar Carga")
                self.progressbar_carga.set(1)
                return
            if msg == "__DONE_EXP__":
                self.btn_exportar.configure(state="normal", text="⬇  Exportar para CSV")
                self.lbl_exp_status.configure(text="✔  Exportação concluída.", text_color="green")
                self._verificar_estado_pendente()
                return
            if msg == "__DONE_SCRIPTS__":
                self.btn_executar_scripts.configure(state="normal", text="⬇  Executar Scripts")
                self.lbl_scripts_status.configure(text="✔  Execução concluída.", text_color="green")
                return
            self._append_log(msg, level)
        self.after(100, self._poll_queue)

    def _append_log(self, msg, level):
        self.log_box.insert("end", msg + "\n")
        self.log_box.see("end")
        if "Carga finalizada" in msg:
            cor = "green" if "0 erro" in msg else "orange"
            self.lbl_status.configure(text=msg.split("] ", 1)[-1], text_color=cor)
        elif "Falha de conexão" in msg:
            self.lbl_status.configure(text="Falha de conexão com o banco.", text_color="red")

    def _limpar_log(self):
        self.log_box.delete("1.0", "end")

    @staticmethod
    def _limpar_form(entries):
        for w in entries.values():
            if hasattr(w, 'delete'):
                w.delete(0, "end")

    def _setup_log_handler(self):
        logger = logging.getLogger('execon')
        handler = _QueueHandler(self._log_queue)
        handler.setFormatter(
            logging.Formatter('%(asctime)s [%(levelname)s] %(message)s', '%Y-%m-%d %H:%M:%S'))
        logger.addHandler(handler)


class _DialogConfirmacao(ctk.CTkToplevel):
    def __init__(self, parent, mensagem):
        super().__init__(parent)
        self.title("Confirmação")
        self.geometry("440x160")
        self.resizable(False, False)
        self.grab_set()
        self.resultado = False
        self.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self, text=mensagem, wraplength=400, justify="center"
        ).grid(row=0, column=0, padx=20, pady=(20, 16))

        frame = ctk.CTkFrame(self, fg_color="transparent")
        frame.grid(row=1, column=0, pady=(0, 16))
        ctk.CTkButton(
            frame, text="Continuar", width=120, command=self._confirmar
        ).grid(row=0, column=0, padx=8)
        ctk.CTkButton(
            frame, text="Cancelar", width=120,
            fg_color=("gray60", "gray40"), hover_color=("gray50", "gray30"),
            command=self.destroy
        ).grid(row=0, column=1, padx=8)

        self.wait_window()

    def _confirmar(self):
        self.resultado = True
        self.destroy()


class _QueueHandler(logging.Handler):
    def __init__(self, log_queue):
        super().__init__()
        self._queue = log_queue

    def emit(self, record):
        self._queue.put((self.format(record), record.levelname))
