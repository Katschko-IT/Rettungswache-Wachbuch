"""TLS bis zur Wache: Vorlagen, Override und Anleitung (docs/TLS-BIS-ZUR-WACHE.md)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[1]
TAILSCALE = ROOT / "deploy" / "tailscale"
HAPROXY = TAILSCALE / "haproxy.cfg"
CADDY_WACHE = TAILSCALE / "Caddyfile.wache"
CADDY_OEFFENTLICH = TAILSCALE / "Caddyfile.oeffentlich"
OVERRIDE = TAILSCALE / "compose.override.yml"
DOC = ROOT / "docs" / "TLS-BIS-ZUR-WACHE.md"


def code_lines(text: str) -> list[str]:
    """Aktive Zeilen ohne Kommentare, getrimmt."""
    lines = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            lines.append(line)
    return lines


def top_block(text: str, opener: str) -> str:
    """Block von einer Zeile `opener` (Spalte 0) bis zur nächsten `}` in Spalte 0."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.rstrip() == opener)
    end = next(i for i in range(start + 1, len(lines)) if lines[i].rstrip() == "}")
    return "\n".join(lines[start : end + 1])


def find_line(lines: list[str], stripped: str) -> int:
    return next(i for i, line in enumerate(lines) if line.strip() == stripped)


def section(text: str, opener: str) -> str:
    """HAProxy-Abschnitt ab `opener` bis zur nächsten Kopfzeile ohne Einrückung."""
    lines = text.splitlines()
    start = find_line(lines, opener)
    end = len(lines)
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if line and not line[0].isspace() and not line.startswith("#"):
            end = i
            break
    return "\n".join(lines[start:end])


def balanced(lines: list[str], start: int) -> list[str]:
    """Zeilen ab `start` bis die Klammerbilanz 0 ist (einfache Blöcke)."""
    depth = 0
    result = []
    for line in lines[start:]:
        result.append(line)
        code = line.split("#", 1)[0]
        depth += code.count("{") - code.count("}")
        if depth <= 0:
            break
    return result


def compose_command():
    docker = shutil.which("docker")
    if docker and subprocess.run([docker, "compose", "version"], capture_output=True, timeout=15).returncode == 0:
        return [docker, "compose"]
    standalone = shutil.which("docker-compose")
    return [standalone] if standalone else None


class HaproxyConfigTests(SimpleTestCase):
    def setUp(self):
        self.raw = HAPROXY.read_text(encoding="utf-8")
        self.lines = code_lines(self.raw)
        self.text = "\n".join(self.lines)

    def test_waehlt_nach_sni_im_tcp_modus(self):
        frontend = "\n".join(code_lines(section(self.raw, "frontend tls_in")))
        self.assertIn("bind :::443 v4v6", frontend)
        self.assertIn("mode tcp", frontend)
        self.assertIn("tcp-request inspect-delay 5s", frontend)
        self.assertIn("tcp-request content accept if { req.ssl_hello_type 1 }", frontend)
        self.assertIn("use_backend wache if { req.ssl_sni -i cloud.staffeta.de }", frontend)
        self.assertIn("default_backend oeffentlich", frontend)
        self.assertNotIn("mode http", self.text)
        self.assertLess(frontend.index("inspect-delay"), frontend.index("req.ssl_sni"))

    def test_global_nutzt_paketbenutzer_und_chroot(self):
        global_block = "\n".join(code_lines(section(self.raw, "global")))
        self.assertIn("user haproxy", global_block)
        self.assertIn("group haproxy", global_block)
        self.assertIn("chroot /var/lib/haproxy", global_block)

    def test_keine_tls_entschluesselung(self):
        for line in self.lines:
            if line.startswith("bind "):
                self.assertNotIn("ssl", line.lower())
        self.assertNotRegex(self.text, r"\bssl\s+crt\b")
        self.assertNotRegex(self.text, r"\bssl-default")
        self.assertNotIn("reverse_proxy", self.text)

    def test_proxy_protokoll_v2_fuer_beide_ziele(self):
        wache = "\n".join(code_lines(section(self.raw, "backend wache")))
        oeffentlich = "\n".join(code_lines(section(self.raw, "backend oeffentlich")))
        self.assertRegex(wache, r"(?m)^server \S+ 100\.64\.0\.10:8443 send-proxy-v2$")
        self.assertRegex(oeffentlich, r"(?m)^server \S+ 127\.0\.0\.1:8443 send-proxy-v2$")
        self.assertNotRegex(wache, r"send-proxy-v2-ssl")
        self.assertNotRegex(oeffentlich, r"send-proxy-v2-ssl")
        self.assertEqual(self.text.count("send-proxy-v2"), 2)

    def test_timeouts_und_kein_zugriffsprotokoll(self):
        for timeout in ("timeout connect 5s", "timeout client 3m", "timeout server 3m", "timeout tunnel 1h"):
            self.assertIn(timeout, self.text)
        self.assertNotIn("timeout client 50s", self.text)
        for line in self.lines:
            self.assertFalse(line.startswith("log "), line)
            self.assertNotIn("option httplog", line)
            self.assertNotIn("option tcplog", line)
            self.assertNotIn("capture", line)


