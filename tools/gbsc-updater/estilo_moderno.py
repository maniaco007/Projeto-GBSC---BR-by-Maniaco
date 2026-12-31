"""Aparência moderna dos widgets ttk (botões e campos arredondados, caixas de marcar, rolagem fina).

Tudo desenhado com o Pillow na hora, nas cores do tema escolhido: sem arquivo de imagem nem pacote novo.
aplicar(style, cores) troca o tema 'clam' já configurado por app.py; as cores vêm do dicionário do tema.
"""
from PIL import Image, ImageDraw, ImageTk

_REFS = []          # as imagens precisam continuar referenciadas, senão o Tk as perde
_CONTA = [0]        # nome novo a cada aplicação (um elemento ttk não pode ser recriado com o mesmo nome)
ESC = 4             # desenha 4x maior e reduz: bordas lisas


def _rgb(h):
    h = h.lstrip('#')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mistura(a, b, k):
    """Cor a com k (0 a 1) de b."""
    x, y = _rgb(a), _rgb(b)
    return '#%02x%02x%02x' % tuple(round(p + (q - p) * k) for p, q in zip(x, y))


def _caixa(w, h, raio, fundo, borda=None, espessura=1):
    img = Image.new('RGBA', (w * ESC, h * ESC), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle([0, 0, w * ESC - 1, h * ESC - 1], raio * ESC, fill=fundo,
                                          outline=borda, width=espessura * ESC if borda else 0)
    return img.resize((w, h), Image.LANCZOS)


def _foto(img):
    f = ImageTk.PhotoImage(img)
    _REFS.append(f)
    return f


def _marca(tam, fundo, borda, cor_marca=None, redondo=False, ponto=False):
    """Caixa de marcar (quadrada) ou de escolha (redonda); cor_marca desenha o V (ou o ponto)."""
    img = Image.new('RGBA', (tam * ESC, tam * ESC), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    caixa = [1 * ESC, 1 * ESC, (tam - 1) * ESC - 1, (tam - 1) * ESC - 1]
    if redondo:
        d.ellipse(caixa, fill=fundo, outline=borda, width=ESC)
    else:
        d.rounded_rectangle(caixa, 4 * ESC, fill=fundo, outline=borda, width=ESC)
    if cor_marca and ponto:
        c = tam * ESC // 2
        r = int(tam * ESC * 0.2)
        d.ellipse([c - r, c - r, c + r, c + r], fill=cor_marca)
    elif cor_marca:
        p = [(0.27, 0.52), (0.44, 0.69), (0.74, 0.32)]
        d.line([(x * tam * ESC, y * tam * ESC) for x, y in p], fill=cor_marca, width=int(ESC * 2.2), joint='curve')
    img = img.resize((tam, tam), Image.LANCZOS)
    larga = Image.new('RGBA', (tam + 8, tam), (0, 0, 0, 0))        # folga transparente entre a caixa e o texto
    larga.paste(img, (0, 0))
    return larga


def aplicar(s, c):
    """s: ttk.Style; c: cores do tema (fundo, painel, campo, botao, texto, sutil, apagado, acento, destaque,
    sobre_acento). Chamar depois de s.theme_use('clam')."""
    _CONTA[0] += 1
    n = _CONTA[0]
    fundo, painel, campo, botao, texto = c['fundo'], c['painel'], c['campo'], c['botao'], c['texto']
    borda = mistura(fundo, texto, 0.16)
    claro_escuro = sum(_rgb(fundo)) > 380          # tema claro?
    s.configure('.', font=('Segoe UI', 10))

    # ---------- botões: neutro e de destaque (verde)
    def botoes(nome, cor, cor_texto, hover):
        normal = _foto(_caixa(32, 32, 8, cor))
        sobre = _foto(_caixa(32, 32, 8, hover))
        preso = _foto(_caixa(32, 32, 8, mistura(cor, '#000000', 0.18)))
        inativo = _foto(_caixa(32, 32, 8, mistura(fundo, cor, 0.35)))
        el = 'mb%d.%s' % (n, nome)
        s.element_create(el, 'image', normal, ('disabled', inativo), ('pressed', preso), ('active', sobre),
                         border=10, padding=(2, 1), sticky='nsew')
        estilo = 'TButton' if nome == 'neutro' else 'Acento.TButton'
        s.layout(estilo, [(el, {'sticky': 'nswe', 'children': [('Button.padding', {'sticky': 'nswe', 'children': [
            ('Button.label', {'sticky': 'nswe'})]})]})])
        s.configure(estilo, padding=(14, 6), foreground=cor_texto, background=fundo, anchor='center', relief='flat',
                    borderwidth=0, focuscolor=cor)
        s.map(estilo, foreground=[('disabled', c['apagado'])], background=[('active', fundo), ('pressed', fundo)])
    botoes('neutro', botao, texto, mistura(botao, texto, 0.12))
    botoes('destaque', c['destaque'], c['sobre_acento'], mistura(c['destaque'], '#ffffff', 0.15))

    # ---------- caixas de marcar e de escolha
    for nome, redondo, ponto in (('Checkbutton', False, False), ('Radiobutton', True, True)):
        livre = _foto(_marca(20, campo, borda, redondo=redondo))
        livre_sobre = _foto(_marca(20, campo, c['acento'], redondo=redondo))
        marcado = _foto(_marca(20, c['destaque'], c['destaque'], c['sobre_acento'], redondo, ponto))
        inativo = _foto(_marca(20, fundo, borda, redondo=redondo))
        el = 'mi%d.%s' % (n, nome)
        s.element_create(el, 'image', livre, ('disabled', inativo), ('selected', marcado), ('active', livre_sobre),
                         sticky='')
        s.layout('T' + nome, [(nome + '.padding', {'sticky': 'nswe', 'children': [
            (el, {'side': 'left', 'sticky': ''}),
            (nome + '.focus', {'side': 'left', 'sticky': 'w', 'children': [(nome + '.label', {'sticky': 'nswe'})]})]})])
        s.configure('T' + nome, background=fundo, foreground=texto, padding=(2, 4), focuscolor=fundo)
        s.map('T' + nome, background=[('active', fundo)], foreground=[('disabled', c['apagado'])])

    # ---------- campos de texto e lista suspensa
    normal = _foto(_caixa(32, 32, 8, campo, borda))
    foco = _foto(_caixa(32, 32, 8, campo, c['acento'], 2))
    el = 'mf%d.campo' % n
    s.element_create(el, 'image', normal, ('focus', foco), border=10, padding=(1, 1), sticky='nsew')
    s.layout('TEntry', [(el, {'sticky': 'nswe', 'children': [('Entry.padding', {'sticky': 'nswe', 'children': [
        ('Entry.textarea', {'sticky': 'nswe'})]})]})])
    s.layout('TCombobox', [(el, {'sticky': 'nswe', 'children': [
        ('Combobox.downarrow', {'side': 'right', 'sticky': 'ns'}),
        ('Combobox.padding', {'expand': '1', 'sticky': 'nswe', 'children': [('Combobox.textarea', {'sticky': 'nswe'})]})]})])
    for e in ('TEntry', 'TCombobox'):
        s.configure(e, padding=(8, 6), foreground=texto, fieldbackground=campo, insertcolor=texto, borderwidth=0)
    s.configure('TCombobox', background=campo, arrowcolor=c['sutil'], arrowsize=14, bordercolor=campo,
                lightcolor=campo, darkcolor=campo)
    s.map('TCombobox', fieldbackground=[('readonly', campo)], selectbackground=[('readonly', campo)],
          selectforeground=[('readonly', texto)], background=[('active', campo)])
    s.configure('TSpinbox', fieldbackground=campo, background=botao, foreground=texto, arrowcolor=texto,
                bordercolor=borda, lightcolor=campo, darkcolor=campo, padding=(6, 5))

    # ---------- listas (Treeview), cartões (Labelframe), rolagem e progresso
    selecionado = mistura(painel, c['acento'], 0.32 if not claro_escuro else 0.25)
    s.configure('Treeview', background=painel, fieldbackground=painel, foreground=texto, rowheight=30,
                borderwidth=0, bordercolor=painel, lightcolor=painel, darkcolor=painel, font=('Segoe UI', 10))
    s.map('Treeview', background=[('selected', selecionado)], foreground=[('selected', texto)])
    s.configure('Treeview.Heading', background=mistura(painel, texto, 0.06), foreground=c['sutil'], relief='flat',
                borderwidth=0, padding=(10, 8), font=('Segoe UI', 9, 'bold'), bordercolor=painel,
                lightcolor=painel, darkcolor=painel)
    s.map('Treeview.Heading', background=[('active', mistura(painel, texto, 0.12))])
    s.configure('TLabelframe', background=fundo, bordercolor=borda, lightcolor=borda, darkcolor=borda,
                borderwidth=1, relief='solid')
    s.configure('TLabelframe.Label', background=fundo, foreground=texto, font=('Segoe UI', 10, 'bold'))
    s.layout('Vertical.TScrollbar', [('Vertical.Scrollbar.trough', {'sticky': 'ns', 'children': [
        ('Vertical.Scrollbar.thumb', {'expand': '1', 'sticky': 'nswe'})]})])
    s.configure('Vertical.TScrollbar', width=11, background=mistura(fundo, texto, 0.22), troughcolor=fundo,
                bordercolor=fundo, lightcolor=mistura(fundo, texto, 0.22), darkcolor=mistura(fundo, texto, 0.22),
                gripcount=0, relief='flat', borderwidth=0)
    s.map('Vertical.TScrollbar', background=[('active', mistura(fundo, texto, 0.40))],
          lightcolor=[('active', mistura(fundo, texto, 0.40))], darkcolor=[('active', mistura(fundo, texto, 0.40))])
    s.configure('Horizontal.TProgressbar', thickness=10, background=c['destaque'], troughcolor=campo,
                bordercolor=campo, lightcolor=c['destaque'], darkcolor=c['destaque'])
    s.configure('TSeparator', background=borda)
