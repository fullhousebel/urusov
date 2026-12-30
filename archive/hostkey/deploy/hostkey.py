#!/usr/bin/python3 -I
"""Single-server installer and static demo release manager (Ubuntu 24.04)."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess as sp
import sys
import tempfile
import time

BASE = Path("/srv/urusov")
ROOT = BASE / "site"
CLI = "/usr/local/bin/urusov"
USER = "urusov"
RAW = "https://raw.githubusercontent.com/fullhousebel/urusov"
BRANCH = "refs/heads/deploy/hostkey"
DOMAIN = "ffurusov.ru"
# Caddy 2.6.2 defaults include a retired ZeroSSL registration endpoint.
# Use HTTP-01 for issuance and renewal. Browser traffic still redirects to TLS.
CADDY = """{
	cert_issuer acme https://acme-v02.api.letsencrypt.org/directory {
		disable_tlsalpn_challenge
	}
}

# URUSOV test site
ffurusov.ru {
	root * /srv/urusov/site/current
	encode gzip
	header {
		Cache-Control "no-store"
		X-Content-Type-Options nosniff
		X-Frame-Options DENY
		Referrer-Policy no-referrer
		X-Robots-Tag "noindex, nofollow"
		Content-Security-Policy "default-src 'self'; connect-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'"
	}
	file_server
}

