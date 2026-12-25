import fnmatch
import hashlib
import http.client
import os
import re
import socket
import stat
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from devaudit.domain.safety import Problem, require

from .contracts import contract, document
from .syntax import parse_routes

UNSAFE = "UNSAFE_PATH_OR_SSRF_BLOCKED"
OFFLINE = "STRICT_OFFLINE_CONFLICT"
DENY = {
    ".git",
    ".ssh",
    ".gnupg",
    ".aws",
    ".azure",
    ".kube",
    ".docker",
    ".config",
    ".npmrc",
    ".netrc",
    ".pypirc",
    "secrets",
    "credentials",
    "windows.old",
    "program files",
    "program files (x86)",
    "programdata",
    "system32",
    "appdata",
    ".venv",
    "node_modules",
    "__pycache__",
    ".devaudit",
    "$recycle.bin",
}
DOCUMENTS = (
    "manual_api_doc_path",
    "requirements_path",
    "openapi_ref",
    "contract_rules_path",
    "test_records_path",
    "arch_doc_path",
)


def blocked(name):
    key = name.casefold().rstrip(" .")
    return (
        key in DENY
        or key.startswith((".env", "id_rsa"))
        or key.endswith((".pem", ".p12", ".pfx", ".key", ".kdbx"))
        or ":" in key
    )


def remote(value):
    return value and "://" in value


def endpoint(url, strict=False):
    try:
        parsed = urlsplit(url)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        host = parsed.hostname
    except ValueError:
        raise Problem(UNSAFE) from None
    require(
        parsed.scheme in {"http", "https"}
        and host
        and parsed.username is None
        and parsed.port != 0
        and not re.search(r"[\s\\?#%]", url)
        and ".." not in parsed.path.split("/"),
        UNSAFE,
    )
    require(
        host in {"localhost", "127.0.0.1", "::1"},
        OFFLINE if strict else UNSAFE,
        400,
        "仅允许已授权回环地址",
        suggestion="改用本机文件与 disabled",
    )
    return parsed, port


def identity(url):
    if not remote(url):
        return url
    parsed, port = endpoint(url)
    return (
        parsed.scheme,
        port,
        os.path.normpath(parsed.path or "/").replace("\\", "/").casefold(),
    )


def fetch(url):
    parsed, port = endpoint(url)
    try:
        ips = [
            addr[4][0]
            for addr in socket.getaddrinfo(
                parsed.hostname, port, type=socket.SOCK_STREAM
            )
        ]
        require(ips and set(ips) <= {"127.0.0.1", "::1"}, UNSAFE)
        cls = (
            http.client.HTTPSConnection
            if parsed.scheme == "https"
            else http.client.HTTPConnection
        )
        connection = cls(parsed.hostname, port, timeout=3)
        # Pin the connection to a validated literal while retaining hostname/SNI.
        ip = "127.0.0.1" if "127.0.0.1" in ips else "::1"
        connection._create_connection = lambda address, *args, **kw: (
            socket.create_connection((ip, port), *args, **kw)
        )
        try:
            connection.request(
                "GET", parsed.path or "/", headers={"Accept": "application/json"}
            )
            response = connection.getresponse()
            require(not 300 <= response.status < 400, UNSAFE)
            body = response.read(2_000_001)
            require(len(body) <= 2_000_000)
            return response.status, body, response.getheader("X-Build-Commit")
        finally:
            connection.close()
    except TimeoutError:
        raise Problem("UPSTREAM_TIMEOUT", 504, "探测超时") from None
    except (OSError, http.client.HTTPException):
        raise Problem("UPSTREAM_UNAVAILABLE", 502, "无法连接本机服务") from None


def git_state(folder, root):
    if not folder:
        return {}
    # Never discover a repository above the administrator's authorized root.
    repo = next(
        (
            p
            for p in (folder, *folder.parents)
            if p.is_relative_to(root) and (p / ".git").is_dir()
        ),
        None,
    )
    if not repo or (repo / ".git").resolve() != repo / ".git":
        return {}
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_LAZY_FETCH="1",
        GIT_ALLOW_PROTOCOL="",
    )

    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.hooksPath=" + os.devnull,
                *args,
            ],
            cwd=repo,
            timeout=3,
            stderr=subprocess.DEVNULL,
            env=env,
        )

    try:
        commit = git("rev-parse", "--verify", "HEAD").decode().strip()
        # Git status can invoke repository-supplied clean filters.
        if any(
            k.startswith(b"filter.")
            for k in git("config", "--name-only", "--list").splitlines()
        ):
            return {"git_commit": commit}
        changes = git(
            "status", "--porcelain", "--ignore-submodules=all", "--untracked-files=all"
        ).splitlines()
        return {
            "git_commit": commit,
            "git_dirty": bool(changes),
            "dirty_count": len(changes),
        }
    except (OSError, subprocess.SubprocessError):
        return {}


