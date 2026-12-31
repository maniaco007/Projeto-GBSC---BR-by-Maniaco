#!/usr/bin/env python3
"""
GBSC Updater - grava o firmware GBS-Control PT-BR na sua GBS.

Duas formas de uso:
  1. Atualizar por Wi-Fi (OTA): a GBS ja esta rodando o GBS-Control e ligada na
     mesma rede. So informar o IP e escolher o arquivo do firmware.
  2. Gravar por USB: primeira instalacao (ou aparelho que nao liga mais o
     Wi-Fi). Liga a GBS no computador com um cabo USB.

Modo texto (sem janela), util para testes:
    python gbsc_updater.py --ota 192.168.0.70 firmware/GBSC-PTBR.bin
"""

import argparse
import datetime
import glob
import hashlib
import json
import os
import re
import socket
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from idioma import t

APP_NAME = "GBSC Updater"
OTA_PORT = 8266
CHUNK = 1460
MIN_FW = 200 * 1024
MAX_FW = 1044464  # tamanho maximo de programa da D1 mini (layout 4m1m)
GITHUB_REPO = "maniaco007/Projeto-GBSC---BR-by-Maniaco"
BACKUP_INFO_FILE = "info.json"
BACKUP_DATA_FILE = "data.bin"
BACKUP_FIRMWARE_FILE = "firmware.bin"


class UpdateError(Exception):
    pass


