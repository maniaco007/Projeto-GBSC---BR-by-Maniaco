"""Atualização do programa pelas Releases do GitHub (sem janela: janela.py só chama estas funções).
Cópia do atualizador do MGR NES OS; mudam só o repositório, o nome do .exe, o agente e o SHA256SUMS.txt.

Fluxo: consultar() -> escolher_asset() -> baixar() (confere o SHA-256) -> aplicar() (troca o .exe e guarda o anterior ao
lado). O programa é UM .exe (PyInstaller onefile); mesmo desenho do atualizador do MGR-GB OS. Só HTTPS e só
hospedagem do GitHub; nada é executado antes de o SHA-256 bater; o .exe antigo fica como <nome>.exe.anterior para voltar à
mão. Os backups (ao lado do .exe) e o config (%LOCALAPPDATA%\\GBSC Updater) ficam fora do .exe, então a troca não os toca."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

REPOSITORIO = "maniaco007/Projeto-GBSC---BR-by-Maniaco"
API_RELEASE = "https://api.github.com/repos/%s/releases/latest"
PADRAO_EXE = r"^GBSC-Updater.*\.exe$"
HOSTS = ("api.github.com", "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
AGENTE = {"User-Agent": "GBSC-Updater", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
BLOCO = 256 * 1024


class AtualizacaoErro(Exception):
    """Mensagem pronta para o usuário, em português e em inglês."""

    def __init__(self, pt, en=None):
        super().__init__(pt)
        self.pt, self.en = pt, en or pt

    def texto(self, t):
        return t(self.pt, self.en)


def versao_tupla(texto):
    """'v1.2' -> (1, 2, 0); '1.10.3-beta' -> (1, 10, 3); sem número -> None."""
    n = [int(x) for x in re.findall(r"\d+", str(texto))[:3]]
    return tuple(n + [0] * (3 - len(n))) if n else None


def _url_segura(url):
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or p.hostname not in HOSTS:
        raise AtualizacaoErro("Endereço fora do GitHub recusado: %s" % url, "Address outside GitHub refused: %s" % url)
    return url


def _pedir(url, abrir, timeout=30):
    return abrir(urllib.request.Request(_url_segura(url), headers=AGENTE), timeout=timeout)


def consultar(atual, repositorio=REPOSITORIO, abrir=urllib.request.urlopen):
    """Última release publicada (rascunhos e pré-lançamentos ficam de fora).
    Devolve dict: tag, versao, nome, notas, url, publicada, assets, nova (mais nova que `atual`)."""
    try:
        with _pedir(API_RELEASE % repositorio, abrir) as r:
            dados = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise AtualizacaoErro("Nenhuma release encontrada (o repositório pode ser privado ou ainda não ter releases).",
                                  "No release found (the repository may be private or have no releases yet).")
        if e.code in (403, 429):
            raise AtualizacaoErro("O GitHub limitou as consultas por enquanto. Tente de novo mais tarde.",
                                  "GitHub is limiting requests for now. Try again later.")
        raise AtualizacaoErro("O GitHub respondeu com erro %d." % e.code, "GitHub answered with error %d." % e.code)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise AtualizacaoErro("Não foi possível falar com o GitHub: %s" % getattr(e, "reason", e),
                              "Could not reach GitHub: %s" % getattr(e, "reason", e))
    tag = dados.get("tag_name") or ""
    nova, atual_t = versao_tupla(tag), versao_tupla(atual)
    return dict(tag=tag, versao=nova, nome=dados.get("name") or tag, notas=limpar_notas(dados.get("body") or ""),
                url=dados.get("html_url") or "", publicada=(dados.get("published_at") or "")[:10],
                assets=[dict(nome=a.get("name", ""), url=a.get("browser_download_url", ""), tamanho=a.get("size", 0),
                             sha256=_digest(a)) for a in dados.get("assets", [])],
                nova=bool(nova and atual_t and nova > atual_t))


def _digest(asset):
    d = asset.get("digest") or ""
    return d[7:].lower() if d.lower().startswith("sha256:") else None


def limpar_notas(markdown):
    """Notas da release em texto simples (títulos, negrito, código e links sem a sintaxe)."""
    s = markdown.replace("\r\n", "\n")
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", s)
    s = re.sub(r"^[ \t]*\|?[ \t:|-]*-[ \t:|-]*\|?[ \t]*$\n?", "", s, flags=re.M)         # linha |---|---| das tabelas
    s = re.sub(r"^[ \t]*\|(.*)\|[ \t]*$", lambda m: " — ".join(c.strip() for c in m.group(1).split("|")), s, flags=re.M)
    s = re.sub(r"^#{1,6}\s*", "", s, flags=re.M)
    s = re.sub(r"(\*\*|__|`)", "", s)
    s = re.sub(r"^[ \t]*[-*][ \t]+", "• ", s, flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def escolher_asset(release, padrao=PADRAO_EXE):
    """O .exe do programa entre os arquivos da release (None se não houver)."""
    for a in release["assets"]:
        if re.match(padrao, a["nome"], re.I):
            return a
    return None


def sha256_esperado(release, asset, abrir=urllib.request.urlopen):
    """SHA-256 do arquivo: o campo digest da API, senão <arquivo>.sha256, SHA256SUMS ou SHA256SUMS.txt da release."""
    if asset.get("sha256"):
        return asset["sha256"]
    for a in release["assets"]:
        if a["nome"] in (asset["nome"] + ".sha256", "SHA256SUMS", "SHA256SUMS.txt"):
            with _pedir(a["url"], abrir) as r:
                for linha in r.read().decode("utf-8", "replace").splitlines():
                    partes = linha.split()
                    if partes and re.fullmatch(r"[0-9a-fA-F]{64}", partes[0]) and (
                            len(partes) == 1 or partes[-1].lstrip("*") == asset["nome"]):
                        return partes[0].lower()
    return None


def baixar(asset, esperado, destino, progresso=None, abrir=urllib.request.urlopen):
    """Baixa para `destino` (por um .parcial) e só o entrega com o SHA-256 igual ao esperado.
    progresso(feito, total) pode lançar uma exceção para cancelar (o .parcial é apagado)."""
    if not esperado:
        raise AtualizacaoErro("A release não traz o SHA-256 do arquivo; a atualização não pode ser conferida.",
                              "The release has no SHA-256 for the file; the update cannot be verified.")
    parcial = destino + ".parcial"
    h = hashlib.sha256()
    try:
        with _pedir(asset["url"], abrir, timeout=60) as r, open(parcial, "wb") as f:
            total = int(r.headers.get("Content-Length") or asset.get("tamanho") or 0)
            feito = 0
            while True:
                bloco = r.read(BLOCO)
                if not bloco:
                    break
                f.write(bloco)
                h.update(bloco)
                feito += len(bloco)
                if progresso:
                    progresso(feito, total)
        if h.hexdigest() != esperado.lower():
            raise AtualizacaoErro("O arquivo baixado não confere com o SHA-256 da release; foi descartado.",
                                  "The downloaded file does not match the release SHA-256; it was discarded.")
        os.replace(parcial, destino)
    except BaseException:
        if os.path.exists(parcial):
            os.remove(parcial)
        raise
    return destino


def caminho_do_exe(compilado=False):
    """.exe em uso, ou None rodando pelo Python (aí não há o que trocar). Nuitka onefile (compilado=True, o app.py sabe pelo
    __compiled__): o .exe de origem é o argv[0], porque sys.executable aponta para a pasta temporária onde ele se descompacta.
    PyInstaller: sys.executable."""
    if getattr(sys, "frozen", False):
        return sys.executable
    if compilado:
        return os.path.abspath(sys.argv[0])
    return None


def pode_trocar(exe):
    """A troca renomeia o .exe e põe outro no lugar: precisa poder escrever na pasta dele (ex.: não vale em Arquivos de Programas)."""
    return os.access(os.path.dirname(os.path.abspath(exe)), os.W_OK)


def roteiro(iniciar=True):
    """Texto do .cmd que faz a troca: espera o programa soltar o .exe, move o atual para <exe>.anterior, põe o novo no lugar (se
    falhar, devolve o anterior) e reabre o programa. Os caminhos chegam pelas variáveis MGR_EXE e MGR_NOVO (aplicar), não
    escritos no arquivo: sem console o `chcp` não vale, o cmd lê o .cmd na página de código do sistema e um caminho com
    acento (pasta do usuário "João") saía errado; a troca falhava e o programa não reabria."""
    # a espera usa `ping` (1 s por tentativa), que funciona sem console; `timeout` volta na hora nesse caso e gastaria as tentativas
    linhas = ["@echo off", "ping -n 3 127.0.0.1 >nul",
              "for /l %%i in (1,1,40) do (",
              '  if exist "%MGR_EXE%.anterior" del /f /q "%MGR_EXE%.anterior" >nul 2>&1',
              '  move /y "%MGR_EXE%" "%MGR_EXE%.anterior" >nul 2>&1 && goto trocou',
              "  ping -n 2 127.0.0.1 >nul",
              ")",
              "exit /b 1",
              ":trocou",
              "for /l %%i in (1,1,40) do (",                    # o antivírus pode estar olhando o arquivo novo: tenta de novo
              '  move /y "%MGR_NOVO%" "%MGR_EXE%" >nul 2>&1 && goto pronto',
              "  ping -n 2 127.0.0.1 >nul",
              ")",
              'move /y "%MGR_EXE%.anterior" "%MGR_EXE%" >nul 2>&1',
              "exit /b 2",
              ":pronto"]
    if iniciar:
        linhas.append('start "" "%MGR_EXE%"')
    linhas.append('(goto) 2>nul & del /f /q "%~f0"')
    return "\n".join(linhas) + "\n"


def aplicar(novo, exe, iniciar=True):
    """Troca `exe` por `novo` depois que o programa fecha (roda um .cmd solto; quem chama fecha o programa logo em seguida)."""
    pasta = tempfile.mkdtemp(prefix="atualizar-gbsc-")
    script = os.path.join(pasta, "atualizar.cmd")
    with open(script, "w", encoding="ascii", newline="\r\n") as f:
        f.write(roteiro(iniciar))
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(["cmd", "/c", script], creationflags=flags, close_fds=True,
                     env=dict(os.environ, MGR_EXE=exe, MGR_NOVO=novo, PYINSTALLER_RESET_ENVIRONMENT="1"))   # o .exe reaberto se descompacta de novo
    return script