class LocalInputs:
    def __init__(self, root, cleaner):
        require(not str(root).startswith(("\\\\", "//")), UNSAFE)
        self.root = Path(root).resolve(strict=True)
        self.cleaner = cleaner
        self.cleaner.remember(str(self.root), self.root.as_posix())
        require(
            self.root.is_dir()
            and self.root.parent != self.root
            and not str(self.root).startswith("\\\\"),
            UNSAFE,
        )
        require(not any(blocked(s) for s in self.root.parts[1:]), UNSAFE)
        if os.name == "nt":
            require(
                self.root.parts[1].casefold()
                not in {"windows", "system volume information", "recovery"},
                UNSAFE,
            )
        else:
            require(
                self.root.parts[1]
                not in {
                    "etc",
                    "proc",
                    "sys",
                    "dev",
                    "boot",
                    "bin",
                    "sbin",
                    "usr",
                    "lib",
                    "var",
                },
                UNSAFE,
            )

    def path(self, name, globs=(), directory=False):
        require(
            not name.startswith(("\\\\", "//"))
            and ".." not in re.split(r"[\\/]", name),
            UNSAFE,
        )
        path = self.root / Path(name)
        require(path.is_relative_to(self.root), UNSAFE)
        current = self.root
        try:
            for part in path.relative_to(self.root).parts:
                require(not blocked(part), UNSAFE)
                current = current / part
                mode = current.lstat()
                require(
                    not stat.S_ISLNK(mode.st_mode)
                    and not getattr(mode, "st_file_attributes", 0)
                    & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                    UNSAFE,
                )
                alias = current.relative_to(self.root).as_posix()
                require(
                    not any(
                        fnmatch.fnmatch(alias, g)
                        or fnmatch.fnmatch(part, g)
                        or current.match(g)
                        for g in globs
                    ),
                    UNSAFE,
                )
            real = current.resolve(strict=True)
            require(
                real == current
                and real.is_relative_to(self.root)
                and (
                    real.is_dir()
                    if directory
                    else real.is_file() and real.stat().st_nlink == 1
                ),
                UNSAFE,
            )
            return real
        except (OSError, RuntimeError, ValueError):
            raise Problem(UNSAFE) from None

    def aliases(self, c):
        c = c.copy()
        if c.get("base_url"):
            endpoint(c["base_url"], c["strict_offline"])
            c["base_url"] = c["base_url"].rstrip("/")
        if c.get("frontend_url"):
            endpoint(c["frontend_url"], c["strict_offline"])
            c["frontend_url"] = c["frontend_url"].rstrip("/")
        if c.get("linter_config_path"):
            lpath = self.path(c["linter_config_path"], c["exclude_globs"])
            require(
                lpath.name == ".importlinter"
                or lpath.suffix.lower() in {".importlinter", ".ini", ".cfg"},
                UNSAFE,
            )
            raw_linter = self.bytes(c["linter_config_path"], c)
            require(len(raw_linter) <= 262_144, UNSAFE)
            try:
                raw_linter.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise Problem(UNSAFE) from None
            c["linter_config_path"] = "./" + lpath.relative_to(self.root).as_posix()
        for key in ("source_dir", *DOCUMENTS):
            name = c.get(key)
            if not name:
                continue
            if key == "openapi_ref" and remote(name):
                require(
                    not c["strict_offline"] and c["mode"] != "static_only",
                    OFFLINE,
                    400,
                    "离线设置冲突",
                    suggestion="改用本机文件与 disabled",
                )
                endpoint(name)
                continue
            path = self.path(name, c["exclude_globs"], key == "source_dir")
            if key == "manual_api_doc_path":
                require(path.suffix.lower() == ".md", UNSAFE)
                self.bytes(name, c).decode("utf-8-sig")
            c[key] = "./" + path.relative_to(self.root).as_posix()
        return c

    def bytes(self, name, c):
        path = self.path(name, c["exclude_globs"])
        with path.open("rb") as f:
            require(
                os.path.samestat(
                    os.fstat(f.fileno()), self.path(name, c["exclude_globs"]).stat()
                ),
                UNSAFE,
            )
            content = f.read(2_000_001)
        require(len(content) <= 2_000_000)
        return content

    def probe(self, c, source):
        self.aliases(c)
        runtime = c.get("base_url")
        ref = c.get("openapi_ref")
        if source == "runtime_service":
            require(runtime and c["mode"] != "static_only", OFFLINE)
            status, _, build = fetch(runtime)
            return {
                "runtime_service_probe": {
                    "source": runtime,
                    "reachable": status < 500,
                    "build_ref": build
                    if build and re.fullmatch("[0-9a-f]{40,64}", build)
                    else None,
                }
            }
        urls = {}
        if source in ("auto", "declared_openapi") and ref:
            urls["declared_openapi_probe"] = ref
        if source in ("auto", "runtime_openapi") and runtime:
            url = runtime + "/openapi.json"
            if source != "auto" or identity(ref) != identity(url):
                urls["runtime_openapi_probe"] = url
        require(urls, UNSAFE)
        result = {}
        for slot, url in urls.items():
            if remote(url):
                status, raw, _ = fetch(url)
                require(status == 200)
            else:
                raw = self.bytes(url, c)
            result[slot] = contract(raw, url, self.cleaner)
        return result

    def read(self, c, probes):
        self.aliases(c)
        hashes = {}
        files = {}
        folder = None
        total = 0
        if c.get("source_dir"):
            folder = self.path(c["source_dir"], c["exclude_globs"], True)
            for parent, dirs, names in os.walk(folder, followlinks=False):
                dirs.sort()
                for part in dirs.copy() + sorted(names):
                    item = Path(parent) / part
                    if part not in dirs and item.suffix != ".py":
                        continue
                    try:
                        self.path(str(item), c["exclude_globs"], part in dirs)
                    except Problem:
                        if part in dirs:
                            dirs.remove(part)
                        continue
                    if part in dirs:
                        continue
                    raw = self.bytes(str(item), c)
                    total += len(raw)
                    require(total <= 32_000_000 and len(files) < 5000)
                    key = item.relative_to(folder).as_posix()
                    hashes["src/" + key] = hashlib.sha256(raw).hexdigest()
                    files[key] = raw.decode("utf-8-sig", errors="replace")
        docs = {}
        for field in DOCUMENTS:
            name = c.get(field)
            if name and not remote(name):
                raw = self.bytes(name, c)
                hashes[field] = hashlib.sha256(raw).hexdigest()
                docs[field] = raw.decode("utf-8-sig")
        linter_config = None
        if c.get("linter_enabled") and c.get("linter_config_path"):
            raw_linter = self.bytes(c["linter_config_path"], c)
            require(len(raw_linter) <= 262_144, UNSAFE)
            hashes["linter_config_path"] = hashlib.sha256(raw_linter).hexdigest()
            linter_config = raw_linter.decode("utf-8-sig")
        declared = probes.get("declared_openapi_probe")
        ref = c.get("openapi_ref")
        if remote(ref):
            require(
                declared and declared["source"] == ref,
                "STATE_CONFLICT",
                409,
                "请先探测声明契约",
            )
        elif ref:
            declared = contract(docs["openapi_ref"], ref, self.cleaner)
        runtime = probes.get("runtime_openapi_probe")
        comparable = bool(
            declared
            and runtime
            and declared["complete"]
            and runtime["complete"]
            and identity(declared["source"]) != identity(runtime["source"])
        )
        routes = parse_routes(files)
        rules = (
            document(docs["contract_rules_path"])
            if "contract_rules_path" in docs
            else {}
        )
        require(
            isinstance(rules, dict)
            and all(
                isinstance(v, bool)
                for k, v in rules.items()
                if k
                in {
                    "require_security",
                    "require_role",
                    "require_explicit_403",
                    "require_denial",
                }
            )
        )
        return {
            "hashes": hashes,
            "git": git_state(folder, self.root),
            "build_ref": probes.get("runtime_service_probe", {}).get("build_ref"),
            "comparable": comparable,
            "declared": declared,
            "runtime": runtime,
            "routes": routes,
            "files": files,
            "requirements": docs.get("requirements_path", ""),
            "manual": docs.get("manual_api_doc_path"),
            "history": docs.get("test_records_path", ""),
            "rules": rules,
            "linter_config": linter_config,
        }
