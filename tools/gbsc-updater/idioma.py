"""Textos em português e inglês: t("Gravar", "Write")."""
LANG = "pt"


def t(pt, en):
    return en if LANG == "en" else pt