class OeffentlicherCaddyTests(SimpleTestCase):
    def setUp(self):
        self.raw = CADDY_OEFFENTLICH.read_text(encoding="utf-8")
        self.lines = code_lines(self.raw)
        self.text = "\n".join(self.lines)
        self.global_block = top_block(self.raw, "{")
        self.http_block = top_block(self.raw, "http:// {")

    def test_caddy_zieht_auf_loopback_8443_um(self):
        self.assertIn("default_bind 127.0.0.1", self.global_block)
        self.assertIn("https_port 8443", self.global_block)
        self.assertIn("http_port 80", self.global_block)
        self.assertIn("servers 127.0.0.1:8443 {", self.global_block)
        self.assertIn("auto_https disable_redirects", self.global_block)

    def test_proxy_protocol_nur_vor_tls_auf_127_0_0_1_8443(self):
        self.assertEqual(self.global_block.count("listener_wrappers"), 1)
        self.assertEqual(self.global_block.count("proxy_protocol"), 1)
        self.assertEqual(self.text.count("listener_wrappers"), 1)
        self.assertEqual(self.text.count("proxy_protocol"), 1)
        global_lines = self.global_block.splitlines()
        servers = balanced(global_lines, find_line(global_lines, "servers 127.0.0.1:8443 {"))
        servers_text = "\n".join(code_lines("\n".join(servers)))
        self.assertIn("listener_wrappers {", servers_text)
        self.assertLess(servers_text.index("proxy_protocol {"), servers_text.index("tls"))
        self.assertIn("allow 127.0.0.1/32", servers_text)
        self.assertIn("fallback_policy reject", servers_text)
        # Port 80 hat keinen Wrapper und erwartet kein PROXY-Protokoll.
        self.assertNotIn("listener_wrappers", self.http_block)
        self.assertNotIn("proxy_protocol", self.http_block)

    def test_auffangblock_leitet_alle_namen_auf_https_ohne_port(self):
        self.assertIn("bind 0.0.0.0 [::]", self.http_block)
        self.assertIn("redir https://{host}{uri} permanent", self.http_block)
        self.assertNotIn(":8443", self.http_block)
        self.assertNotIn("reverse_proxy", self.http_block)
        self.assertNotIn("tls", self.http_block.lower())
        # Kein eigener HTTPS-Block und keine Entschlüsselung für cloud mehr.
        self.assertNotIn("\ncloud.staffeta.de {", "\n" + self.text)
        self.assertNotIn("reverse_proxy", self.text)
        # Caddy beantwortet HTTP-01 vor den Routen; als Hinweis dokumentiert.
        self.assertIn("HandleHTTPChallenge", self.raw)

    def test_andere_seiten_nutzen_default_bind_nur_fuer_https(self):
        # default_bind verschiebt alle HTTPS-Sites auf 127.0.0.1:8443; der
        # ausdrückliche HTTP-Auffangblock bindet dagegen öffentlich IPv4+IPv6.
        self.assertNotIn("bind 127.0.0.1", self.lines)
        self.assertIn("default_bind 127.0.0.1", self.global_block)
        self.assertIn("servers {", self.global_block)
        # Weitere HTTPS-Blöcke brauchen kein eigenes bind.
        website = (ROOT / "deploy" / "website" / "Caddyfile").read_text(encoding="utf-8")
        demo = (ROOT / "deploy" / "demo" / "Caddyfile").read_text(encoding="utf-8")
        self.assertNotIn("bind ", website)
        self.assertNotIn("bind ", demo)


