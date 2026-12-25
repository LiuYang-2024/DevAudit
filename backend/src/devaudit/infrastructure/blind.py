"""Read-only, no-follow sample access. Only fixed output names may be created."""

import hashlib
import os
import stat
import sys
from contextvars import ContextVar
from time import monotonic

from devaudit.domain.safety import Sanitizer, canonical, Problem
from .contracts import contract
from .syntax import parse_routes


class IsolationError(ValueError):
    pass


active = ContextVar("blind_sample", default=None)


def audit(event, args):
    sample = active.get()
    if sample is None:
        return
    if event in ("socket.connect", "socket.sendto", "socket.getaddrinfo"):
        sample.outbound += 1
        raise PermissionError()
    if event in (
        "os.remove",
        "os.rename",
        "os.mkdir",
        "os.rmdir",
        "os.chmod",
        "os.link",
        "os.symlink",
        "os.truncate",
        "os.utime",
        "subprocess.Popen",
        "os.system",
    ):
        raise PermissionError()
    if event == "open" and args[2] & (
        os.O_CREAT | os.O_WRONLY | os.O_RDWR | os.O_TRUNC
    ):
        if args[0] != sample.writing or not args[2] & os.O_EXCL:
            raise PermissionError()


sys.addaudithook(audit)


def checked(path):
    info = path.lstat()
    if (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise IsolationError()
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        raise IsolationError()
    return info


def safe_path(path):
    if ".." in path.parts or str(path).startswith(("//","\\\\")):
        raise IsolationError()
    path = path.absolute()
    for p in (*reversed(path.parents), path):
        try:
            checked(p)
        except FileNotFoundError:
            if p != path:
                raise
    return path.resolve()


class Sample:
    def __init__(self, root, out):
        self.root, self.out = root, out
        self.outbound = 0
        self.writing = None

    def prepare(self):
        self.root, self.out = safe_path(self.root), safe_path(self.out)
        if (
            not self.root.is_dir()
            or self.root.is_relative_to(self.out)
            or self.out.is_relative_to(self.root)
            or "demo-report-app" in str(self.root).casefold()
            or (self.out.exists() and any(self.out.iterdir()))
        ):
            raise IsolationError()
        self.out.mkdir(mode=0o700,exist_ok=True)
        self.token = active.set(self)

    def finish(self):
        active.reset(self.token)

    def write(self, name, value):
        if safe_path(self.out) != self.out:
            raise IsolationError()
        path = self.out / name
        self.writing = str(path)
        try:
            with path.open("x", encoding="utf8", newline="\n") as stream:
                stream.write(value if isinstance(value, str) else canonical(value))
        finally:
            self.writing = None

    def manifest(self):
        entries = {}
        pending = [self.root]
        while pending:
            directory = pending.pop()
            checked(directory)
            names = set()
            for p in directory.iterdir():
                name = p.relative_to(self.root).as_posix()
                if p.name.casefold() in names or p.name.casefold() == "demo-report-app":
                    raise IsolationError()
                names.add(p.name.casefold())
                info = checked(p)
                h = hashlib.sha256()
                if stat.S_ISDIR(info.st_mode):
                    pending.append(p)
                    kind, size = "directory", 0
                else:
                    kind, size = "file", info.st_size
                    with p.open("rb") as stream:
                        if not os.path.samestat(info, os.fstat(stream.fileno())):
                            raise OSError()
                        for block in iter(lambda: stream.read(131072), b""):
                            h.update(block)
                    end = checked(p)
                    if (info.st_size, info.st_mtime_ns) != (
                        end.st_size,
                        end.st_mtime_ns,
                    ):
                        raise OSError()
                entries[name] = dict(type=kind, size=size, sha256=h.hexdigest())
            if {"golden.json", "golden-m1b.json", "openapi.yaml"} <= names:
                raise IsolationError()
        return dict(sorted(entries.items(), key=lambda item: item[0].encode()))

    def facts(self, manifest, degraded):
        files, requirements, declared = {}, [], None
        deadline = monotonic() + 60
        for name, entry in manifest.items():
            if monotonic() > deadline:
                raise TimeoutError()
            if entry["type"] != "file":
                continue
            path = self.root / name
            if path.suffix.lower() not in (".py", ".md") and path.name.lower() not in (
                "openapi.json",
                "openapi.yaml",
                "openapi.yml",
            ):
                continue
            if entry["size"] > 2_000_000:
                degraded.add("大文件未解析")
                continue
            if safe_path(path) != path:
                raise IsolationError()
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
                raise OSError()
            try:
                text = raw.decode("utf-8-sig")
                if path.suffix.lower() == ".py":
                    files[name] = text
                elif path.suffix.lower() == ".md":
                    requirements.append(text)
                elif declared is None:
                    declared = contract(raw, "local", Sanitizer())
                else:
                    degraded.add("多份契约仅解析首份")
            except (ValueError, TypeError, Problem):
                degraded.add("输入格式不可解析")
        routes = parse_routes(files)
        if not routes["operations"]:
            degraded.add("未识别支持的源码路由")
        if not declared:
            degraded.add("没有可解析的本地契约")
        return dict(
            files=files,
            requirements="\n".join(requirements),
            routes=routes,
            declared=declared,
            history="",
            rules={},
        )
