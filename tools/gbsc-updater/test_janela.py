"""Percorre a janela em todos os temas, idiomas e páginas, sem rede e sem GBS: py test_janela.py"""
import ast
import json
import os
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import atualizador
import gbsc_updater as gu
import janela


def visiveis(w):
    for f in w.winfo_children():
        if f.winfo_class() not in ("Menu", "Toplevel") and f.winfo_ismapped():
            yield f
            yield from visiveis(f)


class JanelaTest(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory(prefix="gbsc-janela-", ignore_cleanup_errors=True)
        self.addCleanup(pasta.cleanup)
        self.pasta = Path(pasta.name)
        caixas = {n: mock.Mock(return_value=True) for n in ("showinfo", "showwarning", "showerror", "askyesno")}
        for alvo in (mock.patch.object(janela, "CONFIG", self.pasta / "config" / "config.json"),   # nunca o config de verdade
                     mock.patch.object(gu, "backups_dir", lambda: str(self.pasta)),
                     mock.patch.object(gu, "list_serial_ports", lambda: ["COM7"]),
                     mock.patch.object(atualizador, "consultar", mock.Mock(side_effect=atualizador.AtualizacaoErro("sem rede"))),
                     mock.patch.multiple(janela.dlg, **caixas)):
            alvo.start()
            self.addCleanup(alvo.stop)
        self.caixas = caixas
        self.app = janela.App()
        self.addCleanup(self.app.destroy)
        self.app.attributes("-alpha", 0)
        self.app.update()

    def esperar(self):
        fim = time.time() + 10
        while self.app.busy and time.time() < fim:
            self.app.update()
            time.sleep(0.02)
        self.assertFalse(self.app.busy)

    def test_temas_idiomas_paginas(self):
        app = self.app
        for tamanho in ("1040x760", "900x620"):
            app.geometry(tamanho)
            for lingua in janela.IDIOMAS:
                for tema in janela.TEMAS:
                    app.v_idioma.set(lingua)
                    app.v_tema.set(tema)
                    app.trocar_aparencia()
                    app.update()
                    self.assertEqual(json.loads(janela.CONFIG.read_text())["tema"], tema)
                    self.assertEqual(app["bg"], janela.TEMAS[tema]["fundo"])
                    for pagina in range(3):
                        app.mostrar_pagina(pagina)
                        app.update()
                        for w in visiveis(app):
                            onde = (tamanho, lingua, tema, pagina, str(w), w.winfo_class())
                            if w.winfo_class() in ("Label", "TButton", "Button", "TCheckbutton", "TEntry", "TCombobox"):
                                self.assertGreaterEqual(w.winfo_height(), w.winfo_reqheight() - 1, onde)
                                if w.winfo_class() not in ("TEntry", "TCombobox"):
                                    self.assertGreaterEqual(w.winfo_width(), w.winfo_reqwidth() - 1, onde)
                            self.assertLessEqual(w.winfo_rootx() + w.winfo_width(), app.winfo_rootx() + app.winfo_width(), onde)
                            self.assertLessEqual(w.winfo_rooty() + w.winfo_height(), app.winfo_rooty() + app.winfo_height(), onde)
                        self.assertGreaterEqual(app.relatorio.winfo_height(), 60, (tamanho, lingua, tema, pagina))
        self.assertEqual(app.b_enviar["text"], "Restore")

    def test_envio_faz_backup_antes_e_ip_incompleto_nao_envia(self):
        ordem = []
        with mock.patch.object(gu, "save_backup_snapshot", lambda ip, *a: ordem.append(("backup", ip))), \
             mock.patch.object(gu, "ota_upload", lambda ip, arq, *a: ordem.append(("ota", ip, arq))), \
             mock.patch.object(gu, "usb_flash", lambda porta, arq, apagar, log: ordem.append(("usb", porta, arq, apagar))):
            self.app.iniciar()                              # 192.168.0. inicial: incompleto
            self.assertEqual(ordem, [])
            self.caixas["showwarning"].assert_called_once()
            self.app.v_ip.set("10.0.0.9")
            self.app.v_fw_ota.set("a.bin")
            self.app.iniciar()
            self.esperar()
            self.app.v_ip.set("")
            self.app.v_fw_usb.set("b.bin")
            self.app.mostrar_pagina(janela.PAG_USB)
            self.app.iniciar()
            self.esperar()
        self.assertEqual(ordem, [("backup", "10.0.0.9"), ("ota", "10.0.0.9", "a.bin"), ("usb", "COM7", "b.bin", False)])

    def test_backup_falhou_nao_grava_e_nao_fecha_no_meio(self):
        solta, ota = threading.Event(), mock.Mock()

        def falha(*_a):
            solta.wait(5)
            raise gu.UpdateError("sem GBS")
        with mock.patch.object(gu, "save_backup_snapshot", falha), mock.patch.object(gu, "ota_upload", ota):
            self.app.v_ip.set("10.0.0.9")
            self.app.iniciar()
            self.app.fechar()                               # ocupado: só avisa
            self.assertTrue(self.app.winfo_exists())
            solta.set()
            self.esperar()
        ota.assert_not_called()
        self.caixas["showerror"].assert_called_once_with(gu.APP_NAME, "sem GBS")

    def test_restaurar_usa_o_backup_escolhido(self):
        for nome in ("20260101-000000", "20260202-000000"):
            (self.pasta / nome).mkdir()
            (self.pasta / nome / gu.BACKUP_INFO_FILE).write_text(json.dumps({"timestamp": nome, "device_version": "1.0.5"}))
        self.app.v_ip.set("10.0.0.9")
        self.app.mostrar_pagina(janela.PAG_RESTAURAR)
        self.app.cb_backup.current(1)
        escolhido = self.app.backups[1]
        with mock.patch.object(gu, "restore_backup", mock.Mock()) as restaura:
            self.app.iniciar()
            self.esperar()
        self.assertEqual(restaura.call_args[0][:2], ("10.0.0.9", escolhido))

    def test_aviso_de_versao_nova(self):
        release = dict(tag="v9.0.0", versao="9.0.0", nome="v9", notas="novidades", url="https://github.com/x", publicada="", assets=[], nova=True)
        self.app._atualizacao_consultada(release, None, True)
        self.app.update()
        self.assertIn("v9.0.0", self.app.aviso_versao["text"])
        self.assertTrue(self.app.aviso_versao.winfo_ismapped())
        self.app._janela_atualizacao(release)
        self.app.update()

    def test_config_estragado_volta_ao_padrao(self):
        janela.CONFIG.parent.mkdir(exist_ok=True)
        for texto in ("{", "[]", '{"tema": "x", "idioma": 3}', '{"tema": []}'):
            janela.CONFIG.write_text(texto)
            self.assertEqual(janela.ler_config()["tema"], "noite")


class TextosTest(unittest.TestCase):
    def test_versao_do_programa_e_a_do_firmware_incluido(self):
        self.assertRegex(gu.app_version(), r"^\d+\.\d+\.\d+$")
        self.assertIn("v%s.bin" % gu.app_version(), gu.bundled_firmware())

    def test_traducoes_tem_os_mesmos_campos(self):
        pares = []
        for arq in ("gbsc_updater.py", "janela.py"):
            for no in ast.walk(ast.parse(Path(os.path.dirname(os.path.abspath(__file__)), arq).read_text(encoding="utf-8"))):
                if isinstance(no, ast.Call) and getattr(no.func, "id", "") == "t" and len(no.args) == 2:
                    pares.append([ast.literal_eval(a) for a in no.args])
        self.assertGreater(len(pares), 60)
        for pt, en in pares:
            self.assertEqual(re.findall(r"%[sd]", pt), re.findall(r"%[sd]", en), pt)


if __name__ == "__main__":
    unittest.main()