class WachenCaddyTests(SimpleTestCase):
    def setUp(self):
        self.raw = CADDY_WACHE.read_text(encoding="utf-8")
        self.lines = code_lines(self.raw)
        self.text = "\n".join(self.lines)
        self.global_block = top_block(self.raw, "{")
        self.site = top_block(self.raw, "cloud.staffeta.de {")

    def test_ports_im_container(self):
        self.assertIn("https_port 443", self.global_block)
        self.assertIn("http_port 80", self.global_block)
        self.assertIn("servers :443 {", self.global_block)
        self.assertNotIn("servers :80", self.global_block)

    def test_proxy_protocol_vor_tls_und_nur_private_quellen(self):
        self.assertEqual(self.global_block.count("listener_wrappers"), 1)
        self.assertEqual(self.global_block.count("proxy_protocol"), 1)
        lines = self.global_block.splitlines()
        servers = balanced(lines, find_line(lines, "servers :443 {"))
        servers_text = "\n".join(code_lines("\n".join(servers)))
        self.assertLess(servers_text.index("proxy_protocol {"), servers_text.index("tls"))
        self.assertIn("fallback_policy reject", servers_text)
        for cidr in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"):
            self.assertIn(cidr, servers_text)
        # Kein Wrapper für den automatischen HTTP-Umleitungsserver auf Port 80.
        self.assertNotIn("servers :80", self.global_block)
        self.assertNotIn("listener_wrappers", self.site)

    def test_tls_entspricht_den_anderen_vorlagen(self):
        vorlage = (ROOT / "deploy" / "caddy" / "Caddyfile").read_text(encoding="utf-8")
        for line in (
            "protocols tls1.2 tls1.3",
            "ciphers TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384 TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384 "
            "TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256 TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256",
            "curves x25519mlkem768 secp256r1 secp384r1",
        ):
            self.assertIn(line, vorlage)
            self.assertIn(line, self.site)

    def test_nur_lets_encrypt_acme_ohne_http_01(self):
        issuer = [line for line in self.lines if line.startswith("issuer ")]
        self.assertEqual(issuer, ["issuer acme https://acme-v02.api.letsencrypt.org/directory {"])
        self.assertIn("disable_http_challenge", self.site)
        self.assertNotIn("disable_tlsalpn_challenge", self.text)
        for forbidden in ("issuer internal", "tls internal", "zerossl", "acme-staging", "issuer acme"):
            if forbidden == "issuer acme":
                continue
            self.assertNotIn(forbidden, self.text.lower())
        self.assertNotIn("issuer acme {", self.text)

    def test_reverse_proxy_und_fehlerseite(self):
        self.assertIn("reverse_proxy web:8000", self.site)
        self.assertIn("max_size 20MB", self.site)
        self.assertIn("header -Server", self.site)
        self.assertIn("handle_errors 502 503 504 {", self.site)
        self.assertIn("Papier-Formulare", self.site)


