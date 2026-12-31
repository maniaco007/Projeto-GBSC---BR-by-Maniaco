"""Janela do GBSC Updater, no molde dos gerenciadores MGR (NES OS, GB OS, GG OS): menus, barra lateral, temas,
português e inglês e atualização pelo GitHub. Todo o trabalho com a GBS fica em gbsc_updater.py."""
import ctypes
import json
import os
import queue
import tempfile
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, ttk

from PIL import Image, ImageTk

import atualizador
import dialogos as dlg
import estilo_moderno
import gbsc_updater as gu
import idioma
from idioma import t

SITE = "https://www.maniacogameroom.com.br/"
MANUAL = "https://github.com/%s/blob/ptbr-import/docs/TUTORIAL_INSTALACAO.md" % gu.GITHUB_REPO
ICONES = Path(gu.resource_dir()) / "icones"
CONFIG = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "GBSC Updater" / "config.json"
VERSION = gu.app_version()
IDIOMAS = {"pt": "Português", "en": "English"}
TEMAS = {
    "noite": dict(nome=("Noite (padrão)", "Night (default)"), fundo="#15171C", painel="#1C1F25", campo="#22252C",
                  botao="#2C3038", texto="#E8E8E8", sutil="#9AA0A6", apagado="#8A8F98", erro="#E5534B",
                  acento="#E0A526", destaque="#34C759", sobre_acento="#000000", lateral="#101216"),
    "claro": dict(nome=("Claro", "Light"), fundo="#F3F4F6", painel="#FFFFFF", campo="#FFFFFF", botao="#E2E5EA",
                  texto="#1D1F24", sutil="#5F6670", apagado="#8A9099", erro="#C62828", acento="#B7791F",
                  destaque="#1E8E3E", sobre_acento="#FFFFFF", lateral="#E3E6EB"),
    "gbsc": dict(nome=("GBS-C (azul)", "GBS-C (blue)"), fundo="#0B1526", painel="#101E35", campo="#14253F",
                 botao="#1D3354", texto="#EAF2FF", sutil="#9DB4D3", apagado="#7188A8", erro="#FF7B72",
                 acento="#3D9BF0", destaque="#FFD23F", sobre_acento="#000000", lateral="#070F1C"),
    "crt": dict(nome=("Tela CRT (verde)", "CRT screen (green)"), fundo="#07130A", painel="#0C1D10", campo="#102615",
                botao="#16331C", texto="#B8F5C4", sutil="#6FBF83", apagado="#4E8A5E", erro="#FF6B6B",
                acento="#33FF66", destaque="#FFD23F", sobre_acento="#000000", lateral="#040C06"),
}
PAG_OTA, PAG_USB, PAG_RESTAURAR = 0, 1, 2


def idioma_do_windows():
    try:
        return "pt" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x16 else "en"  # 0x16 = português
    except (AttributeError, OSError):
        return "pt"


def ler_config():
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        cfg = cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        cfg = {}
    return {"tema": cfg.get("tema") if cfg.get("tema") in list(TEMAS) else "noite",
            "idioma": cfg.get("idioma") if cfg.get("idioma") in list(IDIOMAS) else idioma_do_windows(),
            "verificar_atualizacoes": bool(cfg.get("verificar_atualizacoes", True))}


def gravar_config(cfg):
    try:
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        CONFIG.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    except OSError:
        pass