www.ffurusov.ru {
	redir https://ffurusov.ru{uri} permanent
}
"""
OLD_CADDY = CADDY[CADDY.index("# URUSOV test site"):].expandtabs(4)
CONFIG = Path("/etc/caddy/Caddyfile")
LIVE = Path("/etc/letsencrypt/live") / DOMAIN
TLS = CONFIG.parent / "urusov-tls"
# No repository checkout, internal docs, passwords or service worker in the web root.
FILES = """
assets/fonts/GolosText.woff2
maket/base.css maket/palette.css maket/colors/themes.css maket/test/mobile.css
maket/media/LICENSE.txt maket/media/mark.webp maket/media/sklad.webp
maket/photo-review/fbo-delivery.webp maket/photo-review/fbs-m025.webp
maket/photo-review/warehouse.webp
maket/icons.js maket/common.js maket/tour.js maket/landing.js maket/transfers.js
maket/entrance.js maket/profile.js
""".split()
APP = "maket/operations/"
FILES += [APP + name for name in """
index.html media/emblem.png media/header-reference.webp operations.css theme.css ui.js
domain/context.js domain/demo.js domain/intake.js
views/account.js views/chats.js views/dashboard.js views/fbo.js views/fbs.js
views/finance.js views/intake.js views/returns.js views/warehouse.js
""".split()]


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def run(*args, **kwargs):
    sp.run(args, check=True, **kwargs)


def download(ref, name):
    url = f"{RAW}/{ref}/{name}"
    try:
        return sp.check_output(["curl", "-q", "--fail", "--silent", "--show-error",
                                "--proto", "=https", "--connect-timeout", "6",
                                "--max-time", "35", "--retry", "2", "--retry-delay", "1",
                                "--max-filesize", "8388608", url])
    except sp.CalledProcessError:
        raise SystemExit(f"Не удалось скачать {name} из GitHub")


def release(revision):
    if revision is not None:
        require(re.fullmatch("[0-9a-f]{40}", revision), "Нужен полный SHA коммита")
    catalog = json.loads(download(BRANCH, "deploy/releases.json"))
    sha = revision or catalog["current"]
    require(re.fullmatch("[0-9a-f]{40}", sha) and sha in catalog["versions"],
            "Этого выпуска пока нет в списке проверенных версий")
    expected = catalog["versions"][sha]
    releases = ROOT / "releases"
    releases.mkdir(exist_ok=True)
    target = releases / sha
    if not target.exists():
        print(f"GitHub: {sha[:8]} · {len(FILES)} файлов", flush=True)
        with tempfile.TemporaryDirectory(dir=releases) as tmp, ThreadPoolExecutor(4) as pool:
            stage = Path(tmp) / sha
            digest = hashlib.sha256()
            contents = pool.map(lambda name: download(sha, name), FILES)
            for i, (name, data) in enumerate(zip(FILES, contents, strict=True), 1):
                digest.update(hashlib.sha256(data).digest())
                if i % 6 == 0:
                    print(f"{i}/{len(FILES)}", flush=True)
                require(data and not data.startswith(b"version https://git-lfs"), name)
                path = stage / name
                if name == APP + "index.html":
                    path = stage / "index.html"
                    require(b'<head>' in data and b'data-operations' in data, "Не тот макет")
                    data = data.replace(b'<head>', b'<head>\n<base href="/maket/operations/">', 1)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            require(digest.hexdigest() == expected, "Ошибка проверки файлов. Выпуск не активирован.")
            (stage / "version.txt").write_text(sha + "\n")
            stage.rename(target)
    return target


def switch(name, target):
    temp = ROOT / (name + ".next")
    temp.unlink(missing_ok=True)
    temp.symlink_to(target)
    temp.replace(ROOT / name)


def activate(target):
    current = ROOT / "current"
    require((target / "index.html").is_file(), "Нет готовой версии для переключения")
    if target != current.resolve():
        if current.is_dir():
            switch("previous", current.resolve())
        switch("current", target)


def status():
    for name in ("current", "previous"):
        path = ROOT / name
        print(name, path.resolve().name if path.is_dir() else "—")


def deploy(args):
    with (ROOT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args == ["rollback"]:
            activate((ROOT / "previous").resolve())
        elif args[:1] == ["update"] and len(args) in (1, 2):
            activate(release(args[1] if len(args) == 2 else None))
        else:
            require(args == ["status"], "Команды: status | update [SHA] | rollback")
        status()


def add_key():
    key = input("Вставь открытый ключ ssh-ed25519 … и нажми Enter: ").strip()
    require(re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/=]+( .*)?", key), "Нужен открытый ключ Ed25519")
    key = " ".join(key.split()[:2])
    run("ssh-keygen", "-lf", "-", input=(key + "\n").encode())
    folder = BASE / ".ssh"
    folder.mkdir(mode=0o755, exist_ok=True)
    path = folder / "authorized_keys"
    line = f'restrict,command="{CLI} ssh" {key}\n'
    if not path.exists() or line not in path.read_text().splitlines(True):
        with path.open("a") as out:
            out.write(line)
    path.chmod(0o644)
    run("ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub")
    print("Сверь отпечаток сервера выше при первом подключении по SSH.")


def certificate_errors():
    logs = sp.run(["journalctl", "-u", "caddy", "--since=-3min", "-n", "150",
                   "--no-pager", "-o", "cat"], capture_output=True, text=True)
    messages = []
    for line in logs.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("level") != "error":
            continue
        detail = event.get("error") or event.get("msg")
        if detail:
            messages.append(f'{event.get("identifier", "")} {event.get("challenge_type", "")} {detail}')
    for message in messages[-4:]:
        print(message[:400])


def verify():
    sha = (ROOT / "current").resolve().name
    url = "https://" + DOMAIN
    curl = ["curl", "-fsS", "--connect-timeout", "5", "--max-time", "10",
            "--proto", "=https", "-A", "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile"]
    print("Проверяю HTTPS для основного адреса и www (до двух минут)…", flush=True)
    deadline = time.monotonic() + 120
    while True:
        try:
            version = sp.check_output(curl + [url + "/version.txt"], stderr=sp.PIPE)
            require(version.decode().strip() == sha, "Домен отдаёт другую версию. Проверь DNS.")
            redirect = sp.check_output(curl + ["-o", "/dev/null", "-w", "%{redirect_url}",
                                              "https://www." + DOMAIN + "/"], stderr=sp.PIPE)
            require(redirect.decode() == url + "/", "Проверь перенаправление www")
            break
        except sp.CalledProcessError as error:
            if time.monotonic() >= deadline:
                certificate_errors()
                raise SystemExit(f"{error.cmd[-1]}: {error.stderr.decode().strip()} — проверь DNS, порты 80/443 и журнал Caddy.")
            time.sleep(4)
    require(b"data-operations" in sp.check_output(curl + [url + "/"]), "Проверь главную")
    for item in ["ui.js", "media/emblem.png", "operations.css"]:
        run(*curl, "-o", "/dev/null", url + "/" + APP + item)
    run("systemctl", "is-enabled", "caddy")
    run("systemctl", "is-active", "caddy")
    print("HTTPS OK", url, sha)


def certbot_config(version):
    folder = TLS / version
    directive = f"\ttls {folder}/fullchain.pem {folder}/privkey.pem\n"
    sites = CADDY[CADDY.index("# URUSOV test site"):]
    return f"# Certbot {version}\n" + sites.replace(DOMAIN + " {\n", DOMAIN + " {\n" + directive)


def import_certificate():
    require(all((LIVE / name).is_file() for name in ("fullchain.pem", "privkey.pem")),
            f"Нет сертификата или ключа в {LIVE}")
    TLS.mkdir(mode=0o750, exist_ok=True)
    shutil.chown(TLS, user="root", group="caddy")
    TLS.chmod(0o750)
    # Snapshot Certbot's symlinks together. Never change permissions in /etc/letsencrypt.
    with tempfile.TemporaryDirectory(dir=TLS) as tmp:
        stage = Path(tmp)
        chain = stage / "fullchain.pem"
        key = stage / "privkey.pem"
        for path in (chain, key):
            run("install", "-g", "caddy", "-m", "0640", LIVE / path.name, path)
        for host in (DOMAIN, "www." + DOMAIN):
            run("openssl", "verify", "-purpose", "sslserver", "-verify_hostname", host,
                "-untrusted", chain, chain)
        try:
            ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(chain, key, password=b"")
        except ssl.SSLError:
            raise SystemExit("Проверь соответствие сертификата и закрытого ключа")
        version = hashlib.sha256(chain.read_bytes()).hexdigest()
        target = TLS / version
        if not target.exists():
            shutil.chown(stage, user="root", group="caddy")
            stage.chmod(0o750)
            stage.rename(target)
        run("openssl", "x509", "-in", target / chain.name, "-noout", "-enddate")
    print("Сертификат Certbot. При ручной проверке DNS продли его до указанной даты.", flush=True)
    return certbot_config(version)


def configure_https(config, *, existing=False, certbot=False):
    original = config.read_text()
    backup = BASE / "Caddyfile.original"
    if existing:
        require((BASE / ".hostkey-install").exists() and (ROOT / "current/index.html").is_file(),
                "Не найдена установка УРУСОВ")
    marker = re.match(r"# Certbot ([a-f0-9]{64})\n", original)
    manual = marker and original == certbot_config(marker[1])
    if existing or backup.exists():
        require(manual or original in (CADDY, OLD_CADDY) or (not existing and original == backup.read_text()),
                "Caddyfile изменён вручную. Проверь перед заменой.")
    desired = import_certificate() if certbot else (original if manual else CADDY)
    proposed = config.with_name("Caddyfile.urusov")
    proposed.write_text(desired)
    run("runuser", "-u", "caddy", "--", "caddy", "validate", "--config", proposed,
        "--adapter", "caddyfile", cwd="/")
    if not backup.exists():
        shutil.copy2(config, backup)
    if original != desired:
        shutil.copy2(config, BASE / "Caddyfile.previous")
        proposed.replace(config)
    else:
        proposed.unlink()
    try:
        run("systemctl", "enable", "--now", "caddy")
        if original != desired:
            run("systemctl", "reload", "caddy")
    except sp.CalledProcessError:
        if original != desired:
            proposed.write_text(original)
            proposed.replace(config)
            run("systemctl", "reload", "caddy")
        raise


def install():
    require('VERSION_ID="24.04"' in Path("/etc/os-release").read_text(), "Ожидается Ubuntu 24.04")
    config = CONFIG
    marker = BASE / ".hostkey-install"
    if not marker.exists():
        require(not BASE.exists() and not Path(CLI).exists() and not config.exists(),
                "Найдена другая установка. Оставлена без изменений.")
        require(sp.run(["id", USER], capture_output=True).returncode != 0, "Пользователь уже существует")
        listeners = sp.check_output(["ss", "-H", "-ltn", "( sport = :80 or sport = :443 )"])
        require(not listeners, "Порты 80 или 443 заняты. Существующий сайт не изменён.")
        BASE.mkdir(mode=0o755)
        marker.touch()
    if sp.run(["id", USER], capture_output=True).returncode:
        run("useradd", "--system", "--home-dir", BASE, "--no-create-home", "--shell", "/bin/sh", USER)
    ROOT.mkdir(exist_ok=True)
    shutil.chown(ROOT, user=USER)
    if not (config.exists() and all(shutil.which(x) for x in ("caddy", "curl", "sshd", "ssh-keygen"))):
        run("apt-get", "update")
        run("apt-get", "install", "-y", "--no-remove", "caddy", "ca-certificates", "curl", "openssh-server",
            env=dict(os.environ, DEBIAN_FRONTEND="noninteractive"))
    run("install", "-m", "0755", Path(__file__).resolve(), CLI)
    run(CLI, "update", *sys.argv[2:])
    if shutil.which("ufw") and b"Status: active" in sp.check_output(["ufw", "status"], env=dict(os.environ, LC_ALL="C")):
        for port in ("80/tcp", "443/tcp"):
            run("ufw", "allow", port)
    configure_https(config)
    verify()


def main(args):
    os.umask(0o022)
    if os.getuid() == 0:
        if args[:1] == ["install"]:
            return install()
        if args in (["https"], ["certbot"]):
            configure_https(CONFIG, existing=True, certbot=args == ["certbot"])
            if Path(__file__).resolve() != Path(CLI):
                run("install", "-m", "0755", Path(__file__).resolve(), CLI)
            return verify()
        if args == ["key"]:
            return add_key()
        if args == ["verify"]:
            return verify()
        os.chdir(BASE)
        os.execvp("runuser", ["runuser", "-u", USER, "--", CLI, *args])
    if args == ["ssh"]:
        args = os.environ.get("SSH_ORIGINAL_COMMAND", "").split()
    deploy(args or ["status"])


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except sp.CalledProcessError as error:
        raise SystemExit(f"Команда {error.cmd[0]} завершилась с ошибкой {error.returncode}")
