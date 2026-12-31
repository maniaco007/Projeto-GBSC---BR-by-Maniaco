"""A troca do .exe pelo roteiro do atualizador, com arquivos de mentira numa pasta com espaço e acento.

Uso: python test_atualizador.py
Roda a troca num pythonw (sem console), como o .exe do programa: lançado de um python com console, o roteiro para no
`ping` e o teste falharia por causa do ambiente, não do roteiro. Não cobre baixar da release nem reabrir o programa."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import atualizador


def filho(pasta):
    exe = Path(pasta) / "prog.exe"
    novo = Path(str(exe) + ".novo")
    exe.write_bytes(b"velho")
    novo.write_bytes(b"novo")
    script = Path(atualizador.aplicar(str(novo), str(exe), iniciar=False))
    for _ in range(40):
        if not novo.exists() and not script.exists():
            break
        time.sleep(1)
    (Path(pasta) / "resultado.txt").write_text("ok" if exe.read_bytes() == b"novo" and Path(str(exe) + ".anterior").read_bytes() == b"velho"
                                               and not novo.exists() and not script.exists() else "falhou", encoding="utf-8")


def baixar_da_release():
    """Release simulada: acha o .exe, tira o SHA-256 do SHA256SUMS.txt e recusa um arquivo que não bate."""
    base = "https://github.com/x/"
    conteudo = b"MZ" + bytes(2_000_000)
    arquivos = {"GBSC-Updater.exe": conteudo, "GBSC-Updater-Windows.zip": b"zip",
                "SHA256SUMS.txt": ("%s  GBSC-Updater.exe\n" % hashlib.sha256(conteudo).hexdigest()).encode()}
    dados = {"tag_name": "v1.0.7", "name": "v1.0.7", "body": "notas", "html_url": base, "published_at": "2027-01-01T00:00:00Z",
             "assets": [{"name": n, "browser_download_url": base + n, "size": len(c)} for n, c in arquivos.items()]}

    class Resposta(io.BytesIO):
        headers = {}

        def geturl(self):
            return base

    def abrir(pedido, timeout=0):
        nome = pedido.full_url.rsplit("/", 1)[1]
        return Resposta(arquivos.get(nome) or json.dumps(dados).encode())
    release = atualizador.consultar("1.0.6", abrir=abrir)
    assert release["nova"] and not atualizador.consultar("1.0.7", abrir=abrir)["nova"]
    asset = atualizador.escolher_asset(release)
    esperado = atualizador.sha256_esperado(release, asset, abrir=abrir)
    with tempfile.TemporaryDirectory() as pasta:
        destino = str(Path(pasta) / "a.novo")
        atualizador.baixar(asset, esperado, destino, abrir=abrir)
        assert Path(destino).read_bytes() == conteudo
        arquivos["GBSC-Updater.exe"] = conteudo[:-1] + b"x"
        try:
            atualizador.baixar(asset, esperado, destino, abrir=abrir)
        except atualizador.AtualizacaoErro:
            return
    raise AssertionError("aceitou um .exe com SHA-256 errado")


def main():
    baixar_da_release()
    with tempfile.TemporaryDirectory(prefix="gbsc-atualização teste-", ignore_cleanup_errors=True) as pasta:
        subprocess.run([str(Path(sys.executable).with_name("pythonw.exe")), __file__, pasta], check=True, timeout=120)
        assert (Path(pasta) / "resultado.txt").read_text(encoding="utf-8") == "ok", "o roteiro não trocou o .exe"
    print("ok")


if __name__ == "__main__":
    filho(sys.argv[1]) if len(sys.argv) > 1 else main()