class App(tk.Tk):
    def __init__(self):
        try:  # barra de tarefas com o ícone do programa, não o do Python
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ManiacoGameRoom.GBSCUpdater")
        except (AttributeError, OSError):
            pass
        super().__init__()
        self.cfg = ler_config()
        idioma.LANG = self.cfg["idioma"]
        self.t = t
        self.cores = TEMAS[self.cfg["tema"]]
        self.fila, self.cancel = queue.Queue(), threading.Event()
        self.busy, self.nova_versao, self.pagina = False, None, PAG_OTA
        self.linhas_log = []
        fw = gu.bundled_firmware()
        self.v_tema = tk.StringVar(value=self.cfg["tema"])
        self.v_idioma = tk.StringVar(value=self.cfg["idioma"])
        self.v_auto = tk.BooleanVar(value=self.cfg["verificar_atualizacoes"])
        self.v_ip = tk.StringVar(value="192.168.0.")
        self.v_porta = tk.StringVar()
        self.v_apagar = tk.BooleanVar(value=False)
        self.v_fw_ota, self.v_fw_usb = tk.StringVar(value=fw), tk.StringVar(value=fw)
        self.v_backup = tk.StringVar()
        self.backups = []
        self.title("%s %s · GBS-Control PT-BR" % (gu.APP_NAME, VERSION))
        self.geometry("%dx%d" % (min(1040, self.winfo_screenwidth() - 60), min(760, self.winfo_screenheight() - 90)))
        self.minsize(900, 620)
        self.arquivo_icone = str(ICONES / "gbsc.ico")
        dlg.configurar(self, self.pintar_barra_titulo)
        try:
            self.iconbitmap(self.arquivo_icone)
            self.iconbitmap(default=self.arquivo_icone)
        except tk.TclError:
            pass
        self.protocol("WM_DELETE_WINDOW", self.fechar)
        self._montar()
        self.log(t("Pronto. Escolha à esquerda o que fazer, preencha os campos e clique no botão verde ou amarelo.",
                   "Ready. Pick what to do on the left, fill in the fields and click the green or yellow button."))
        if fw:
            self.log(t("Firmware incluído: ", "Included firmware: ") + os.path.basename(fw))
        self.after(100, self._poll)
        if self.v_auto.get():
            self.after(2500, lambda: self.verificar_atualizacoes(silencioso=True))

    # ---------- construção ----------
    def pintar_barra_titulo(self, janela):
        """Barra de título do Windows nas cores do tema (Windows 11) ou escura/clara (Windows 10)."""
        try:
            janela.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(janela.winfo_id())
            rgb = lambda cor: [int(cor[i:i + 2], 16) for i in (1, 3, 5)]
            valores = [(20, 0 if self.cfg["tema"] == "claro" else 1)]
            for attr, cor in ((35, self.cores["lateral"]), (36, self.cores["texto"])):
                r, g, b = rgb(cor)
                valores.append((attr, r | g << 8 | b << 16))
            for attr, valor in valores:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(ctypes.c_int(valor)), 4)
            ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)
        except (AttributeError, OSError, tk.TclError):  # fora do Windows ou versão sem DWM: fica a barra padrão
            pass

    def _montar(self):
        """Desenha a janela inteira; trocar de tema ou de idioma só chama isto de novo (as escolhas ficam nas variáveis)."""
        for w in self.winfo_children():
            w.destroy()
        c = self.cores
        self.configure(bg=c["fundo"])
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure(".", background=c["fundo"], foreground=c["texto"], fieldbackground=c["campo"])
        estilo_moderno.aplicar(s, c)
        for parte, cor in (("background", "campo"), ("foreground", "texto"), ("selectBackground", "acento"),
                           ("selectForeground", "sobre_acento")):
            self.option_add("*TCombobox*Listbox." + parte, c[cor])
        self._menus()
        self._lateral()
        principal = tk.Frame(self, bg=c["fundo"])
        principal.pack(side="left", fill="both", expand=True, padx=18, pady=(14, 12))
        self._cabecalho(principal)
        area = tk.Frame(principal, bg=c["fundo"])
        area.pack(fill="x", pady=(12, 0))
        self.telas = [f(area) for f in (self._pagina_ota, self._pagina_usb, self._pagina_restaurar)]
        self._rodape(principal)
        self.pintar_barra_titulo(self)
        self.mostrar_pagina(self.pagina)
        self._mostrar_aviso_versao()

    def _menus(self):
        c = self.cores
        barra = tk.Frame(self, bg=c["lateral"])
        barra.pack(side="top", fill="x")
        tk.Frame(self, bg=estilo_moderno.mistura(c["lateral"], c["texto"], 0.10), height=1).pack(side="top", fill="x")

        def cascata(rotulo):
            mb = tk.Menubutton(barra, text=rotulo, bg=c["lateral"], fg=c["texto"], relief="flat", bd=0, padx=10, pady=5,
                               activebackground=estilo_moderno.mistura(c["lateral"], c["texto"], 0.14),
                               activeforeground=c["texto"], font=("Segoe UI", 9), cursor="hand2")
            mb.pack(side="left")
            m = tk.Menu(mb, tearoff=0, bg=c["campo"], fg=c["texto"], activebackground=c["acento"],
                        activeforeground=c["sobre_acento"], selectcolor=c["texto"], relief="flat", bd=1,
                        activeborderwidth=0, font=("Segoe UI", 9))
            mb["menu"] = m
            return m
        arq = cascata(t("Arquivo", "File"))
        arq.add_command(label=t("Abrir pasta de backups", "Open the backups folder"), command=self.abrir_backups)
        arq.add_separator()
        arq.add_command(label=t("Sair", "Quit"), command=self.fechar)
        tema = cascata(t("Tema", "Theme"))
        for chave, dados in TEMAS.items():
            tema.add_radiobutton(label=t(*dados["nome"]), variable=self.v_tema, value=chave, command=self.trocar_aparencia)
        lingua = cascata("Idioma / Language")
        for chave, nome in IDIOMAS.items():
            lingua.add_radiobutton(label=nome, variable=self.v_idioma, value=chave, command=self.trocar_aparencia)
        ajuda = cascata(t("Ajuda", "Help"))
        ajuda.add_command(label=t("Tutorial de instalação", "Installation tutorial (Portuguese)"), command=lambda: webbrowser.open(MANUAL))
        ajuda.add_command(label="Blog Maniaco Game Room", command=lambda: webbrowser.open(SITE))
        ajuda.add_separator()
        ajuda.add_command(label=t("Verificar atualizações do programa…", "Check for program updates…"), command=self.verificar_atualizacoes)
        ajuda.add_checkbutton(label=t("Verificar ao abrir o programa", "Check when the program starts"), variable=self.v_auto,
                              command=self.guardar_config)
        ajuda.add_separator()
        ajuda.add_command(label=t("Sobre", "About"), command=self.sobre)

    def _lateral(self):
        c = self.cores
        lado = tk.Frame(self, bg=c["lateral"], width=226)
        lado.pack(side="left", fill="y")
        lado.pack_propagate(False)
        marca = tk.Frame(lado, bg=c["lateral"])
        marca.pack(anchor="w", padx=16, pady=(18, 0))
        tk.Label(marca, text="GBSC", fg=c["acento"], bg=c["lateral"], font=("Segoe UI", 14, "bold")).pack(side="left")
        tk.Label(marca, text=" Updater", fg=c["texto"], bg=c["lateral"], font=("Segoe UI", 14, "bold")).pack(side="left")
        tk.Label(lado, text="v%s  ·  GBS-Control PT-BR  ·  Maniaco Game Room" % VERSION, fg=c["sutil"], bg=c["lateral"],
                 font=("Segoe UI", 8), justify="left", wraplength=186).pack(anchor="w", padx=17, pady=(0, 18))
        self.botoes_lateral = []
        for i, rotulo in enumerate(("▶   " + t("Atualizar por Wi-Fi", "Update over Wi-Fi"), "⚡   " + t("Gravar por USB", "Write over USB"),
                                    "↺   " + t("Restaurar backup", "Restore a backup"))):
            b = tk.Button(lado, text=rotulo, anchor="w", padx=18, pady=7, relief="flat", bd=0, cursor="hand2",
                          command=lambda n=i: self.mostrar_pagina(n))
            b.pack(fill="x", padx=10, pady=2)
            self.botoes_lateral.append(b)
        tk.Frame(lado, bg=c["lateral"]).pack(expand=True, fill="y")
        self.aviso_versao = tk.Button(lado, fg=c["acento"], bg=c["painel"], activebackground=c["painel"], activeforeground=c["acento"],
                                      font=("Segoe UI", 9, "bold"), justify="left", anchor="w", wraplength=180, padx=10, pady=8,
                                      cursor="hand2", relief="solid", bd=1, command=lambda: self._janela_atualizacao(self.nova_versao))

    def _cabecalho(self, pai):
        c = self.cores
        topo = tk.Frame(pai, bg=c["fundo"])
        topo.pack(fill="x")
        with Image.open(ICONES / "gbsc.png") as im:
            im = im.convert("RGBA")
        im.thumbnail((190, 110), Image.LANCZOS)
        self.foto = ImageTk.PhotoImage(im)
        tk.Label(topo, image=self.foto, bg=c["fundo"]).pack(side="left", padx=(0, 18))
        textos = tk.Frame(topo, bg=c["fundo"])
        textos.pack(side="left", fill="x", expand=True)
        self.titulo = tk.Label(textos, fg=c["texto"], bg=c["fundo"], font=("Segoe UI", 18, "bold"), anchor="w")
        self.titulo.pack(fill="x")
        self.legenda = tk.Label(textos, fg=c["sutil"], bg=c["fundo"], font=("Segoe UI", 9), justify="left", anchor="w", wraplength=400)
        self.legenda.pack(fill="x", pady=(2, 0))
        textos.bind("<Configure>", lambda e: self.legenda.configure(wraplength=max(200, e.width - 8)))

    def _linha(self, pai, n, rotulo):
        tk.Label(pai, text=rotulo, fg=self.cores["texto"], bg=self.cores["fundo"], anchor="w").grid(row=n, column=0, sticky="w", pady=4)

    def _nota(self, pai, n, texto):
        tk.Label(pai, text=texto, fg=self.cores["sutil"], bg=self.cores["fundo"], font=("Segoe UI", 9), justify="left",
                 wraplength=620).grid(row=n, column=0, columnspan=3, sticky="w", pady=(2, 4))

    def _pagina(self, area):
        f = tk.Frame(area, bg=self.cores["fundo"])
        f.columnconfigure(0, minsize=120)
        f.columnconfigure(1, weight=1)
        return f

    def _campo_firmware(self, f, n, var):
        self._linha(f, n, "Firmware:")
        ttk.Entry(f, textvariable=var).grid(row=n, column=1, sticky="we", padx=8, pady=4)
        ttk.Button(f, text=t("Escolher…", "Browse…"), command=lambda: self.escolher_firmware(var)).grid(row=n, column=2, sticky="we")

    def _pagina_ota(self, area):
        f = self._pagina(area)
        self._linha(f, 0, t("IP da GBS:", "GBS IP:"))
        ttk.Entry(f, textvariable=self.v_ip, width=24).grid(row=0, column=1, sticky="w", padx=8, pady=4)
        self._campo_firmware(f, 1, self.v_fw_ota)
        self.b_verificar = ttk.Button(f, text=t("Procurar firmware novo no GitHub", "Look for new firmware on GitHub"), command=self.procurar_firmware)
        self.b_verificar.grid(row=2, column=1, sticky="w", padx=8, pady=(6, 0))
        return f

    def _pagina_usb(self, area):
        f = self._pagina(area)
        self._linha(f, 0, t("Porta (COM):", "Port (COM):"))
        self.cb_porta = ttk.Combobox(f, textvariable=self.v_porta, width=22, state="readonly")
        self.cb_porta.grid(row=0, column=1, sticky="w", padx=8, pady=4)
        ttk.Button(f, text=t("Atualizar lista", "Refresh list"), command=self.atualizar_portas).grid(row=0, column=2, sticky="we")
        self._campo_firmware(f, 1, self.v_fw_usb)
        self._linha(f, 2, t("IP (opcional):", "IP (optional):"))
        ttk.Entry(f, textvariable=self.v_ip, width=24).grid(row=2, column=1, sticky="w", padx=8, pady=4)
        self._nota(f, 3, t("Se a GBS ainda responde pela rede, informe o IP para guardar os presets antes de gravar. "
                           "Se o Wi-Fi parou de funcionar, deixe como está.",
                           "If the GBS still answers on the network, enter its IP to save the presets before writing. "
                           "If Wi-Fi stopped working, leave it as it is."))
        ttk.Checkbutton(f, variable=self.v_apagar, text=t("Apagar tudo antes (some com presets e Wi-Fi salvos: só se der problema)",
                                                          "Erase everything first (deletes saved presets and Wi-Fi: only if there is a problem)")
                        ).grid(row=4, column=0, columnspan=3, sticky="w")
        return f

    def _pagina_restaurar(self, area):
        f = self._pagina(area)
        self._linha(f, 0, t("IP da GBS:", "GBS IP:"))
        ttk.Entry(f, textvariable=self.v_ip, width=24).grid(row=0, column=1, sticky="w", padx=8, pady=4)
        self._linha(f, 1, "Backup:")
        self.cb_backup = ttk.Combobox(f, textvariable=self.v_backup, state="readonly")
        self.cb_backup.grid(row=1, column=1, sticky="we", padx=8, pady=4)
        ttk.Button(f, text=t("Atualizar lista", "Refresh list"), command=self.atualizar_backups).grid(row=1, column=2, sticky="we")
        ttk.Button(f, text=t("Abrir pasta de backups", "Open the backups folder"), command=self.abrir_backups).grid(
            row=2, column=1, sticky="w", padx=8, pady=(6, 0))
        return f

    def _rodape(self, pai):
        c = self.cores
        linha = tk.Frame(pai, bg=c["fundo"])
        linha.pack(fill="x", pady=(16, 8))
        self.b_enviar = ttk.Button(linha, style="Acento.TButton", command=self.iniciar)
        self.b_enviar.pack(side="left")
        self.b_cancelar = ttk.Button(linha, text=t("Cancelar", "Cancel"), command=self.cancel.set, state="disabled")
        self.b_cancelar.pack(side="left", padx=8)
        self.barra = ttk.Progressbar(pai, maximum=100)
        self.barra.pack(fill="x")
        quadro = tk.Frame(pai, bg=c["fundo"])
        quadro.pack(fill="both", expand=True, pady=(8, 0))
        self.relatorio = tk.Text(quadro, height=6, bg=c["painel"], fg=c["texto"], relief="flat", wrap="word", font=("Consolas", 9),
                                 padx=10, pady=8, state="disabled")
        rolagem = ttk.Scrollbar(quadro, orient="vertical", command=self.relatorio.yview)
        self.relatorio.configure(yscrollcommand=rolagem.set)
        rolagem.pack(side="right", fill="y")
        self.relatorio.pack(side="left", fill="both", expand=True)
        self._escrever("\n".join(self.linhas_log))

    def mostrar_pagina(self, n):
        c = self.cores
        self.pagina = n
        for i, (tela, b) in enumerate(zip(self.telas, self.botoes_lateral)):
            ligado = i == n
            tela.pack(fill="x") if ligado else tela.pack_forget()
            cores = dict(bg=c["acento"], fg=c["sobre_acento"]) if ligado else dict(bg=c["lateral"], fg=c["texto"])
            b.configure(activebackground=cores["bg"], activeforeground=cores["fg"],
                        font=("Segoe UI", 10, "bold" if ligado else "normal"), **cores)
        titulo, legenda, botao = (
            (t("Atualizar por Wi-Fi", "Update over Wi-Fi"),
             t("Para a GBS que já roda o GBS-Control, na mesma rede do computador. O IP aparece na tela OLED ou no roteador. "
               "Os presets são guardados antes de gravar.",
               "For a GBS that already runs GBS-Control, on the same network as this computer. The IP is on the OLED screen or in the router. "
               "Presets are saved before writing."), t("Atualizar a GBS", "Update the GBS")),
            (t("Gravar por USB", "Write over USB"),
             t("Primeira instalação, ou GBS sem Wi-Fi. Ligue a GBS no computador com um cabo USB de dados (na placa D1 mini) e escolha a porta.",
               "First installation, or a GBS without Wi-Fi. Connect the GBS to the computer with a USB data cable (on the D1 mini board) and choose the port."),
             t("Gravar na GBS", "Write to the GBS")),
            (t("Restaurar backup", "Restore a backup"),
             t("Desfaz uma atualização: regrava o firmware de quando o backup foi feito (se foi salvo) e reenvia os presets e as configurações.",
               "Undoes an update: writes back the firmware from the time of the backup (if it was saved) and sends the presets and settings again."),
             t("Restaurar", "Restore")))[n]
        self.titulo.configure(text=titulo)
        self.legenda.configure(text=legenda)
        self.b_enviar.configure(text=botao)
        if n == PAG_USB:
            self.atualizar_portas()
        elif n == PAG_RESTAURAR:
            self.atualizar_backups()

    def trocar_aparencia(self):
        """Tema ou idioma escolhido no menu."""
        if self.busy:
            self.v_tema.set(self.cfg["tema"])
            self.v_idioma.set(self.cfg["idioma"])
            return self._aviso_ocupado()
        self.guardar_config()
        idioma.LANG = self.cfg["idioma"]
        self.cores = TEMAS[self.cfg["tema"]]
        self.after_idle(self._montar)  # o menu que chamou ainda está aberto: só some depois

    def guardar_config(self):
        self.cfg = {"tema": self.v_tema.get(), "idioma": self.v_idioma.get(), "verificar_atualizacoes": self.v_auto.get()}
        gravar_config(self.cfg)

    # ---------- registro e tarefas em segundo plano ----------
    def _escrever(self, texto):
        self.relatorio.configure(state="normal")
        self.relatorio.insert("end", texto + "\n" if texto else "")
        self.relatorio.see("end")
        self.relatorio.configure(state="disabled")

    def log(self, texto):
        self.linhas_log.append(texto)
        self._escrever(texto)

    def na_tela(self, func, *args):
        """Chamada de tela pedida pela thread de trabalho (o Tk só pode ser usado pela principal)."""
        self.fila.put((func, args))

    def log_fio(self, texto):
        self.na_tela(self.log, texto)

    def progresso(self, v):
        self.na_tela(lambda: self.barra.configure(value=v * 100))

    def progresso_download(self, v):
        if self.cancel.is_set():
            raise gu.UpdateError(t("Cancelado.", "Cancelled."))
        self.progresso(v)

    def _poll(self):
        while True:
            try:
                func, args = self.fila.get_nowait()
            except queue.Empty:
                break
            func(*args)
        self.after(100, self._poll)

    def rodar(self, operacao, pronto, cancelavel=True):
        """operacao() roda numa thread; pronto(resultado) roda na janela se ela não falhar."""
        self.busy = True
        self.cancel.clear()
        self.barra.configure(value=0)
        self.b_enviar.configure(state="disabled")
        self.b_verificar.configure(state="disabled")
        self.b_cancelar.configure(state="normal" if cancelavel else "disabled")

        def fio():
            resultado, erro = None, ""
            try:
                resultado = operacao()
            except atualizador.AtualizacaoErro as exc:
                erro = exc.texto(t)
            except gu.UpdateError as exc:
                erro = str(exc)
            except Exception as exc:  # rede, porta ou arquivo: não pode derrubar o programa
                erro = t("Erro inesperado: %s", "Unexpected error: %s") % exc
            self.na_tela(self._fim, pronto, resultado, erro)
        threading.Thread(target=fio, daemon=True).start()

    def _fim(self, pronto, resultado, erro):
        self.busy = False
        self.b_enviar.configure(state="normal")
        self.b_verificar.configure(state="normal")
        self.b_cancelar.configure(state="disabled")
        self.atualizar_backups()
        if erro:
            self.log(t("ERRO: ", "ERROR: ") + erro)
            dlg.showerror(gu.APP_NAME, erro)
        else:
            pronto(resultado)

    def _aviso_ocupado(self):
        dlg.showinfo(gu.APP_NAME, t("Espere a operação terminar (ou cancele) primeiro.", "Wait for the operation to finish (or cancel it) first."))

    def fechar(self):
        if self.busy:  # fechar no meio da gravação deixaria a GBS sem firmware completo
            return self._aviso_ocupado()
        self.destroy()

    # ---------- ações ----------
    def escolher_firmware(self, var):
        f = filedialog.askopenfilename(title=t("Escolha o firmware (.bin)", "Choose the firmware (.bin)"),
                                       filetypes=[("Firmware", "*.bin"), (t("Todos", "All"), "*.*")])
        if f:
            var.set(f)

    def atualizar_portas(self):
        portas = gu.list_serial_ports()
        self.cb_porta["values"] = portas
        if self.v_porta.get() not in portas:
            self.v_porta.set(portas[0] if portas else "")

    def atualizar_backups(self):
        antes = self.backups[self.cb_backup.current()] if self.backups and self.cb_backup.current() >= 0 else None
        lista = gu.list_backups()
        self.backups = [pasta for pasta, _ in lista]
        self.cb_backup["values"] = ["%s - v%s (%s)" % (
            info.get("timestamp", os.path.basename(pasta)), info.get("device_version") or "?",
            t("com firmware", "with firmware") if info.get("has_firmware") else t("só dados", "data only")) for pasta, info in lista]
        if self.backups:
            self.cb_backup.current(self.backups.index(antes) if antes in self.backups else 0)
        else:
            self.v_backup.set("")

    def abrir_backups(self):
        os.startfile(gu.backups_dir())  # noqa: S606 - programa de Windows, a pedido do usuário

    def ip(self):
        """O IP digitado, ou vazio se ficou incompleto (como o 192.168.0. inicial)."""
        ip = self.v_ip.get().strip()
        return "" if ip.endswith(".") else ip

    def iniciar(self):
        if self.busy:
            return
        ip = self.ip()
        if self.pagina != PAG_USB and not ip:
            return dlg.showwarning(gu.APP_NAME, t("Digite o IP completo da GBS.", "Enter the full IP of the GBS."))
        if self.pagina == PAG_RESTAURAR:
            return self._restaurar(ip)
        usb = self.pagina == PAG_USB
        if usb and not ip and not dlg.askyesno(gu.APP_NAME, t(
                "Sem o IP da GBS não dá para guardar os presets antes de gravar (normal se o Wi-Fi parou de funcionar).\n\n"
                "Continuar mesmo assim, sem backup?",
                "Without the GBS IP the presets cannot be saved before writing (normal if Wi-Fi stopped working).\n\n"
                "Continue anyway, without a backup?")):
            return
        # a thread não pode ler variáveis do Tk: tudo é lido aqui
        arquivo = (self.v_fw_usb if usb else self.v_fw_ota).get().strip()
        porta, apagar = self.v_porta.get(), self.v_apagar.get()

        def operacao():
            if ip:
                self.log_fio(t("Fazendo backup dos dados da GBS antes de gravar ...", "Backing up the GBS data before writing ..."))
                gu.save_backup_snapshot(ip, self.log_fio, lambda v: self.progresso(v * 0.3), self.cancel)
                self.progresso(0)
            if usb:
                gu.usb_flash(porta, arquivo, apagar, self.log_fio)
            else:
                gu.ota_upload(ip, arquivo, self.log_fio, self.progresso, self.cancel)
        # a gravação por USB (esptool) não pode ser interrompida com segurança: ali o Cancelar fica desligado
        self.rodar(operacao, lambda _r: dlg.showinfo(gu.APP_NAME, t("Tudo certo! A GBS vai reiniciar.", "All good! The GBS will restart.")),
                   cancelavel=not usb)

    def _restaurar(self, ip):
        n = self.cb_backup.current()
        if n < 0:
            return dlg.showwarning(gu.APP_NAME, t("Escolha um backup para restaurar.", "Choose a backup to restore."))
        pasta = self.backups[n]
        with open(os.path.join(pasta, gu.BACKUP_INFO_FILE), encoding="utf-8") as f:
            info = json.load(f)
        aviso = t("Isso vai SOBRESCREVER os presets e as configurações atuais da GBS com os do backup de %s",
                  "This will OVERWRITE the current GBS presets and settings with those from the backup of %s") % info.get("timestamp", "?")
        if info.get("has_firmware"):
            aviso += t(", e regravar o firmware v%s por cima do atual", ", and write firmware v%s over the current one") % info.get("device_version", "?")
        if dlg.askyesno(gu.APP_NAME, aviso + t(".\n\nContinuar?", ".\n\nContinue?")):
            self.rodar(lambda: gu.restore_backup(ip, pasta, self.log_fio, self.progresso, self.cancel),
                       lambda _r: dlg.showinfo(gu.APP_NAME, t("Restauração concluída!", "Restore complete!")))

    def procurar_firmware(self):
        ip = self.ip()

        def operacao():
            return gu.fetch_latest_release_info() + (gu.fetch_device_version(ip) if ip else "",)
        self.rodar(operacao, self._firmware_encontrado, cancelavel=False)

    def _firmware_encontrado(self, achado):
        tag, url, nome, versao_gbs = achado
        if versao_gbs and not gu.is_newer_version(tag, versao_gbs):
            return dlg.showinfo(gu.APP_NAME, t("A GBS já está na versão mais recente (%s).", "The GBS already has the latest version (%s).") % versao_gbs)
        texto = t("Versão mais recente no GitHub: %s", "Latest version on GitHub: %s") % tag + "\n"
        texto += (t("Versão atual da GBS: %s", "Current GBS version: %s") % versao_gbs if versao_gbs else
                  t("(não consegui confirmar a versão atual da GBS: confira o IP)", "(could not confirm the current GBS version: check the IP)"))
        if not dlg.askyesno(gu.APP_NAME, texto + t("\n\nBaixar agora?", "\n\nDownload now?")):
            return
        destino = os.path.join(tempfile.gettempdir(), nome)

        def pronto(_r):
            self.v_fw_ota.set(destino)
            self.mostrar_pagina(PAG_OTA)
            dlg.showinfo(gu.APP_NAME, t("Firmware baixado!\nClique em 'Atualizar a GBS' para gravar agora.",
                                        "Firmware downloaded!\nClick 'Update the GBS' to write it now."))
        self.rodar(lambda: gu.download_github_asset(url, destino, self.log_fio, self.progresso_download), pronto)

    def sobre(self):
        dlg.showinfo(gu.APP_NAME, "%s %s · GBS-Control PT-BR\n%s\nmaniacogameroom.com.br\n\n%s" % (
            gu.APP_NAME, VERSION, t("Um projeto Maniaco Game Room", "A Maniaco Game Room project"),
            t("Firmware baseado no gbs-control, de ramapcsx2 e colaboradores. Gravação por USB: esptool.",
              "Firmware based on gbs-control, by ramapcsx2 and contributors. USB writing: esptool.")))

    # ---------- atualização do programa pelo GitHub (atualizador.py, o mesmo do MGR NES OS) ----------
    def verificar_atualizacoes(self, silencioso=False):
        def buscar():
            try:
                release, erro = atualizador.consultar(VERSION), None
            except atualizador.AtualizacaoErro as exc:
                release, erro = None, exc.texto(t)
            except Exception as exc:  # resposta inesperada: não pode derrubar o programa
                release, erro = None, str(exc)
            self.na_tela(self._atualizacao_consultada, release, erro, silencioso)
        threading.Thread(target=buscar, daemon=True).start()

    def _atualizacao_consultada(self, release, erro, silencioso):
        if erro or not release["nova"]:
            if silencioso:
                return
            if erro:
                return dlg.showwarning(gu.APP_NAME, t("Não foi possível verificar as atualizações.", "Could not check for updates.") + "\n\n" + erro)
            return dlg.showinfo(gu.APP_NAME, t("Você já está com a versão mais recente (%s).", "You already have the latest version (%s).") % VERSION)
        self.nova_versao = release
        self._mostrar_aviso_versao()
        if silencioso:
            self.log(t("Nova versão %s do programa disponível: clique no aviso à esquerda.",
                       "New program version %s available: click the notice on the left.") % release["tag"])
        else:
            self._janela_atualizacao(release)

    def _mostrar_aviso_versao(self):
        if self.nova_versao:
            self.aviso_versao.configure(text="⚠  " + t("Nova versão %s disponível\nClique para ver as novidades e atualizar.",
                                                       "New version %s available\nClick to see what is new and update.") % self.nova_versao["tag"])
            self.aviso_versao.pack(fill="x", padx=14, pady=(0, 14))

    def _janela_atualizacao(self, release):
        """As novidades da release (notas do GitHub) e o botão de baixar e atualizar."""
        c = self.cores
        exe, asset = atualizador.caminho_do_exe(), atualizador.escolher_asset(release)
        jan = tk.Toplevel(self, bg=c["fundo"], padx=16, pady=14)
        jan.title(t("Atualização disponível", "Update available"))
        jan.geometry("660x480")
        jan.transient(self)
        jan.after(50, lambda: self.pintar_barra_titulo(jan))
        tk.Label(jan, text=t("Versão %s disponível (a sua é %s).", "Version %s available (yours is %s).") % (release["tag"], VERSION),
                 fg=c["acento"], bg=c["fundo"], font=("Segoe UI", 13, "bold")).pack(anchor="w")
        tk.Label(jan, text=release["nome"] + ("  ·  " + release["publicada"] if release["publicada"] else ""), fg=c["sutil"],
                 bg=c["fundo"]).pack(anchor="w")
        bt = tk.Frame(jan, bg=c["fundo"])
        bt.pack(side="bottom", fill="x", pady=(10, 0))
        aviso = ""
        if not exe:
            aviso = t("Esta cópia roda pelo Python: baixe o .exe da release para atualizar.",
                      "This copy runs from Python: download the release .exe to update.")
        elif not asset:
            aviso = t("A release não traz o .exe do programa.", "The release has no program .exe.")
        elif not atualizador.pode_trocar(exe):
            aviso = t("Não há permissão para trocar o programa nesta pasta. Baixe o .exe da release e guarde numa pasta sua.",
                      "No permission to replace the program in this folder. Download the release .exe and keep it in a folder of yours.")
        if aviso:
            tk.Label(jan, text=aviso, fg=c["erro"], bg=c["fundo"], wraplength=620, justify="left").pack(side="bottom", anchor="w")
        notas = tk.Text(jan, wrap="word", bg=c["painel"], fg=c["texto"], relief="flat", padx=10, pady=8, font=("Segoe UI", 9))
        barra = ttk.Scrollbar(jan, orient="vertical", command=notas.yview)
        notas.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y", pady=(10, 0))
        notas.pack(side="left", fill="both", expand=True, pady=(10, 0))
        notas.insert("1.0", release["notas"] or t("(a release não traz notas)", "(the release has no notes)"))
        notas.configure(state="disabled")
        ttk.Button(bt, text=t("Baixar e atualizar", "Download and update"), style="Acento.TButton",
                   state="disabled" if aviso or self.busy else "normal",
                   command=lambda: (jan.destroy(), self._baixar_atualizacao(release, asset, exe))).pack(side="left")
        if release["url"].startswith("https://github.com/"):
            ttk.Button(bt, text=t("Abrir a página da release", "Open the release page"),
                       command=lambda: webbrowser.open(release["url"])).pack(side="left", padx=8)
        ttk.Button(bt, text=t("Agora não", "Not now"), command=jan.destroy).pack(side="right")

    def _baixar_atualizacao(self, release, asset, exe):
        """Baixa o .exe novo ao lado deste, confere o SHA-256 e, com o OK do usuário, fecha o programa e troca os arquivos."""
        if self.busy:  # a janela de novidades não é modal: outra operação pode ter começado
            return self._aviso_ocupado()

        def operacao():
            esperado = atualizador.sha256_esperado(release, asset)
            return atualizador.baixar(asset, esperado, exe + ".novo", lambda feito, total: self.progresso_download(feito / total if total else 0))

        def pronto(novo):
            if dlg.askyesno(gu.APP_NAME, t(
                    "Atualização baixada e conferida (SHA-256).\n\nFechar o programa e instalar a versão %s agora? Ele abre de novo sozinho.\n\n"
                    "O programa atual fica guardado como %s.",
                    "Update downloaded and verified (SHA-256).\n\nClose the program and install version %s now? It reopens by itself.\n\n"
                    "The current program is kept as %s.") % (release["tag"], os.path.basename(exe) + ".anterior")):
                atualizador.aplicar(novo, exe)
                self.after_idle(self.destroy)  # estamos dentro do _poll, que ainda usa a janela
        self.log(t("Baixando a atualização do programa ...", "Downloading the program update ..."))
        self.rodar(operacao, pronto)
