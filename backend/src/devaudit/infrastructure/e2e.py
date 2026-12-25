"""Optional Playwright E2E runner with SSRF/same-origin guard, DOM mask, and PNG metadata stripping.

NEVER imports playwright at module top level so service startup and E0-E3 work with zero Playwright dependency.
"""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import os
from pathlib import Path
import socket
import stat
import struct
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from devaudit.domain.safety import Problem, require

from .local import endpoint

PNG_SIG = b"\x89PNG\r\n\x1a\n"
SAFE_PNG_CHUNKS = frozenset({b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"})
MAX_PNG_BYTES = 2_097_152
MASK_SELECTORS = (
    'input[type="password"]',
    "[data-sensitive]",
    '[name*="token" i]',
    '[name*="secret" i]',
)

_PROBE_CACHE: dict[str, dict] = {}


def strip_png_metadata(raw: bytes) -> tuple[bytes, int, int]:
    """Pure Python PNG chunk filter: retain only essential pixel chunks, strip tEXt/iTXt/zTXt/eXIf."""
    if not raw or not raw.startswith(PNG_SIG):
        raise ValueError("Invalid PNG signature")
    pos = len(PNG_SIG)
    out = bytearray(PNG_SIG)
    width = height = 0
    seen_ihdr = False
    seen_iend = False
    while pos + 12 <= len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        end = pos + 12 + length
        if end > len(raw):
            raise ValueError("Truncated PNG chunk")
        chunk_data = raw[pos + 8 : pos + 8 + length]
        if ctype == b"IHDR":
            if length < 8:
                raise ValueError("Invalid IHDR")
            width, height = struct.unpack(">II", chunk_data[:8])
            seen_ihdr = True
        if ctype in SAFE_PNG_CHUNKS:
            out.extend(raw[pos:end])
        if ctype == b"IEND":
            seen_iend = True
            break
        pos = end
    if not seen_ihdr or not seen_iend or width <= 0 or height <= 0:
        raise ValueError("Incomplete PNG image")
    if len(out) > MAX_PNG_BYTES:
        raise ValueError("PNG exceeds 2MB limit")
    return bytes(out), width, height


def _resolve_chromium_in_thread() -> str | None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        return p.chromium.executable_path


def probe_playwright() -> dict:
    """Read-only probe for optional playwright package and installed Chromium binary (never downloads)."""
    spec = importlib.util.find_spec("playwright.sync_api")
    if spec is None:
        return {
            "available": False,
            "reason": '未安装可选依赖 playwright，请运行 pip install -e ".[e2e]" 并执行 playwright install chromium',
            "browser": None,
        }
    cache_key = f"{spec.origin}|{os.environ.get('PLAYWRIGHT_BROWSERS_PATH', '')}"
    if cache_key in _PROBE_CACHE:
        return dict(_PROBE_CACHE[cache_key])
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            exe = pool.submit(_resolve_chromium_in_thread).result(timeout=10)
        if exe and os.path.isfile(exe):
            res = {"available": True, "reason": None, "browser": "chromium"}
        else:
            res = {
                "available": False,
                "reason": "已安装 playwright，但未检测到本地 Chromium 内核，请运行 playwright install chromium",
                "browser": None,
            }
    except Exception:
        res = {
            "available": False,
            "reason": "Playwright 或 Chromium 内核不可用，请检查安装环境",
            "browser": None,
        }
    _PROBE_CACHE[cache_key] = res
    return dict(res)


def _is_loopback_host(host: str | None, port: int) -> bool:
    if not host or host not in {"127.0.0.1", "localhost", "::1"}:
        return False
    try:
        addrs = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        ips = {a[4][0] for a in addrs}
        return bool(ips) and ips <= {"127.0.0.1", "::1"}
    except OSError:
        return False


def _same_origin_loopback(req_url: str, allowed_origin: tuple[str, str, int]) -> tuple[bool, str]:
    try:
        parsed = urlsplit(req_url)
    except ValueError:
        return False, "invalid_url"
    if parsed.scheme not in {"http", "https"}:
        return False, "blocked_scheme"
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if (parsed.scheme, host, port) != allowed_origin:
        return False, "cross_origin_blocked"
    if not _is_loopback_host(host, port):
        return False, "non_loopback_blocked"
    return True, "ok"


class PlaywrightE2ERunner:
    """Isolated headless Chromium runner with full-route SSRF blocking and redacted PNG storage."""

    def __init__(self, artifacts_root: Path):
        self.artifacts_root = Path(artifacts_root).resolve()

    def probe(self) -> dict:
        return probe_playwright()

    def check_ssrf_guard(self, allowed_url: str) -> bool:
        parsed, port = endpoint(allowed_url, strict=True)
        origin = (parsed.scheme, parsed.hostname, port)
        blocked_targets = (
            "http://169.254.169.254/latest/meta-data/",
            "https://evil.invalid/steal",
            "http://10.0.0.1:8080/internal",
            f"http://127.0.0.1:{port + 1}/other-port",
        )
        return all(not _same_origin_loopback(u, origin)[0] for u in blocked_targets)

    def _safe_artifact_path(self, rel_path: str) -> Path:
        require(
            rel_path
            and not rel_path.startswith(("/", "\\"))
            and ".." not in rel_path.replace("\\", "/").split("/"),
            "NOT_FOUND",
            404,
            "资源不可见",
        )
        root = self.artifacts_root
        current = root
        for part in Path(rel_path).parts:
            current = current / part
            if not current.exists():
                raise Problem("NOT_FOUND", 404, "资源不可见")
            mode = current.lstat()
            if stat.S_ISLNK(mode.st_mode) or (
                getattr(mode, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            ):
                raise Problem("NOT_FOUND", 404, "资源不可见")
        resolved = current.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise Problem("NOT_FOUND", 404, "资源不可见")
        return resolved

    def _ws_dir(self, workspace_hash: str) -> str:
        return (workspace_hash or "ws")[:16]

    def save_screenshot(
        self, workspace_hash: str, batch_id: str, raw_png: bytes, *, route_path: str, probe_id: str
    ) -> dict:
        clean_png, width, height = strip_png_metadata(raw_png)
        aid = "art_" + uuid4().hex[:16]
        ws_dir = self._ws_dir(workspace_hash)
        target_dir = self.artifacts_root / ws_dir / batch_id
        self.artifacts_root.mkdir(parents=True, mode=0o700, exist_ok=True)
        (self.artifacts_root / ws_dir).mkdir(parents=True, mode=0o700, exist_ok=True)
        target_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        dest = target_dir / f"{aid}.png"
        dest.write_bytes(clean_png)
        try:
            dest.chmod(0o600)
        except OSError:
            pass
        sha = hashlib.sha256(clean_png).hexdigest()
        rel_path = dest.relative_to(self.artifacts_root).as_posix()
        return {
            "artifact_id": aid,
            "probe_id": probe_id,
            "route_path": route_path,
            "rel_path": rel_path,
            "sha256": sha,
            "byte_size": len(clean_png),
            "width": width,
            "height": height,
            "redacted": True,
            "purged": False,
        }

    def read_screenshot(self, rel_path: str, expected_sha256: str) -> bytes:
        path = self._safe_artifact_path(rel_path)
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected_sha256:
            raise Problem("NOT_FOUND", 404, "资源不可见")
        return data

    def purge_batch_artifacts(self, workspace_hash: str, batch_id: str) -> int:
        root = self.artifacts_root
        batch_dir = root / self._ws_dir(workspace_hash) / batch_id
        if not batch_dir.exists():
            return 0
        try:
            mode = batch_dir.lstat()
            if stat.S_ISLNK(mode.st_mode):
                return 0
            resolved_dir = batch_dir.resolve(strict=True)
            if not resolved_dir.is_relative_to(root):
                return 0
        except OSError:
            return 0
        removed = 0
        for child in list(resolved_dir.iterdir()):
            try:
                cmode = child.lstat()
                if stat.S_ISLNK(cmode.st_mode):
                    continue
                cpath = child.resolve(strict=True)
                if cpath.is_relative_to(root) and cpath.is_file():
                    cpath.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                continue
        try:
            resolved_dir.rmdir()
        except OSError:
            pass
        return removed

    def _run_sync(
        self,
        target_url: str,
        probe: dict,
        *,
        workspace_hash: str,
        batch_id: str,
        credential: str | None,
        auth_type: str | None,
        auth_header_name: str | None,
        capture_screenshots: bool,
        timeout_sec: int,
        cleaner,
    ) -> dict:
        from playwright.sync_api import sync_playwright

        parsed_target, port = endpoint(target_url, strict=True)
        allowed_origin = (parsed_target.scheme, parsed_target.hostname, port)
        require(_is_loopback_host(parsed_target.hostname, port), "UNSAFE_PATH_OR_SSRF_BLOCKED")
        timeout_ms = max(5, min(60, int(timeout_sec or 15))) * 1000
        start = monotonic()

        console_errors: list[str] = []
        page_errors: list[str] = []
        failed_requests: list[dict] = []
        blocked_requests: list[dict] = []
        screenshots: list[dict] = []
        defect_types: list[str] = []
        actual_status: int | None = None

        def clean_str(text: str) -> str:
            val = str(text or "")[:500]
            return cleaner.clean(val) if cleaner else val

        extra_headers = {}
        if probe["kind"] == "route_render" and credential and auth_type:
            if auth_type == "bearer":
                extra_headers["Authorization"] = f"Bearer {credential}"
            elif auth_type == "cookie":
                extra_headers["Cookie"] = credential
            elif auth_type == "api_key_header" and auth_header_name:
                extra_headers[auth_header_name] = credential

        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                args=["--disable-extensions", "--no-first-run"],
            )
            context = None
            try:
                context = browser.new_context(
                    viewport={"width": 1280, "height": 720},
                    accept_downloads=False,
                    extra_http_headers=extra_headers or None,
                )

                def intercept(route):
                    req = route.request
                    ok, reason = _same_origin_loopback(req.url, allowed_origin)
                    req_parsed = urlsplit(req.url)
                    if not ok:
                        blocked_requests.append(
                            {
                                "method": req.method,
                                "path": clean_str(req_parsed.path or "/"),
                                "reason": reason,
                            }
                        )
                        route.abort("blockedbyclient")
                        return
                    allowed_method = req.method in {"GET", "HEAD", "OPTIONS"} or (
                        probe["kind"] == "login_check"
                        and req.method == "POST"
                        and req_parsed.path == probe["path"]
                    )
                    if not allowed_method:
                        blocked_requests.append(
                            {
                                "method": req.method,
                                "path": clean_str(req_parsed.path or "/"),
                                "reason": "write_method_blocked",
                            }
                        )
                        route.abort("blockedbyclient")
                        return
                    route.continue_()

                context.route("**/*", intercept)
                page = context.new_page()
                page.set_default_timeout(timeout_ms)

                page.on(
                    "console",
                    lambda msg: console_errors.append(clean_str(msg.text))
                    if msg.type == "error" and len(console_errors) < 20
                    else None,
                )
                page.on(
                    "pageerror",
                    lambda exc: page_errors.append(clean_str(str(exc)))
                    if len(page_errors) < 20
                    else None,
                )

                def on_response(resp):
                    if resp.status >= 400 and len(failed_requests) < 20:
                        rp = urlsplit(resp.url)
                        failed_requests.append(
                            {
                                "method": resp.request.method,
                                "path": clean_str(rp.path or "/"),
                                "status": resp.status,
                            }
                        )

                def on_req_failed(req):
                    if len(failed_requests) < 20:
                        rp = urlsplit(req.url)
                        failed_requests.append(
                            {
                                "method": req.method,
                                "path": clean_str(rp.path or "/"),
                                "status": 0,
                            }
                        )

                page.on("response", on_response)
                page.on("requestfailed", on_req_failed)

                full_url = target_url.rstrip("/") + probe["path"]
                resp = page.goto(full_url, wait_until="networkidle", timeout=timeout_ms)
                actual_status = resp.status if resp else None

                if probe["kind"] == "login_check":
                    if actual_status is None or actual_status >= 400:
                        defect_types.append("route_error")
                    else:
                        page.fill(
                            probe["username_selector"],
                            probe.get("account_label") or "demo",
                            timeout=timeout_ms,
                        )
                        page.fill(
                            probe["pass_field_selector"],
                            credential or "",
                            timeout=timeout_ms,
                        )
                        page.click(probe["submit_selector"], timeout=timeout_ms)
                        try:
                            page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 5000))
                        except Exception:
                            pass
                        page.wait_for_timeout(250)

                        cur_path = urlsplit(page.url).path
                        success_prefix = probe.get("success_path_prefix") or ""
                        login_api_failed = any(
                            r.get("status", 0) >= 400 or r.get("status") == 0
                            for r in failed_requests
                        )
                        if login_api_failed:
                            defect_types.append("api_request_failed")
                        if (
                            (success_prefix and not cur_path.startswith(success_prefix))
                            or login_api_failed
                            or console_errors
                        ):
                            defect_types.append("login_failed")
                        if page_errors:
                            defect_types.append("page_error")
                else:
                    if actual_status is None or actual_status >= 400:
                        defect_types.append("route_error")
                    cur_parsed = urlsplit(page.url)
                    if (
                        cur_parsed.scheme,
                        cur_parsed.hostname,
                        cur_parsed.port or (443 if cur_parsed.scheme == "https" else 80),
                    ) != allowed_origin:
                        defect_types.append("route_error")
                    if page_errors or console_errors:
                        defect_types.append("page_error")
                    if any(
                        r.get("path") != probe["path"] or r.get("status", 0) >= 400
                        for r in failed_requests
                    ) and actual_status and actual_status < 400:
                        defect_types.append("api_request_failed")
                    body_text = (page.locator("body").inner_text() or "").strip()
                    if not body_text:
                        defect_types.append("blank_screen")
                    elif probe.get("expected_text") and probe["expected_text"] not in body_text:
                        defect_types.append("route_error")

                if capture_screenshots:
                    mask_sels = list(MASK_SELECTORS)
                    if probe.get("pass_field_selector"):
                        mask_sels.append(probe["pass_field_selector"])
                    masks = [page.locator(sel) for sel in mask_sels]
                    raw_png = page.screenshot(
                        full_page=False,
                        type="png",
                        mask=masks,
                        mask_color="#64748b",
                    )
                    art = self.save_screenshot(
                        workspace_hash,
                        batch_id,
                        raw_png,
                        route_path=probe["path"],
                        probe_id=probe["probe_id"],
                    )
                    screenshots.append(art)
            finally:
                if context is not None:
                    try:
                        context.close()
                    except Exception:
                        pass
                try:
                    browser.close()
                except Exception:
                    pass

        unique_defects = list(dict.fromkeys(defect_types))
        return {
            "passed": not unique_defects,
            "actual_status": actual_status,
            "defect_types": unique_defects,
            "console_errors": console_errors,
            "page_errors": page_errors,
            "failed_requests": failed_requests,
            "blocked_requests": blocked_requests,
            "screenshots": screenshots,
            "duration_ms": int((monotonic() - start) * 1000),
        }

    def run_probe(
        self,
        target_url: str,
        probe: dict,
        *,
        workspace_hash: str,
        batch_id: str,
        credential: str | None = None,
        auth_type: str | None = None,
        auth_header_name: str | None = None,
        capture_screenshots: bool = True,
        timeout_sec: int = 15,
        cleaner=None,
    ) -> dict:
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(
                self._run_sync,
                target_url,
                probe,
                workspace_hash=workspace_hash,
                batch_id=batch_id,
                credential=credential,
                auth_type=auth_type,
                auth_header_name=auth_header_name,
                capture_screenshots=capture_screenshots,
                timeout_sec=timeout_sec,
                cleaner=cleaner,
            ).result(timeout=max(20, int(timeout_sec or 15) + 15))
