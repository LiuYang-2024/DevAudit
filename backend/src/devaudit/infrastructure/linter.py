"""Pure static AST + INI parser for target project .importlinter contracts.

Zero target code execution, zero imports of target modules, zero custom contract_types plugins.
"""

import ast
import configparser
import re

from devaudit.domain.linter_rules import evaluate_contracts

PKG_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")
BUILTIN_CONTRACT_TYPES = frozenset({"layers", "forbidden", "independence"})
DANGEROUS_KEYS = frozenset({"contract_types", "session_options"})


def _parse_multiline(raw: str | None) -> list[str]:
    if not raw:
        return []
    out = []
    for line in raw.splitlines():
        val = line.strip()
        if val and not val.startswith("#"):
            out.append(val)
    return out


def _is_type_checking_guard(test: ast.AST) -> bool:
    if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
        return True
    if (
        isinstance(test, ast.Attribute)
        and test.attr == "TYPE_CHECKING"
        and isinstance(test.value, ast.Name)
    ):
        return True
    return False


def _file_to_module(rel_posix: str, root_package: str) -> tuple[str, list[str]]:
    rel = rel_posix.replace("\\", "/").removeprefix("./")
    parts = rel.split("/")
    if parts[-1] == "__init__.py":
        mod_parts = [root_package, *parts[:-1]]
        pkg_parts = mod_parts
    else:
        stem = parts[-1].removesuffix(".py")
        mod_parts = [root_package, *parts[:-1], stem]
        pkg_parts = [root_package, *parts[:-1]]
    return ".".join(p for p in mod_parts if p), [p for p in pkg_parts if p]


def extract_ast_imports(
    files: dict[str, str], root_package: str
) -> tuple[list[dict], list[dict]]:
    """Extract all static import edges from files via ast.parse (never imports target code)."""
    known_modules = {root_package}
    file_modules = {}
    for rel_path in sorted(files):
        mod, pkg = _file_to_module(rel_path, root_package)
        file_modules[rel_path] = (mod, pkg)
        parts = mod.split(".")
        for i in range(1, len(parts) + 1):
            known_modules.add(".".join(parts[:i]))

    edges = []
    dynamic_warnings = []

    for rel_path in sorted(files):
        source = files[rel_path]
        mod_name, pkg_parts = file_modules[rel_path]
        lines = source.splitlines()
        try:
            tree = ast.parse(source, filename=rel_path)
        except SyntaxError:
            dynamic_warnings.append(
                {
                    "file": rel_path,
                    "line": 1,
                    "reason": "SYNTAX_ERROR",
                    "message": "源码存在语法错误，静态导入解析已跳过该文件",
                }
            )
            continue

        def walk(node: ast.AST, in_type_checking: bool = False):
            if isinstance(node, ast.If) and _is_type_checking_guard(node.test):
                for child in node.body:
                    walk(child, True)
                for child in node.orelse:
                    walk(child, in_type_checking)
                return

            if not in_type_checking:
                if isinstance(node, ast.Import):
                    stmt = (
                        lines[node.lineno - 1].strip()
                        if 1 <= node.lineno <= len(lines)
                        else ""
                    )
                    for alias in node.names:
                        if alias.name:
                            edges.append(
                                {
                                    "source_module": mod_name,
                                    "target_module": alias.name,
                                    "file": rel_path,
                                    "line": node.lineno,
                                    "col": node.col_offset,
                                    "statement": stmt,
                                }
                            )
                elif isinstance(node, ast.ImportFrom):
                    stmt = (
                        lines[node.lineno - 1].strip()
                        if 1 <= node.lineno <= len(lines)
                        else ""
                    )
                    level = node.level or 0
                    if level == 0:
                        base = node.module or ""
                    else:
                        up = level - 1
                        if up > len(pkg_parts):
                            base = ""
                        else:
                            prefix = pkg_parts[: len(pkg_parts) - up] if up else list(pkg_parts)
                            base = ".".join(
                                [*prefix, *([node.module] if node.module else [])]
                            )
                    if node.module:
                        emitted_sub = False
                        for alias in node.names:
                            if alias.name and alias.name != "*":
                                sub = f"{base}.{alias.name}" if base else alias.name
                                if sub in known_modules:
                                    emitted_sub = True
                                    edges.append(
                                        {
                                            "source_module": mod_name,
                                            "target_module": sub,
                                            "file": rel_path,
                                            "line": node.lineno,
                                            "col": node.col_offset,
                                            "statement": stmt,
                                        }
                                    )
                        if base and not emitted_sub:
                            edges.append(
                                {
                                    "source_module": mod_name,
                                    "target_module": base,
                                    "file": rel_path,
                                    "line": node.lineno,
                                    "col": node.col_offset,
                                    "statement": stmt,
                                }
                            )
                    else:
                        for alias in node.names:
                            if alias.name and alias.name != "*":
                                target = f"{base}.{alias.name}" if base else alias.name
                                edges.append(
                                    {
                                        "source_module": mod_name,
                                        "target_module": target,
                                        "file": rel_path,
                                        "line": node.lineno,
                                        "col": node.col_offset,
                                        "statement": stmt,
                                    }
                                )
                elif isinstance(node, ast.Call):
                    fn = node.func
                    is_dyn = (isinstance(fn, ast.Name) and fn.id == "__import__") or (
                        isinstance(fn, ast.Attribute) and fn.attr == "import_module"
                    )
                    if is_dyn:
                        dynamic_warnings.append(
                            {
                                "file": rel_path,
                                "line": node.lineno,
                                "reason": "DYNAMIC_IMPORT",
                                "message": "检测到无法静态完全解析的动态导入调用，已记录透明告警",
                            }
                        )

            for child in ast.iter_child_nodes(node):
                walk(child, in_type_checking)

        walk(tree, False)

    return edges, dynamic_warnings