def resource_dir():
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def app_dir():
    """Onde o proprio executavel (ou script) mora - diferente de
    resource_dir(): num .exe onefile, resource_dir() aponta pra uma pasta
    temporaria (_MEIPASS) que e apagada quando o programa fecha, entao
    coisas que precisam sobreviver entre execucoes (backups) nao podem
    ir la."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def backups_dir():
    d = os.path.join(app_dir(), "backups")
    os.makedirs(d, exist_ok=True)
    return d


def list_backups():
    """Lista os backups salvos (mais recente primeiro), cada um como
    (pasta, info_dict)."""
    result = []
    for name in sorted(os.listdir(backups_dir()), reverse=True):
        folder = os.path.join(backups_dir(), name)
        info_path = os.path.join(folder, BACKUP_INFO_FILE)
        if os.path.isfile(info_path):
            try:
                with open(info_path, "r", encoding="utf-8") as f:
                    info = json.load(f)
            except Exception:  # noqa: BLE001
                continue
            result.append((folder, info))
    return result


_FIRMWARE_VERSION_RE = re.compile(r"[vV](\d+)\.(\d+)\.(\d+)")


def _firmware_sort_key(path):
    """Chave de ordenacao ciente de versao: extrai X.Y.Z do nome do arquivo
    (ex.: GBSC-PTBR-v1.0.10.bin) e ordena pela tupla numerica, para que
    v1.0.10 nao fique "menor" que v1.0.9 como aconteceria numa ordenacao
    puramente lexicografica. Nomes que nao batem com o padrao ficam sempre
    antes dos que batem (nunca viram "o mais novo" por engano) e, entre si,
    mantem o antigo desempate lexicografico."""
    match = _FIRMWARE_VERSION_RE.search(os.path.basename(path))
    if match:
        return (1, tuple(int(part) for part in match.groups()), path)
    return (0, (), path)


def bundled_firmware():
    files = sorted(
        glob.glob(os.path.join(resource_dir(), "firmware", "*.bin")),
        key=_firmware_sort_key,
    )
    return files[-1] if files else ""


def app_version():
    """A versao do programa e a do firmware que ele leva (a mesma tag da release): e com ela
    que a atualizacao automatica compara, e assim nao ha um segundo numero para esquecer."""
    match = _FIRMWARE_VERSION_RE.search(os.path.basename(bundled_firmware()))
    return ".".join(match.groups()) if match else "0"


def _parse_version(v):
    """Extrai os numeros de uma string de versao tipo 'v1.0.10' ou '1.0.10'
    para comparar numericamente - uma comparacao de texto colocaria
    "1.0.10" antes de "1.0.9"."""
    numbers = tuple(int(n) for n in re.findall(r"\d+", v or ""))
    return numbers or (0,)


def is_newer_version(remote, local):
    return _parse_version(remote) > _parse_version(local)


def fetch_latest_release_info():
    """Consulta a API do GitHub e retorna (tag, url_do_bin, nome_do_arquivo)
    do release mais recente publicado no repositorio do projeto."""
    url = "https://api.github.com/repos/%s/releases/latest" % GITHUB_REPO
    req = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json", "User-Agent": APP_NAME}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.load(resp)
    except Exception as exc:  # noqa: BLE001
        raise UpdateError(
            t("Não consegui checar atualizações no GitHub (%s).\nConfira sua conexão com a internet.",
              "Could not check for updates on GitHub (%s).\nCheck your internet connection.") % exc
        )
    tag = data.get("tag_name", "")
    asset = next(
        (a for a in data.get("assets", []) if a.get("name", "").lower().endswith(".bin")),
        None,
    )
    if not tag or not asset:
        raise UpdateError(t("O release mais recente no GitHub não tem um arquivo .bin anexado.",
                            "The latest GitHub release has no .bin file attached."))
    return tag, asset["browser_download_url"], asset["name"]


def fetch_device_version(ip):
    """Pergunta pra GBS qual firmware ela esta rodando (endpoint
    /gbs/version). Retorna string vazia se nao responder ou for um
    firmware antigo sem esse endpoint - tratado como "desconhecido" por
    quem chama, nao como erro."""
    try:
        with urllib.request.urlopen("http://%s/gbs/version" % ip, timeout=6) as resp:
            return json.load(resp).get("version", "")
    except Exception:  # noqa: BLE001
        return ""


def fetch_release_by_tag(tag):
    """Como fetch_latest_release_info(), mas pra uma tag especifica (ex.:
    'v1.0.2'). Retorna (url_do_bin, nome_do_arquivo) ou None se essa tag
    nao existir no GitHub ou nao tiver um .bin anexado - usado pra tentar
    guardar o firmware antigo junto do backup, e e opcional: se nao
    achar, o backup dos dados ainda acontece normalmente."""
    url = "https://api.github.com/repos/%s/releases/tags/%s" % (GITHUB_REPO, tag)
    req = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json", "User-Agent": APP_NAME}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.load(resp)
    except Exception:  # noqa: BLE001
        return None
    asset = next(
        (a for a in data.get("assets", []) if a.get("name", "").lower().endswith(".bin")),
        None,
    )
    if not asset:
        return None
    return asset["browser_download_url"], asset["name"]


def _wait_online(ip, log, timeout=60):
    """Espera a GBS voltar a responder por HTTP depois de um reboot (pos
    gravacao). Nao levanta erro se o tempo esgotar - quem chama decide o
    que fazer (normalmente so avisar e seguir, ja que o reboot pode
    demorar mais numa rede lenta)."""
    log(t("Aguardando a GBS voltar (não desligue) ...", "Waiting for the GBS to come back (do not turn it off) ..."))
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen("http://%s/gbs/heap" % ip, timeout=3).read()
            log(t("GBS respondendo de novo.", "The GBS is answering again."))
            return True
        except Exception:  # noqa: BLE001
            time.sleep(2)
    log(t("A GBS ainda não respondeu após %ds - pode estar demorando mais que o normal.",
          "The GBS has not answered after %ds - it may be taking longer than usual.") % timeout)
    return False


def _multipart_upload(ip, filename, data, timeout=15):
    """POST bruto pro /spiffs/upload da GBS (mesmo endpoint que a webui
    usa pra restaurar arquivos), sem depender de nenhuma biblioteca alem
    da padrao do Python."""
    boundary = uuid.uuid4().hex
    body = (
        ('--%s\r\n' % boundary).encode()
        + ('Content-Disposition: form-data; name="file"; filename="%s"\r\n' % filename).encode()
        + b"Content-Type: application/octet-stream\r\n\r\n"
        + data
        + ("\r\n--%s--\r\n" % boundary).encode()
    )
    req = urllib.request.Request(
        "http://%s/spiffs/upload" % ip,
        data=body,
        headers={
            "Content-Type": "multipart/form-data; boundary=%s" % boundary,
            "Content-Length": str(len(body)),
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()


def _download_device_file(ip, path):
    """Baixa um arquivo da GBS. Com pouca memoria livre ela responde
    "false" no lugar do conteudo (com HTTP 200 ate a v1.0.5, 503 depois);
    isso nunca pode ir para o backup, entao espera um pouco e tenta de novo."""
    url = "http://%s/spiffs/download?file=%s" % (ip, urllib.parse.quote(path))
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(url, timeout=15) as resp:
                data = resp.read()
            if data == b"false":
                raise UpdateError(t("a GBS está com pouca memória livre", "the GBS is low on free memory"))
            return data
        except Exception as exc:  # noqa: BLE001
            if attempt == 3:
                raise UpdateError(t("Falha ao baixar '%s' da GBS durante o backup (%s).",
                                    "Could not download '%s' from the GBS during the backup (%s).") % (path, exc))
            time.sleep(1)


def backup_device(ip, dest_path, log, progress, cancel=None):
    """Baixa TODOS os arquivos do LittleFS da GBS e empacota num unico
    arquivo, no MESMO formato que a webui ja usa (Sistema > Copia >
    Baixar) - 4 bytes de tamanho (big-endian) + um JSON {caminho:
    tamanho} + o conteudo bruto de cada arquivo em seguida, na mesma
    ordem. Compativel com a tela de restauracao que ja existe na webui,
    e o formato que restore_device() espera."""
    try:
        with urllib.request.urlopen("http://%s/spiffs/dir" % ip, timeout=10) as resp:
            files = json.load(resp)
        if not isinstance(files, list):
            raise UpdateError(t("a GBS está com pouca memória livre, tente de novo",
                                "the GBS is low on free memory, try again"))
    except Exception as exc:  # noqa: BLE001
        raise UpdateError(t("Não consegui listar os arquivos da GBS para o backup (%s).",
                            "Could not list the GBS files for the backup (%s).") % exc)

    total = len(files) or 1
    contents = []
    for i, path in enumerate(files):
        if cancel and cancel.is_set():
            raise UpdateError(t("Cancelado.", "Cancelled."))
        contents.append(_download_device_file(ip, path))
        progress((i + 1) / float(total))

    header_obj = {path: len(data) for path, data in zip(files, contents)}
    header_json = json.dumps(header_obj).encode("ascii")
    with open(dest_path, "wb") as f:
        f.write(struct.pack(">I", len(header_json)))
        f.write(header_json)
        for data in contents:
            f.write(data)
    log(t("Backup dos dados da GBS salvo (%d arquivos).", "GBS data backup saved (%d files).") % len(files))


def restore_device(ip, backup_path, log, progress, cancel=None):
    """Le um arquivo no formato de backup_device()/da webui e reenvia
    cada arquivo pra GBS via /spiffs/upload."""
    with open(backup_path, "rb") as f:
        raw = f.read()
    if len(raw) < 6 or raw[4:6] != b'{"':
        raise UpdateError(t("Arquivo de backup inválido ou corrompido.", "Invalid or damaged backup file."))
    header_size = struct.unpack(">I", raw[0:4])[0]
    try:
        header_obj = json.loads(raw[4:4 + header_size].decode("ascii"))
    except Exception:  # noqa: BLE001
        raise UpdateError(t("Arquivo de backup inválido ou corrompido.", "Invalid or damaged backup file."))

    offset = 4 + header_size
    total = len(header_obj) or 1
    for i, (path, size) in enumerate(header_obj.items()):
        if cancel and cancel.is_set():
            raise UpdateError(t("Cancelado.", "Cancelled."))
        data = raw[offset:offset + size]
        offset += size
        try:
            _multipart_upload(ip, path.lstrip("/"), data)
        except Exception as exc:  # noqa: BLE001
            raise UpdateError(t("Falha ao restaurar '%s' na GBS (%s).",
                                "Could not restore '%s' to the GBS (%s).") % (path, exc))
        progress((i + 1) / float(total))
    log(t("Dados restaurados na GBS (%d arquivos).", "Data restored to the GBS (%d files).") % len(header_obj))


def save_backup_snapshot(ip, log, progress, cancel=None):
    """Snapshot completo antes de atualizar: dados da GBS + (se achar no
    GitHub) o firmware que ela esta rodando agora, numa pasta com data e
    versao, pronta pra restaurar depois com restore_backup(). Levanta
    UpdateError se o backup dos dados falhar - a atualizacao nao deve
    prosseguir sem isso."""
    version = fetch_device_version(ip)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    folder_name = "%s_v%s" % (stamp, version) if version else stamp
    folder = os.path.join(backups_dir(), folder_name)
    os.makedirs(folder, exist_ok=True)

    def data_progress(v):
        progress(v * 0.7)

    backup_device(ip, os.path.join(folder, BACKUP_DATA_FILE), log, data_progress, cancel)

    has_firmware = False
    if version:
        found = fetch_release_by_tag("v%s" % version)
        if found:
            fw_url, fw_name = found
            log(t("Guardando também o firmware atual (%s) para poder desfazer depois ...",
                  "Also keeping the current firmware (%s) so you can undo later ...") % fw_name)
            try:
                download_github_asset(
                    fw_url, os.path.join(folder, BACKUP_FIRMWARE_FILE), log,
                    lambda v: progress(0.7 + v * 0.3),
                )
                has_firmware = True
            except Exception as exc:  # noqa: BLE001
                log(t("Não consegui baixar o firmware atual do GitHub (%s) - o backup dos dados foi feito "
                      "normalmente, só não vai dar pra reverter o firmware automaticamente depois.",
                      "Could not download the current firmware from GitHub (%s) - the data backup is fine, "
                      "but the firmware cannot be reverted automatically later.") % exc)
    progress(1.0)

    info = {
        "ip": ip,
        "device_version": version,
        "timestamp": stamp,
        "has_firmware": has_firmware,
    }
    with open(os.path.join(folder, BACKUP_INFO_FILE), "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
    log(t("Backup completo em: %s", "Full backup in: %s") % folder)
    return folder


def restore_backup(ip, backup_folder, log, progress, cancel=None):
    """O oposto de save_backup_snapshot(): regrava o firmware que estava
    rodando na epoca do backup (se foi salvo) e depois reenvia os dados -
    nessa ordem, porque regravar o firmware reinicia a GBS e apaga
    qualquer estado em RAM, mas nao mexe no LittleFS."""
    info_path = os.path.join(backup_folder, BACKUP_INFO_FILE)
    if not os.path.isfile(info_path):
        raise UpdateError(t("Pasta de backup inválida (sem %s).", "Invalid backup folder (no %s).") % BACKUP_INFO_FILE)
    with open(info_path, "r", encoding="utf-8") as f:
        info = json.load(f)

    firmware_path = os.path.join(backup_folder, BACKUP_FIRMWARE_FILE)
    if info.get("has_firmware") and os.path.isfile(firmware_path):
        log(t("Regravando o firmware da época do backup (v%s) ...",
              "Writing back the firmware from the time of the backup (v%s) ...") % info.get("device_version", "?"))
        ota_upload(ip, firmware_path, log, lambda v: progress(v * 0.6), cancel)
        _wait_online(ip, log)
    else:
        log(t("Esse backup não tem o firmware salvo - restaurando só os dados, "
              "por cima do firmware que estiver rodando agora na GBS.",
              "This backup has no saved firmware - restoring only the data, "
              "on top of the firmware the GBS is running now."))

    log(t("Restaurando presets e configurações ...", "Restoring presets and settings ..."))
    restore_device(
        ip, os.path.join(backup_folder, BACKUP_DATA_FILE), log,
        lambda v: progress(0.6 + v * 0.4), cancel,
    )
    # A GBS le as configuracoes so ao ligar: sem reiniciar, ela continuaria
    # com as antigas em RAM e as gravaria por cima das restauradas.
    log(t("Reiniciando a GBS para usar os dados restaurados ...", "Restarting the GBS to use the restored data ..."))
    try:
        urllib.request.urlopen("http://%s/uc?a" % ip, timeout=6).read()
        time.sleep(3)  # da tempo de ela cair antes de perguntar se voltou
        _wait_online(ip, log)
    except Exception as exc:  # noqa: BLE001
        raise UpdateError(
            t("Os dados foram restaurados, mas não consegui reiniciar a GBS (%s).\n"
              "Desligue e ligue a GBS antes de mudar qualquer opção.",
              "The data was restored, but the GBS could not be restarted (%s).\n"
              "Turn the GBS off and on before changing any option.") % exc
        )
    progress(1.0)
    log(t("Restauração concluída!", "Restore complete!"))


def download_github_asset(url, dest_path, log, progress):
    req = urllib.request.Request(url, headers={"User-Agent": APP_NAME})
    downloaded = 0
    with urllib.request.urlopen(req, timeout=30) as resp:
        expected = int(resp.headers.get("Content-Length", 0))
        total = expected or MAX_FW
        with open(dest_path, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                progress(min(downloaded / float(total), 1.0))
    if downloaded < MIN_FW or (expected and downloaded != expected):
        raise UpdateError(t("O download do GitHub veio incompleto ou inválido.", "The GitHub download is incomplete or invalid."))
    log(t("Baixado: %s (%d KB)", "Downloaded: %s (%d KB)") % (os.path.basename(dest_path), downloaded // 1024))


def check_firmware_file(path):
    if not path or not os.path.isfile(path):
        raise UpdateError(t("Escolha o arquivo do firmware (.bin).", "Choose the firmware file (.bin)."))
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        magic = f.read(1)
    if magic != b"\xe9" or size < MIN_FW or size > MAX_FW:
        raise UpdateError(
            t("Esse arquivo não parece ser um firmware válido para a GBS.\n"
              "Use o arquivo .bin do GBS-Control PT-BR (cerca de 900 KB).",
              "This file does not look like a valid GBS firmware.\n"
              "Use the GBS-Control PT-BR .bin file (about 900 KB).")
        )
    return size


def enable_ota_http(ip, log):
    """Pede pra GBS ligar o servico de OTA (mesmo que o botao 'Habilitar OTA' da webui)."""
    try:
        urllib.request.urlopen("http://%s/sc?c" % ip, timeout=6).read()
        log(t("Serviço de atualização ligado na GBS.", "Update service turned on in the GBS."))
    except Exception as exc:  # noqa: BLE001
        raise UpdateError(
            t("Não consegui falar com a GBS em %s (%s).\n"
              "Confira o IP, se ela está ligada e na mesma rede Wi-Fi que este computador.",
              "Could not reach the GBS at %s (%s).\n"
              "Check the IP, that it is on and on the same Wi-Fi network as this computer.") % (ip, exc)
        )


def ota_upload(ip, path, log, progress, cancel=None):
    size = check_firmware_file(path)
    with open(path, "rb") as f:
        md5 = hashlib.md5(f.read()).hexdigest()

    log(t("Verificando a GBS em %s ...", "Checking the GBS at %s ...") % ip)
    enable_ota_http(ip, log)

    log(t("ATENÇÃO: se o Windows abrir um aviso do Firewall, clique em 'Permitir acesso'.",
          "NOTE: if Windows shows a Firewall warning, click 'Allow access'."))
    conn = None
    server = None
    try:
        for attempt in range(1, 4):
            if cancel and cancel.is_set():
                raise UpdateError(t("Cancelado.", "Cancelled."))
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.bind(("", 0))
            server.listen(1)
            host_port = server.getsockname()[1]
            invite = ("0 %d %d %s\n" % (host_port, size, md5)).encode()
            log(t("Convidando a GBS para receber o firmware (tentativa %d de 3) ...",
                  "Inviting the GBS to receive the firmware (attempt %d of 3) ...") % attempt)
            accepted = False
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                udp.settimeout(1.5)
                for _ in range(8):
                    if cancel and cancel.is_set():
                        raise UpdateError(t("Cancelado.", "Cancelled."))
                    udp.sendto(invite, (ip, OTA_PORT))
                    try:
                        answer = udp.recv(64).decode(errors="ignore")
                    except socket.timeout:
                        continue
                    if answer.startswith("OK"):
                        accepted = True
                        break
                    if answer.startswith("AUTH"):
                        raise UpdateError(t("Essa GBS pede senha de OTA, o que este programa não suporta.",
                                            "This GBS asks for an OTA password, which this program does not support."))
            if not accepted:
                server.close()
                continue
            server.settimeout(25)
            try:
                conn, _addr = server.accept()
                break
            except socket.timeout:
                log(t("A GBS não conseguiu se conectar de volta (Firewall?). Tentando de novo ...",
                      "The GBS could not connect back (Firewall?). Trying again ..."))
                server.close()
                continue
        if conn is None:
            raise UpdateError(
                t("Não consegui completar a conexão com a GBS.\n"
                  "1) Confira o IP e se a GBS está na mesma rede Wi-Fi.\n"
                  "2) Se o Firewall do Windows perguntou algo, clique em 'Permitir acesso' "
                  "(rede privada) e tente de novo.\n"
                  "3) Se persistir, desligue e ligue a GBS.",
                  "Could not complete the connection with the GBS.\n"
                  "1) Check the IP and that the GBS is on the same Wi-Fi network.\n"
                  "2) If the Windows Firewall asked something, click 'Allow access' "
                  "(private network) and try again.\n"
                  "3) If it keeps failing, turn the GBS off and on.")
            )

        log(t("Enviando o firmware (não desligue a GBS) ...", "Sending the firmware (do not turn the GBS off) ..."))
        sent = 0
        response = ""
        with open(path, "rb") as f:
            while True:
                if cancel and cancel.is_set():
                    raise UpdateError(t("Cancelado. A GBS continua com o firmware anterior.",
                                        "Cancelled. The GBS keeps the previous firmware."))
                chunk = f.read(CHUNK)
                if not chunk:
                    break
                conn.settimeout(15)
                conn.sendall(chunk)
                sent += len(chunk)
                progress(sent / float(size))
                try:
                    response += conn.recv(16).decode(errors="ignore")
                except socket.timeout:
                    raise UpdateError(t("A GBS parou de responder durante o envio.", "The GBS stopped answering during the upload."))

        log(t("Envio concluído. Aguardando a GBS confirmar ...", "Upload finished. Waiting for the GBS to confirm ..."))
        conn.settimeout(15)
        try:
            while "OK" not in response:
                data = conn.recv(32).decode(errors="ignore")
                if not data:
                    break
                response += data
        except socket.timeout:
            pass
        if "OK" not in response:
            raise UpdateError(t("A GBS não confirmou a gravação. Espere ela reiniciar e confira se atualizou.",
                                "The GBS did not confirm the write. Wait for it to restart and check whether it updated."))
        progress(1.0)
        log(t("Pronto! A GBS vai reiniciar sozinha em instantes.", "Done! The GBS will restart by itself in a moment."))
    finally:
        # Garante que os sockets nunca vazem, mesmo se uma excecao nao prevista
        # (OSError, ConnectionResetError, etc.) sair de qualquer ponto acima.
        if conn is not None:
            conn.close()
        if server is not None:
            server.close()


def list_serial_ports():
    try:
        from serial.tools import list_ports

        return [p.device for p in list_ports.comports()]
    except Exception:  # noqa: BLE001
        return []


class _LogWriter:
    def __init__(self, log):
        self.log = log
        self.buf = ""

    def write(self, text):
        self.buf += text.replace("\r", "\n")
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.log(line.rstrip())

    def flush(self):
        pass


def usb_flash(port, path, erase, log):
    check_firmware_file(path)
    if not port:
        raise UpdateError(t("Escolha a porta USB (COM) da GBS.", "Choose the USB (COM) port of the GBS."))
    import esptool

    writer = _LogWriter(log)
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = writer
    try:
        base = ["--chip", "esp8266", "--port", port, "--baud", "460800"]
        if erase:
            log(t("Apagando a memória da GBS (isso apaga presets e Wi-Fi salvos) ...",
                  "Erasing the GBS memory (this deletes saved presets and Wi-Fi) ..."))
            esptool.main(base + ["erase-flash"])
        log(t("Gravando o firmware pelo cabo USB (NÃO desconecte a GBS até terminar) ...",
              "Writing the firmware over USB (do NOT unplug the GBS until it finishes) ..."))
        esptool.main(base + ["write-flash", "0x0", path])
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise UpdateError(
                t("A gravação por USB falhou.\n"
                  "Confira o cabo (precisa ser de dados), o driver CH340 e se nenhum outro "
                  "programa está usando a porta.",
                  "Writing over USB failed.\n"
                  "Check the cable (it must be a data cable), the CH340 driver and that no other "
                  "program is using the port.")
            )
    finally:
        sys.stdout, sys.stderr = old_out, old_err
    log(t("Pronto! Desconecte e reconecte a GBS.", "Done! Unplug the GBS and plug it back in."))


def run_gui():
    import janela  # so aqui: o modo texto roda sem o Pillow

    janela.App().mainloop()


def main():
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--ota", nargs=2, metavar=("IP", "ARQUIVO"), help="modo texto: envia por Wi-Fi")
    parser.add_argument("--usb", nargs=2, metavar=("PORTA", "ARQUIVO"), help="modo texto: grava por USB")
    args = parser.parse_args()
    try:
        if args.ota:
            ota_upload(args.ota[0], args.ota[1], print, lambda v: print("\r%3d%%" % int(v * 100), end=""))
        elif args.usb:
            usb_flash(args.usb[0], args.usb[1], False, print)
        else:
            run_gui()
    except UpdateError as exc:
        print("\nERRO:", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
