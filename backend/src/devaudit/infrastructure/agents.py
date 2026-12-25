"""Read-only local policy. CLI support requires an offline static binary in bubblewrap."""

import asyncio
import hashlib
import json
import os
import re
import signal
import stat
import tempfile
from pathlib import Path

from devaudit.domain.safety import Problem, canonical, digest, require

from .contracts import document

CLI = "local_cli_agent"
HTTP = "http_mcp_agent"
BWRAP = Path("/usr/bin/bwrap")


def trusted(path):
    require(
        path.is_absolute()
        and not str(path).startswith(("\\", "//"))
        and ".." not in path.parts
    )
    for parent in (*reversed(path.parents), path):
        info = parent.lstat()
        require(
            not stat.S_ISLNK(info.st_mode)
            and not getattr(info, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
        if os.name == "posix":
            require(info.st_uid in {0, os.getuid()} and not info.st_mode & 0o022)
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    if os.name == "nt":
        import win32api
        import win32security as sec

        token = sec.OpenProcessToken(win32api.GetCurrentProcess(), 8)
        user = sec.GetTokenInformation(token, sec.TokenUser)[0]
        owners = {sec.ConvertSidToStringSid(user), "S-1-5-18", "S-1-5-32-544"}
        for item in [path.parent, path]:
            sd = sec.GetFileSecurity(str(item), 5)
            require(
                sec.ConvertSidToStringSid(sd.GetSecurityDescriptorOwner()) in owners
            )
            acl = sd.GetSecurityDescriptorDacl()
            require(acl is not None)
            for i in range(acl.GetAceCount()):
                header, mask, sid = acl.GetAce(i)
                if header[0] == 0 and mask & 0x500D0156:
                    # OWNER RIGHTS denotes the already verified file owner.
                    require(sec.ConvertSidToStringSid(sid) in owners | {"S-1-3-4"})
    return info


def read(path, limit):
    info = trusted(path)
    require(info.st_size <= limit)
    with path.open("rb") as stream:
        require(os.path.samestat(os.fstat(stream.fileno()), info))
        raw = stream.read(limit + 1)
    require(len(raw) <= limit and os.path.samestat(info, trusted(path)))
    return raw, (info.st_dev, info.st_ino, info.st_mtime_ns)


def catalog(validate_url):
    rows = {
        "gemini": dict(
            allowlist_id="gemini",
            provider_mode=CLI,
            label="Gemini",
            models=[],
            availability="missing",
            requires_secret=False,
            base_url=None,
        )
    }
    # A discovered installation alone never establishes the required isolation policy.
    for candidate in (
        Path.home() / ".local/bin/gemini",
        Path("/usr/bin/gemini")
        if os.name == "posix"
        else Path.home() / "AppData/Roaming/npm/gemini.cmd",
    ):
        try:
            if candidate.is_file():
                rows["gemini"]["availability"] = "blocked"
                break
        except OSError:
            rows["gemini"]["availability"] = "blocked"
    warnings = []
    path = Path.home() / ".devaudit" / "cli_allowlist.yaml"
    try:
        raw, stamp = read(path, 65536)
        spec = document(raw)
        require(isinstance(spec, dict) and set(spec) == {"agents"})
        entries = spec["agents"]
        require(isinstance(entries, list) and len(entries) <= 64)
    except FileNotFoundError:
        return rows, warnings
    except Exception:
        return rows, ["目录无法核验"]
    ids = [x.get("allowlist_id") for x in entries if isinstance(x, dict)]
    for x in entries:
        try:
            name = x["allowlist_id"]
            require(
                re.fullmatch("[a-zA-Z0-9_-]{1,160}", name)
                and ids.count(name) == 1
                and name not in rows
            )
            mode = x["provider_mode"]
            require(mode in (CLI, HTTP))
            models = x["models"]
            require(
                isinstance(models, list)
                and 0 < len(models) <= 32
                and all(re.fullmatch(r"[\w.:-]{1,120}", v) for v in models)
            )
            require(re.fullmatch(r"[\w .-]{1,80}", x["label"]))
            base = {"allowlist_id", "provider_mode", "label", "models"}
            row = {k: x[k] for k in base}
            row["availability"] = "blocked"
            row["requires_secret"] = False
            row["base_url"] = None
            rows[name] = row
            identity = [stamp, hashlib.sha256(raw).hexdigest(), x]
            if mode == CLI:
                require(
                    set(x) == base | {"executable", "sha256", "args"}
                    and x["args"] == ["--offline", "--no-tools", "--json"]
                )
                require(os.name == "posix" and os.geteuid() != 0)
                trusted(BWRAP)
                exe = Path(x["executable"])
                data, meta = read(exe, 128 * 1024 * 1024)
                require(
                    data.startswith(b"\x7fELF")
                    and os.access(exe, os.X_OK)
                    and hashlib.sha256(data).hexdigest() == x["sha256"]
                )
                identity.append(meta)
            else:
                require(
                    set(x) == base | {"base_url", "requires_secret"}
                    and type(x["requires_secret"]) is bool
                )
                p, _ = validate_url(x["base_url"], False)
                require(
                    p.path == "/v1/proposals"
                    and (
                        p.hostname in ("127.0.0.1", "::1")
                        or (p.scheme == "https" and x["requires_secret"])
                    )
                )
                row["requires_secret"] = x["requires_secret"]
                row["base_url"] = f"{p.scheme}://{p.netloc}{p.path}"
            row.update(fingerprint=digest(identity), policy=x, availability="available")
        except Exception:
            warnings.append("已隔离不可核验的目录项")
    return rows, warnings


async def invoke(policy, body, timeout):
    data, _ = read(Path(policy["executable"]), 128 * 1024 * 1024)
    require(hashlib.sha256(data).hexdigest() == policy["sha256"])
    with (
        tempfile.TemporaryDirectory() as folder,
        tempfile.TemporaryDirectory() as private,
    ):
        binary = Path(private) / "agent"
        binary.write_bytes(data)
        binary.chmod(0o500)
        args = [
            str(BWRAP),
            "--unshare-all",
            "--die-with-parent",
            "--clearenv",
            "--cap-drop",
            "ALL",
            "--ro-bind",
            str(binary),
            "/agent",
            "--dir",
            "/work",
            "--chdir",
            "/work",
            "--",
            "/agent",
            *policy["args"],
        ]
        async with asyncio.timeout(timeout):
            proc = await asyncio.create_subprocess_exec(
                *args,
                shell=False,
                cwd=folder,
                env={},
                start_new_session=True,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                proc.stdin.write(canonical(body).encode())
                proc.stdin.close()
                data = bytearray()
                while chunk := await proc.stdout.read(8192):
                    data.extend(chunk)
                    require(len(data) <= 262144, "INVALID_MODEL_JSON")
                require(await proc.wait() == 0, "MODEL_UNAVAILABLE")
                return bytes(data)
            finally:
                if proc.returncode is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await proc.stdout.read()
                    await proc.wait()


def decode(raw):
    try:
        require(len(raw) <= 262144, "INVALID_MODEL_JSON")

        def unique(items):
            require(len(items) == len(dict(items)), "INVALID_MODEL_JSON")
            return dict(items)

        result = json.loads(raw, object_pairs_hook=unique)
        canonical(result)
        require(isinstance(result, dict), "INVALID_MODEL_JSON")
        return result
    except (ValueError, RecursionError):
        raise Problem("INVALID_MODEL_JSON") from None