class ComposeOverrideTests(SimpleTestCase):
    def test_override_setzt_profil_zurueck_und_ersetzt_caddyfile(self):
        text = OVERRIDE.read_text(encoding="utf-8")
        lines = code_lines(text)
        self.assertIn("profiles: !reset []", lines)
        self.assertIn("- ./deploy/tailscale/Caddyfile.wache:/etc/caddy/Caddyfile:ro", lines)
        self.assertNotIn("0.0.0.0", "\n".join(lines))
        self.assertNotIn("ports:", lines)
        self.assertIn("HTTPS_BIND_ADDRESS=127.0.0.1", text)
        self.assertIn("HTTPS_PORT=8443", text)
        self.assertIn("HTTP_REDIRECT_PORT=8080", text)

    def test_compose_merge_ergibt_loopback_und_nur_wachen_caddyfile(self):
        command = compose_command()
        if command is None:
            raise __import__("unittest").SkipTest("Compose CLI nicht verfügbar")
        with tempfile.TemporaryDirectory(prefix="wachbuch-tls-compose-") as tmp:
            env = {
                "PATH": os.environ.get("PATH", os.defpath),
                "HOME": tmp,
                "DOCKER_CONFIG": os.environ.get("DOCKER_CONFIG") or os.path.expanduser("~/.docker"),
                "COMPOSE_PROFILES": "",
                "HTTPS_BIND_ADDRESS": "127.0.0.1",
                "HTTPS_PORT": "8443",
                "HTTP_REDIRECT_PORT": "8080",
            }
            result = subprocess.run(
                command
                + [
                    "--env-file",
                    os.devnull,
                    "-f",
                    str(ROOT / "docker-compose.yml"),
                    "-f",
                    str(OVERRIDE),
                    "config",
                    "--format",
                    "json",
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=45,
            )
        self.assertEqual(result.returncode, 0, result.stderr[-500:])
        caddy = json.loads(result.stdout)["services"]["caddy"]
        self.assertFalse(caddy.get("profiles"))
        ports = {(p["target"], p.get("published"), p.get("host_ip")) for p in caddy["ports"]}
        self.assertEqual(ports, {(443, "8443", "127.0.0.1"), (80, "8080", "127.0.0.1")})
        caddyfiles = [v for v in caddy["volumes"] if v["target"] == "/etc/caddy/Caddyfile"]
        self.assertEqual(len(caddyfiles), 1)
        self.assertTrue(caddyfiles[0]["source"].endswith("/deploy/tailscale/Caddyfile.wache"))


class InstallProxyUpdateTests(SimpleTestCase):
    """install.sh setzt in proxy HTTPS abgeleitete Werte; Compose hält caddy per Override."""

    FAKE_DOCKER = """#!/bin/sh
case "$*" in
    *Architecture*) echo x86_64 ;;
    *MemTotal*) echo 4294967296 ;;
    "compose version --short") echo 2.29.0 ;;
    *Server.Version*) echo 27.0.0 ;;
esac
exit 0
"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wachbuch-tls-install-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        docker = self.bin / "docker"
        docker.write_text(self.FAKE_DOCKER, encoding="utf-8")
        docker.chmod(0o755)
        self.dir = self.tmp / "wachwerk"

    def install(self, *args):
        environment = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
            "HOME": str(self.tmp),
        }
        return subprocess.run(
            [
                "sh",
                str(ROOT / "install.sh"),
                "--yes",
                "--no-start",
                "--source",
                str(ROOT),
                "--dir",
                str(self.dir),
                "--name",
                "Testwache",
                "--auto-update",
                "aus",
                *args,
            ],
            capture_output=True,
            text=True,
            env=environment,
            timeout=60,
            check=False,
        )

    def env(self):
        values = {}
        for line in (self.dir / ".env").read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                values[key] = value
        return values

    def test_proxy_werte_bleiben_aber_profil_wird_zurueckgesetzt(self):
        first = self.install("--mode", "proxy", "--domain", "cloud.example.org")
        self.assertEqual(first.returncode, 0, first.stderr + first.stdout)
        env_file = self.dir / ".env"
        text = env_file.read_text(encoding="utf-8")
        text = re.sub(r"(?m)^HTTPS_PORT=.*$", "HTTPS_PORT=8443", text)
        text = re.sub(r"(?m)^HTTP_REDIRECT_PORT=.*$", "HTTP_REDIRECT_PORT=8080", text)
        text += "HTTPS_BIND_ADDRESS=127.0.0.1\nCOMPOSE_PROFILES=https\n"
        env_file.write_text(text, encoding="utf-8")
        env_file.chmod(0o600)
        # Geänderte Adresse löst REWRITE=1 aus: abgeleitete Netzwerte werden neu gesetzt.
        second = self.install("--mode", "proxy", "--domain", "neu.example.org")
        self.assertEqual(second.returncode, 0, second.stderr + second.stdout)
        env = self.env()
        self.assertEqual(env["WACHBUCH_MODE"], "proxy")
        self.assertEqual(env["HTTPS_BIND_ADDRESS"], "127.0.0.1")
        self.assertEqual(env["HTTPS_PORT"], "8443")
        self.assertEqual(env["HTTP_REDIRECT_PORT"], "8080")
        # put/env_default in install.sh entfernt https in proxy; deshalb setzt die
        # Override-Datei profiles per !reset zurück.
        self.assertEqual(env["COMPOSE_PROFILES"], "")


class DokumentationTests(SimpleTestCase):
    def test_anleitung_deckt_umstellung_und_grenzen_ab(self):
        doc = DOC.read_text(encoding="utf-8")
        lower = doc.lower()
        for heading in (
            "# TLS bis zur Wache",
            "## Was der öffentliche Server danach noch sieht",
            "## Voraussetzungen",
            "## Umstellung in Schritten",
            "## Abnahme",
            "## Nachteile und Grenzen",
            "## Was das bedeutet und was nicht",
        ):
            self.assertIn(heading, doc)
        for needle in (
            "openssl s_client",
            "accounturi=",
            "validationmethods=tls-alpn-01",
            'issuewild ";"',
            "DNSSEC",
            "certificate-transparency",
            "R-015",
            "Datenschutz-Freigabe",
            "Go-live-Checkliste",
            "Festplattenverschlüsselung",
            "Papier",
            "caddy-data",
            "tailscale serve --bg --tcp=8443 tcp://localhost:8443",
            "tcp:8443",
            "tcp:8090",
            "PROXY-Protokoll",
            "Rückweg",
            "nicht vom öffentlichen Server aus änderbar",
            "default_bind 127.0.0.1",
            "http:// { bind 0.0.0.0 [::]",
            "handlehttpchallenge",
            "5 fehlgeschlagenen autorisierungen",
            "compose.override.yml.alt",
            "compose_file",
            "[::]",
            "ipv6",
            "caddy validate",
            "haproxy -c",
        ):
            self.assertIn(needle.lower(), lower, needle)
        self.assertNotIn("http://cloud.staffeta.de {", doc)
        self.assertIn("anderen rechner", lower)

    def test_beide_dokumente_verweisen_auf_die_anleitung(self):
        self.assertIn("TLS-BIS-ZUR-WACHE.md", (ROOT / "docs" / "TESTBETRIEB-TAILSCALE.md").read_text(encoding="utf-8"))
        self.assertIn("TLS-BIS-ZUR-WACHE.md", (ROOT / "docs" / "CRYPTO-BSI.md").read_text(encoding="utf-8"))
        # Der bisherige Weg bleibt als Rückweg dokumentiert.
        old = (ROOT / "deploy" / "tailscale" / "Caddyfile").read_text(encoding="utf-8")
        self.assertIn("reverse_proxy 100.64.0.10:8090", old)
