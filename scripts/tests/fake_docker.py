#!/usr/bin/env python3
"""Attrappe für `docker` in den CLI-Tests (core/test_docker_install.py).

Zustand liegt in $FAKE_DOCKER_STATE (JSON):
  images          {Image-Name: Image-ID}  aktueller lokaler Stand
  remote          {Image-Name: Image-ID}  Stand in der Registry (pull holt ihn)
  local_ids       [Image-ID, …]           lokale Builds ohne RepoDigest
  inspect_fails   bool                    RepoDigests nicht lesbar
  fail_up_ids     [Image-ID, …]           `compose up` scheitert, solange eine
                                           dieser IDs in Benutzung ist
  running         {Image-Name: Image-ID}  womit die Container gerade laufen
                                           (Standard: wie images; `up` setzt es)
  migrations      Zahl                    Zeilen in django_migrations
  up_migrations   {Image-ID: Zahl}        `compose up` mit diesem App-Image
                                           migriert vorher auf diese Zahl
  reset_fails     bool                    Zurücksetzen aus dem Dump scheitert
  volume          {Name: {migrations, age_days}}  Dumps im Backup-Volume; ein
                                           Backup legt rwsth-test.dump, dann
                                           rwsth-test-2.dump … an und dünnt wie
                                           backup-loop.sh nach Alter aus
                                           (-e BACKUP_RETENTION_DAYS=0: nie)
  cp_fails        bool                    `compose cp` aus dem Volume scheitert
  build_fails     bool                    `compose build` scheitert
  caddy_config    Text                    Caddyfile, das der laufende Caddy
                                           sieht (Standard: die Datei im Ordner)
  setup_completed bool                    Ersteinrichtung abgeschlossen
  pg_major        {Image-ID: "18"}        PostgreSQL-Hauptversion eines db- oder
                                           Backup-Images (Standard "17")
  active_major    Text                    Hauptversion der laufenden Datenbank
  stores          {"17": Zahl}            Migrationen in den Datenvolumes der
                                           anderen Hauptversionen (jede hat ihr
                                           eigenes Volume)
  migration_flags [Text, …]               WACHBUCH_DB_MIGRATION je `compose up`
  containers      [{id, name, project, service}, …]  weitere Container; `ps -a`
                                           filtert nach Projekt und Dienst,
                                           `up --remove-orphans` entfernt den
                                           Dienst signal des eigenen Projekts
  reset_loses     Zahl                    Zurücksetzen meldet Erfolg, es fehlen
                                           aber so viele Migrationen
Ein Dump enthält "PGDMP migrations=<Zahl>"; das Zurücksetzen übernimmt die
Zahl aus genau der eingespielten Datei (stdin oder /backups/NAME) und
scheitert an allem anderen. Das zuletzt eingespielte steht unter "restored".
Jeder Aufruf wird als JSON-Zeile in $FAKE_DOCKER_STATE.calls protokolliert.
"""

import hashlib
import json
import os
import re
import sys

STATE = os.environ["FAKE_DOCKER_STATE"]
CADDYFILE = os.path.join("deploy", "caddy", "Caddyfile")


def load():
    with open(STATE, encoding="utf-8") as handle:
        return json.load(handle)


def save(state):
    with open(STATE, "w", encoding="utf-8") as handle:
        json.dump(state, handle)


def compose_images(version):
    """Image-Namen wie in compose.yml (vereinfacht auf die drei eigenen)."""
    registry = os.environ.get("WACHBUCH_REGISTRY") or env_value("WACHBUCH_REGISTRY") or "ghcr.io/katschko-it"
    return [f"{registry}/rettungswache-wachbuch{suffix}:{version}" for suffix in ("", "-backup", "-db")]