class StaticLinter:
    """Safe static analyzer for .importlinter contracts without executing target code."""

    def check(
        self, config_text: str, files: dict[str, str], source_dir: str | None = None
    ) -> dict:
        parser = configparser.RawConfigParser(interpolation=None)
        security_warnings = []
        try:
            parser.read_string(config_text)
        except configparser.Error:
            return {
                "root_packages": [],
                "contracts_count": 0,
                "violations": [],
                "ignored_imports_count": 0,
                "ignored_imports": [],
                "security_warnings": [
                    {
                        "contract_id": "config",
                        "reason": "INVALID_LINTER_CONFIG",
                        "message": ".importlinter 配置语法无法解析",
                    }
                ],
                "dynamic_import_warnings": [],
            }

        if not parser.has_section("importlinter"):
            return {
                "root_packages": [],
                "contracts_count": 0,
                "violations": [],
                "ignored_imports_count": 0,
                "ignored_imports": [],
                "security_warnings": [
                    {
                        "contract_id": "config",
                        "reason": "MISSING_IMPORTLINTER_SECTION",
                        "message": "配置文件缺少 [importlinter] 主节",
                    }
                ],
                "dynamic_import_warnings": [],
            }

        main_sec = parser["importlinter"]
        for key in main_sec:
            if key.lower() in DANGEROUS_KEYS:
                security_warnings.append(
                    {
                        "contract_id": "importlinter",
                        "reason": "CONTRACT_TYPE_PLUGIN_BLOCKED",
                        "message": f"禁止加载自定义插件配置键 {key}，已拒绝执行并转为安全告警",
                    }
                )

        raw_roots = _parse_multiline(
            main_sec.get("root_packages") or main_sec.get("root_package")
        )
        root_packages = []
        for root in raw_roots:
            if PKG_RE.fullmatch(root):
                root_packages.append(root)
            else:
                security_warnings.append(
                    {
                        "contract_id": "importlinter",
                        "reason": "INVALID_ROOT_PACKAGE",
                        "message": "非法 root_package 标识符，已拒绝",
                    }
                )
        if not root_packages:
            fallback = (
                (source_dir or "src").replace("\\", "/").rstrip("/").split("/")[-1]
                or "src"
            )
            if PKG_RE.fullmatch(fallback):
                root_packages = [fallback]

        contracts = []
        for section in parser.sections():
            if not section.startswith("importlinter:contract:"):
                continue
            cid = section.split("importlinter:contract:", 1)[1].strip() or "unnamed"
            sec = parser[section]
            if any(k.lower() in DANGEROUS_KEYS for k in sec):
                security_warnings.append(
                    {
                        "contract_id": cid,
                        "reason": "CONTRACT_TYPE_PLUGIN_BLOCKED",
                        "message": f"契约 {cid} 含受禁插件键，已拒绝加载",
                    }
                )
                continue
            ctype = (sec.get("type") or "").strip().lower()
            if ctype not in BUILTIN_CONTRACT_TYPES:
                security_warnings.append(
                    {
                        "contract_id": cid,
                        "reason": "CONTRACT_TYPE_PLUGIN_BLOCKED",
                        "message": f"契约 {cid} 使用非内置契约类型 {ctype or 'unknown'}，已拒绝执行自定义插件",
                    }
                )
                continue
            allow_indirect_raw = (sec.get("allow_indirect_imports") or "false").strip().lower()
            contracts.append(
                {
                    "contract_id": cid,
                    "name": (sec.get("name") or cid).strip(),
                    "type": ctype,
                    "layers": _parse_multiline(sec.get("layers")),
                    "containers": _parse_multiline(sec.get("containers")),
                    "source_modules": _parse_multiline(sec.get("source_modules")),
                    "forbidden_modules": _parse_multiline(sec.get("forbidden_modules")),
                    "modules": _parse_multiline(sec.get("modules")),
                    "ignore_imports": _parse_multiline(sec.get("ignore_imports")),
                    "allow_indirect_imports": allow_indirect_raw in {"true", "1", "yes"},
                }
            )

        all_edges = []
        dynamic_warnings = []
        for root_pkg in root_packages:
            edges, dyn = extract_ast_imports(files, root_pkg)
            all_edges.extend(edges)
            dynamic_warnings.extend(dyn)

        evaluated = evaluate_contracts(contracts, all_edges)
        return {
            "root_packages": root_packages,
            "contracts_count": len(contracts),
            "violations": evaluated["violations"],
            "ignored_imports_count": evaluated["ignored_imports_count"],
            "ignored_imports": evaluated["ignored_imports"],
            "security_warnings": security_warnings,
            "dynamic_import_warnings": dynamic_warnings,
        }
