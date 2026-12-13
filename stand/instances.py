"""Управление экземплярами стенда и списком серверов Nginx."""

import re
import subprocess
import time
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile

import docker
from docker.models.containers import Container

from .config import ROOT, Config
from .events import write_event

UPSTREAM = ROOT / "nginx/upstream.d/targets.conf"
EMPTY = "server 127.0.0.1:8000 down;\n"
LABEL = "vkr.role=target"
NAME = re.compile(r"vkr-target-([1-9]\d*)")
HEALTH = """import json, urllib.request
with urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=1) as response:
    raise SystemExit(0 if response.status == 200 and json.load(response) == {'status':'ok'} else 1)
"""


def number(name: str) -> int:
    match = NAME.fullmatch(name)
    return int(match[1]) if match else 0


def render_targets(names: set[str], balancing: str) -> str:
    if not names:
        return EMPTY
    if not all(number(name) for name in names):
        raise ValueError("Неверное имя экземпляра")
    prefix = "least_conn;\n" if balancing == "least_conn" else ""
    return prefix + "".join(f"server {name}:8000;\n" for name in sorted(names, key=number))


def write_targets(path: Path, contents: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="ascii", delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(contents)
    try:
        temporary.chmod(0o644)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class InstanceManager:
    def __init__(
        self,
        client: docker.DockerClient,
        config: Config,
        events: Path = ROOT / "runtime/events.jsonl",
        upstream: Path = UPSTREAM,
    ) -> None:
        self.client = client
        self.config = config
        self.events = events
        self.upstream = upstream

    def _targets(self) -> dict[str, Container]:
        return {c.name: c for c in self.client.containers.list(all=True, filters={"label": LABEL})}

    def _registered(self) -> set[str]:
        if not self.upstream.exists():
            return set()
        return set(
            re.findall(r"^server (vkr-target-\d+):8000;", self.upstream.read_text(), re.MULTILINE)
        )

    def _record(self, event: str, name: str) -> None:
        running = self.client.containers.list(filters={"label": LABEL})
        write_event(self.events, event, name, len(running), len(self._registered()))

    def nginx_status(self) -> str:
        try:
            return self.client.containers.get(self.config.nginx.container).status
        except docker.errors.NotFound:
            return "absent"

    def list(self) -> list[dict[str, str | bool]]:
        registered = self._registered()
        targets = self._targets()
        return [
            {"instance": name, "status": targets[name].status, "registered": name in registered}
            for name in sorted(targets, key=number)
        ]

    def _apply(self, names: set[str]) -> None:
        previous = self.upstream.read_text() if self.upstream.exists() else EMPTY
        contents = render_targets(names, self.config.nginx.balancing)
        nginx = self.client.containers.get(self.config.nginx.container)
        write_targets(self.upstream, contents)
        try:
            for option in (["-t"], ["-s", "reload"]):
                result = nginx.exec_run(["nginx", *option])
                if result.exit_code:
                    raise RuntimeError(result.output.decode(errors="replace"))
        except (Exception, KeyboardInterrupt):
            write_targets(self.upstream, previous)
            raise

    def ensure_nginx(self) -> None:
        active = {name for name, c in self._targets().items() if c.status == "running"}
        names = self._registered() & active
        contents = render_targets(names, self.config.nginx.balancing)
        if self.nginx_status() != "running":
            write_targets(self.upstream, contents)
            subprocess.run(["docker", "compose", "up", "-d", "nginx"], cwd=ROOT, check=True)
        elif not self.upstream.exists() or self.upstream.read_text() != contents:
            self._apply(names)

    def start_instance(self) -> str:
        occupied = {c.name for c in self.client.containers.list(all=True)}
        index = 1
        while f"vkr-target-{index}" in occupied:
            index += 1
        name = f"vkr-target-{index}"
        target = self.config.target
        container = self.client.containers.create(
            target.image,
            network="vkr_net",
            name=name,
            hostname=name,
            nano_cpus=round(target.cpu_limit * 1e9),
            mem_limit=target.mem_limit,
            cpuset_cpus=target.cpuset,
            labels={"vkr.role": "target"},
            environment={"WORK_ITERATIONS": str(target.work_iterations)},
        )
        try:
            container.start()
            self._record("container_started", name)
        except (Exception, KeyboardInterrupt):
            container.remove(force=True)
            raise
        return name

    def wait_ready(self, name: str, timeout: float = 30) -> None:
        container = self._targets()[name]
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if container.exec_run(["python", "-c", HEALTH]).exit_code == 0:
                self._record("ready", name)
                return
            time.sleep(0.2)
        raise TimeoutError(f"{name}: /health не ответил за {timeout} с")

    def register(self, name: str) -> None:
        registered = self._registered()
        if name not in registered:
            self._apply(registered | {name})
            self._record("registered", name)

    def deregister(self, name: str) -> None:
        registered = self._registered()
        if name in registered:
            self._apply(registered - {name})
            self._record("deregistered", name)

    def _remove(self, container: Container) -> None:
        name = container.name
        with suppress(docker.errors.NotFound):
            if container.status == "running":
                container.stop(timeout=10)
            container.remove(force=True)
        self._record("container_stopped", name)

    def stop_instance(self, name: str) -> None:
        container = self._targets()[name]
        self.deregister(name)
        time.sleep(self.config.instances.drain_seconds)
        self._remove(container)

    def set_count(self, n: int, register_delay_s: float = 0) -> None:
        limits = self.config.instances
        if not limits.min <= n <= limits.max:
            raise ValueError(f"Число экземпляров должно быть от {limits.min} до {limits.max}")
        if register_delay_s < 0:
            raise ValueError("Задержка регистрации не может быть отрицательной")
        self.ensure_nginx()
        targets = self._targets()
        active = []
        for name, container in targets.items():
            if container.status == "running":
                active.append(name)
            else:
                self._remove(container)
        active.sort(key=number)
        for name in reversed(active[n:]):
            self.stop_instance(name)
        added = []
        try:
            for index in range(n):
                name = ""
                if index >= len(active):
                    name = self.start_instance()
                    added.append(name)
                else:
                    name = active[index]
                if name not in self._registered():
                    self.wait_ready(name)
                    if register_delay_s:
                        time.sleep(register_delay_s)
                    self.register(name)
        except (Exception, KeyboardInterrupt):
            try:
                self._record("error", name)
            finally:
                for created in reversed(added):
                    self.stop_instance(created)
            raise

    def reset(self) -> None:
        targets = self._targets()
        registered = self._registered()
        if self.nginx_status() == "running":
            self._apply(set())
        else:
            write_targets(self.upstream, EMPTY)
        for name in sorted(registered, key=number, reverse=True):
            self._record("deregistered", name)
        if registered:
            time.sleep(self.config.instances.drain_seconds)
        for name in sorted(targets, key=number, reverse=True):
            self._remove(targets[name])

    def down(self) -> None:
        self.reset()
        subprocess.run(["docker", "compose", "down"], cwd=ROOT, check=True)