def env_value(key):
    """Letzter Wert von KEY aus ./.env (wie env_get in der CLI)."""
    value = ""
    try:
        with open(".env", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith(key + "="):
                    value = line.split("=", 1)[1].strip()
    except OSError:
        pass
    return value


def host_caddyfile():
    try:
        with open(CADDYFILE, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def dump_content(entry):
    return f"PGDMP migrations={entry['migrations']}\n"


def create_dump(state, args):
    """Wie `rwsth-backup-loop once`: Dump anlegen, dann alte Dumps löschen."""
    volume = state.setdefault("volume", {})
    count = state.get("backups", 0) + 1
    state["backups"] = count
    name = "rwsth-test.dump" if count == 1 else f"rwsth-test-{count}.dump"
    volume[name] = {"migrations": state.get("migrations", 0), "age_days": 0}
    retention = env_value("BACKUP_RETENTION_DAYS") or "7"
    for index, arg in enumerate(args[:-1]):
        if arg == "-e" and args[index + 1].startswith("BACKUP_RETENTION_DAYS="):
            retention = args[index + 1].split("=", 1)[1]
    if int(retention) > 0:
        for old in [n for n, entry in volume.items() if entry.get("age_days", 0) > int(retention)]:
            del volume[old]
    save(state)
    print("Dump erstellt")
    print(f"BACKUP_FILE=/backups/{name}")
    return 0


def reset(state, args):
    """RESET_DB_SH: Dump aus dem Volume (/backups/NAME) oder von stdin."""
    source = args[-1]
    if source.startswith("/backups/"):
        entry = state.get("volume", {}).get(source.rsplit("/", 1)[1])
        content = dump_content(entry) if entry else None
    else:
        content = sys.stdin.read()
    match = re.match(r"PGDMP migrations=(\d+)\n", content or "")
    if state.get("reset_fails") or not match:
        print(f"pg_restore: error: could not read input file {source}", file=sys.stderr)
        return 1
    state["migrations"] = int(match.group(1)) - state.get("reset_loses", 0)
    state["restored"] = content
    state["resets"] = state.get("resets", 0) + 1
    save(state)
    return 0


def major_of(state, image_id):
    return state.get("pg_major", {}).get(image_id, "17")


def switch_database(state, db_image_id):
    """Jede PostgreSQL-Hauptversion hat ihr eigenes Datenvolume.

    Wie scripts/db-entrypoint.sh: Ein leeres neues Volume neben vorhandenen
    Daten startet nur mit WACHBUCH_DB_MIGRATION=1. Rückgabe False = kein Start.
    """
    flag = os.environ.get("WACHBUCH_DB_MIGRATION", "")
    state.setdefault("migration_flags", []).append(flag)
    active = state.get("active_major", "17")
    wanted = major_of(state, db_image_id)
    if wanted == active:
        return True
    stores = state.setdefault("stores", {})
    if wanted not in stores and flag != "1":
        print("db: alte Datenbank gefunden, neue ist leer", file=sys.stderr)
        return False
    stores[active] = state.get("migrations", 0)
    state["migrations"] = stores.pop(wanted, 0)
    state["active_major"] = wanted
    return True


def own_project():
    return os.environ.get("COMPOSE_PROJECT_NAME") or env_value("COMPOSE_PROJECT_NAME") or "rettungswache-wachbuch"


def containers(state, argv):
    """`docker ps -a --filter label=…`, `docker stop ID` und `docker rm ID`."""
    known = state.get("containers", [])
    if argv[0] == "ps":
        for arg in argv:
            if arg.startswith("label=com.docker.compose."):
                key, value = arg.removeprefix("label=com.docker.compose.").split("=", 1)
                known = [c for c in known if c[key] == value]
        for container in known:
            print(container["id"], container["name"])
        return 0
    if argv[1] not in [c["id"] for c in known]:
        return 1
    if argv[0] == "rm":
        state["containers"] = [c for c in known if c["id"] != argv[1]]
        save(state)
    return 0


def main(argv):
    with open(STATE + ".calls", "a", encoding="utf-8") as log:
        log.write(json.dumps(argv) + "\n")
    state = load()
    version = env_value("WACHBUCH_VERSION") or "latest"
    if argv[:2] == ["run", "--rm"] and argv[3:4] == ["verify"]:
        # Der Container startet cosign mit den Argumenten hinter dem Image.
        os.execvp("cosign", ["cosign", *argv[3:]])
    if argv[:2] == ["run", "--rm"] and any("release-files" in arg for arg in argv):
        files = state.get("release_files")
        if files is None:
            print("MISSING")
        else:
            for local_path, digest in files.items():
                print(f"{local_path} {digest}")
        return 0
    if argv[:1] in (["ps"], ["stop"], ["rm"]):
        return containers(state, argv)
    if argv[:1] == ["compose"]:
        args = argv[1:]
        command = args[0] if args else ""
        if command == "ps":
            if "-q" in args:
                for name in compose_images(version):
                    print("container:" + name)
            return 0
        if command == "config" and "--images" in args:
            print("\n".join(compose_images(version) + state.get("extra_images", [])))
            return 0
        if command == "pull":
            if state.get("pull_fails"):
                return 1
            for name in compose_images(version):
                if name in state.get("remote", {}):
                    state["images"][name] = state["remote"][name]
            save(state)
            return 0
        if command == "up" and args[-1] == "caddy":
            state["caddy_config"] = host_caddyfile()
            save(state)
            return 1 if state.get("caddy_fails") else 0
        if command == "up":
            if not switch_database(state, state["images"].get(compose_images(version)[2])):
                save(state)
                return 1
            save(state)
            if args[-1] == "db":
                return 1 if state.get("db_init_fails") else 0
            app = state["images"].get(compose_images(version)[0])
            if app in state.get("up_migrations", {}):
                # migrate läuft vor web: Migrationen bleiben, auch wenn der Start scheitert.
                state["migrations"] = state["up_migrations"][app]
                save(state)
            used = {state["images"].get(name) for name in compose_images(version)}
            if used & set(state.get("fail_up_ids", [])):
                return 1
            state["running"] = {name: state["images"].get(name) for name in compose_images(version)}
            if "--remove-orphans" in args:
                state["containers"] = [
                    c for c in state.get("containers", []) if (c["project"], c["service"]) != (own_project(), "signal")
                ]
            save(state)
            return 0
        if command == "build":
            return 1 if state.get("build_fails") else 0
        if command == "exec" and "db" in args and any("PG_MAJOR" in arg for arg in args):
            print(state.get("active_major", "17"), end="")
            return 0
        if command == "run" and "restore-test" in args:
            if any("PG_MAJOR" in arg for arg in args):
                print(major_of(state, state["images"].get(compose_images(version)[1])), end="")
                return 0
            if any("django_migrations" in arg for arg in args):
                print(state.get("migrations", 0))
                return 0
            if any("pg_restore" in arg for arg in args):
                return reset(state, args)
            if "test" in args and args[-1].startswith("/backups/"):
                return 0 if args[-1].rsplit("/", 1)[1] in state.get("volume", {}) else 1
            return 0
        if command in ("exec", "run") and "once" in args:
            return create_dump(state, args)
        if command == "exec" and "caddy" in args:
            print(state.get("caddy_config", host_caddyfile()), end="")
            return 0
        if command == "exec" and any("setup_completed" in arg for arg in args):
            print("ja" if state.get("setup_completed") else "nein")
            return 0
        if command == "cp":
            name = args[-2].rsplit("/", 1)[1]
            entry = state.get("volume", {}).get(name)
            if state.get("cp_fails") or entry is None:
                print(f"Error response from daemon: Could not find the file {args[-2]}", file=sys.stderr)
                return 1
            target = args[-1]
            if os.path.isdir(target):
                target = os.path.join(target, name)
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(dump_content(entry))
            return 0
        return 0
    if argv[:1] == ["inspect"] and argv[-1].startswith("container:"):
        name = argv[-1].split(":", 1)[1]
        if "{{.Config.Image}}" in argv:
            print(name)
        else:
            print(state.get("running", state["images"]).get(name, ""))
        return 0
    if argv[:2] == ["image", "inspect"]:
        name = argv[-1]
        image_id = state["images"].get(name)
        if image_id is None:
            return 1
        if any(".RepoDigests" in arg for arg in argv):
            if state.get("inspect_fails"):
                return 1
            if image_id in state.get("local_ids", []):
                return 0 if "{{if .RepoDigests}}" in argv[-2] else 1
            digest = hashlib.sha256(image_id.encode()).hexdigest()
            print(f"{name.rsplit(':', 1)[0]}@sha256:{digest}")
            return 0
        print(image_id)
        return 0
    if argv[:1] == ["tag"]:
        source, target = argv[1], argv[2]
        if re.match(r"^sha256:", source):
            # Wie der containerd-Image-Speicher (Docker 29): Ein Image ohne
            # Namen ist über seine ID nicht mehr erreichbar.
            if source not in state["images"].values():
                print(f"Error response from daemon: No such image: {source}", file=sys.stderr)
                return 1
            state["images"][target] = source
        else:
            if source not in state["images"]:
                return 1
            state["images"][target] = state["images"][source]
        save(state)
        return 0
    if argv[:2] == ["image", "rm"]:
        for name in argv[2:]:
            state["images"].pop(name, None)
        save(state)
        return 0
    if argv[:2] == ["image", "prune"]:
        if "-a" in argv[2:] or "-af" in argv[2:]:
            # Wie `prune -a`: eigene Images ohne laufenden Container entfernen.
            in_use = set(state.get("running", state["images"]).values())
            state["images"] = {name: image_id for name, image_id in state["images"].items() if image_id in in_use}
            save(state)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
