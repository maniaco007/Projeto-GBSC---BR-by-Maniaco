"""Caixas de diálogo no tema e com o ícone do programa (cópia das caixas do MGR NES OS · Gerenciador, só com as usadas aqui).
Os nomes e os parâmetros seguem os de `tkinter.messagebox`. O seletor de arquivo continua sendo o do Windows."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

_app = None
_pintar = None


def configurar(app, pintar_barra_titulo):
    """O App registra a si mesmo (cores atuais, idioma, ícone) e a função que pinta a barra de título."""
    global _app, _pintar
    _app, _pintar = app, pintar_barra_titulo


def _nova(parent, titulo):
    c = _app.cores
    pai = parent if isinstance(parent, (tk.Tk, tk.Toplevel)) else _app
    jan = tk.Toplevel(pai)
    jan.withdraw()
    jan.title(titulo)
    jan.configure(bg=c["fundo"])
    jan.resizable(False, False)
    try:
        jan.iconbitmap(_app.arquivo_icone)
    except tk.TclError:
        pass
    jan.transient(pai)
    jan._pai = pai
    return jan


def _mostrar(jan):
    jan.update_idletasks()
    p = jan._pai
    x = p.winfo_rootx() + (p.winfo_width() - jan.winfo_reqwidth()) // 2
    y = p.winfo_rooty() + (p.winfo_height() - jan.winfo_reqheight()) // 3
    jan.geometry("+%d+%d" % (max(0, x), max(0, y)))
    jan.deiconify()
    jan.after(50, lambda: _pintar(jan))
    jan.lift()
    jan.focus_force()
    jan.grab_set()
    jan.wait_window()


def _botoes(jan, itens, padrao, cancelar):
    """itens: [(rótulo, valor)] da esquerda para a direita; o `padrao` (Enter) fica em destaque; `cancelar` (Esc) é o valor do Esc."""
    c = _app.cores
    res = {"v": cancelar}
    rod = tk.Frame(jan, bg=c["fundo"])
    rod.pack(fill="x", padx=18, pady=(8, 16))

    def fechar(v):
        res["v"] = v
        jan.destroy()
    for rotulo, valor in reversed(itens):
        b = ttk.Button(rod, text=rotulo, style="Acento.TButton" if valor == padrao else "TButton", command=lambda v=valor: fechar(v))
        b.pack(side="right", padx=(8, 0))
        if valor == padrao:
            jan.bind("<Return>", lambda _e, v=valor: fechar(v))
    jan.bind("<Escape>", lambda _e: fechar(cancelar))
    jan.protocol("WM_DELETE_WINDOW", lambda: fechar(cancelar))
    return res


def _corpo(jan, texto, glifo, cor):
    c = _app.cores
    corpo = tk.Frame(jan, bg=c["fundo"])
    corpo.pack(padx=22, pady=(20, 6))
    tk.Label(corpo, text=glifo, fg=cor, bg=c["fundo"], font=("Segoe UI", 26)).pack(side="left", anchor="n", padx=(0, 16))
    tk.Label(corpo, text=texto, fg=c["texto"], bg=c["fundo"], justify="left", anchor="w", wraplength=520,
             font=("Segoe UI", 10)).pack(side="left")


def _mensagem(titulo, texto, glifo, cor, parent):
    jan = _nova(parent, titulo)
    _corpo(jan, texto, glifo, cor)
    _botoes(jan, [("OK", True)], True, True)
    _mostrar(jan)


def showinfo(title, message, parent=None, **_):
    _mensagem(title, message, "ℹ", _app.cores["acento"], parent)


def showwarning(title, message, parent=None, **_):
    _mensagem(title, message, "⚠", _app.cores["acento"], parent)


def showerror(title, message, parent=None, **_):
    _mensagem(title, message, "✖", _app.cores["erro"], parent)


def _pergunta(titulo, texto, itens, padrao, cancelar, parent):
    jan = _nova(parent, titulo)
    _corpo(jan, texto, "?", _app.cores["acento"])
    res = _botoes(jan, itens, padrao, cancelar)
    _mostrar(jan)
    return res["v"]


def askyesno(title, message, parent=None, **_):
    t = _app.t
    return _pergunta(title, message, [(t("Sim", "Yes"), True), (t("Não", "No"), False)], True, False, parent)
