"""Extract static declarations only. Never import the inspected application."""

import ast
import re

from devaudit.domain.retrieval import tokenize
from devaudit.domain.safety import digest

METHODS = {"get", "post", "put", "delete", "patch", "options", "head"}
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
CHUNK_PRIORITY = {
    "route_handler": 0,
    "dependency": 1,
    "middleware": 2,
    "service_fn": 3,
    "helper_fn": 4,
    "schema_class": 5,
}
AUTH_NAME_RE = re.compile(
    r"admin|role|scope|auth|guard|policy|permission|logged_in|require_|enforce_",
    re.IGNORECASE,
)


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return dotted(node.value) + "." + node.attr
    return ""


def option(call, key):
    return next((v.value for v in call.keywords if v.arg == key), None)


def literal(node, default=None):
    if node is None:
        return default
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value


def dependencies(nodes):
    for root in nodes:
        if root:
            for call in ast.walk(root):
                if isinstance(call, ast.Call) and dotted(call.func).split(".")[-1] in {
                    "Depends",
                    "Security",
                }:
                    yield dotted(
                        call.args[0] if call.args else option(call, "dependency")
                    )


def parse_routes(files):
    functions = {}
    classes = {}
    routers = {}
    parents = {}
    aliases = {}
    pending = []
    middleware = False
    uncertain = []

    def qualified(file, node):
        head, _, tail = dotted(node).partition(".")
        if not head:
            return "?"
        return aliases.get((file, head), file + "." + head) + (
            "." + tail if tail else ""
        )

    for path, source in files.items():
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            uncertain.append(path)
            continue
        file = path.removesuffix(".py").replace("/", ".")
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                classes[file + "." + node.name] = (node, path)
            if isinstance(node, ast.ImportFrom):
                prefix = file.split(".")[: -node.level] if node.level else []
                module = ".".join(filter(None, [*prefix, node.module]))
                for alias in node.names:
                    aliases[file, alias.asname or alias.name] = (
                        module + "." + alias.name
                    )
            if isinstance(node, ast.Import):
                for alias in node.names:
                    aliases[file, alias.asname or alias.name] = alias.name
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(
                node.value, ast.Call
            ):
                call = node.value
                if dotted(call.func).split(".")[-1] in ("FastAPI", "APIRouter"):
                    key = qualified(
                        file,
                        node.targets[0]
                        if isinstance(node, ast.Assign)
                        else node.target,
                    )
                    routers[key] = (
                        literal(option(call, "prefix"), ""),
                        [
                            qualified(file, ast.Name(id=d))
                            for d in dependencies([option(call, "dependencies")])
                        ],
                    )
                    middleware |= option(call, "middleware") is not None
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                call = node.value
                if (
                    isinstance(call.func, ast.Attribute)
                    and call.func.attr == "include_router"
                ):
                    child = qualified(
                        file, call.args[0] if call.args else option(call, "router")
                    )
                    deps = [
                        qualified(file, ast.Name(id=d))
                        for d in dependencies([option(call, "dependencies")])
                    ]
                    parents.setdefault(child, []).append(
                        (
                            qualified(file, call.func.value),
                            literal(option(call, "prefix"), ""),
                            deps,
                        )
                    )
                elif dotted(call.func).endswith(
                    ("add_api_route", "add_route", "mount")
                ):
                    uncertain.append(f"{path}:{node.lineno}")
            if isinstance(node, FUNCTION):
                functions[file + "." + node.name] = [
                    qualified(file, ast.Name(id=d)) for d in dependencies([node.args])
                ]
                for dec in node.decorator_list:
                    if not isinstance(dec, ast.Call) or not isinstance(
                        dec.func, ast.Attribute
                    ):
                        continue
                    method = dec.func.attr
                    if method not in METHODS | {"api_route"}:
                        continue
                    methods = [method] if method != "api_route" else []
                    if method == "api_route":
                        arg = option(dec, "methods")
                        if isinstance(arg, (ast.List, ast.Tuple)):
                            methods = [literal(item, "") for item in arg.elts]
                    suffix = literal(dec.args[0] if dec.args else option(dec, "path"))
                    if (
                        suffix is None
                        or not methods
                        or not all(m and m.lower() in METHODS for m in methods)
                    ):
                        uncertain.append(f"{path}:{node.lineno}")
                        continue
                    for verb in methods:
                        pending.append((path, file, node, dec, verb.upper(), suffix))
        middleware |= any(
            isinstance(n, ast.Call)
            and dotted(n.func).endswith(("middleware", "add_middleware"))
            for n in ast.walk(tree)
        )

    def prefixes(router, seen=()):
        if router in seen or router not in routers or len(seen) > 50:
            uncertain.append(router)
            return
        prefix, deps = routers[router]
        if prefix is None:
            uncertain.append(router)
            return
        if router not in parents:
            yield prefix, deps
        for parent, extra, more in parents.get(router, []):
            if extra is None:
                uncertain.append(router)
                continue
            for base, inherited in prefixes(parent, seen + (router,)):
                yield base + extra + prefix, inherited + more + deps

    routes = {}
    for path, file, node, dec, verb, suffix in pending:
        for prefix, inherited in prefixes(qualified(file, dec.func.value)):
            route = prefix + suffix
            key = verb + " " + route
            deps = []
            seen = set()
            todo = inherited + [
                qualified(file, ast.Name(id=d)) for d in dependencies([node.args, dec])
            ]
            while todo:
                dep = todo.pop(0)
                if dep not in seen:
                    seen.add(dep)
                    deps.append(dep.rsplit(".", 1)[-1])
                    todo.extend(functions.get(dep, []))
            params = {}
            parameters = {}
            args = node.args
            positional = args.posonlyargs + args.args
            defaults = [None] * (len(positional) - len(args.defaults)) + args.defaults
            for a, default in zip(
                positional + args.kwonlyargs, defaults + args.kw_defaults
            ):
                kind = (
                    "path"
                    if re.search(r"\{" + re.escape(a.arg) + r"[:}]", route)
                    else "query"
                )
                for hint in [a.annotation, default]:
                    for n in ast.walk(hint) if hint else []:
                        if isinstance(n, ast.Call):
                            tag = dotted(n.func).split(".")[-1].lower()
                            if tag in {
                                "path",
                                "header",
                                "cookie",
                                "body",
                                "query",
                                "depends",
                                "security",
                                "form",
                                "file",
                            }:
                                kind = tag
                params[a.arg] = kind
                if kind in ("query", "path", "header", "cookie"):
                    alias = (
                        option(default, "alias")
                        if isinstance(default, ast.Call)
                        else None
                    )
                    field = literal(
                        alias, a.arg.replace("_", "-") if kind == "header" else a.arg
                    )
                    if field:
                        parameters.setdefault("request:" + kind, {})[field] = dict(
                            file=path, start=a.lineno, end=a.end_lineno
                        )
            if key in routes:
                uncertain.append(key)
                routes[key]["ambiguous"] = True
                continue
            fields = {}

            def expand(annotation, parent="", seen=()):
                if isinstance(annotation, ast.Subscript):
                    annotation = annotation.slice
                name = qualified(file, annotation)
                if name not in classes or name in seen or len(seen) > 12:
                    return
                cls, model_path = classes[name]
                if any("alias_generator" in ast.unparse(member) for member in cls.body):
                    return
                for member in cls.body:
                    if not isinstance(member, ast.AnnAssign) or not isinstance(
                        member.target, ast.Name
                    ):
                        continue
                    attr = member.target.id
                    if isinstance(member.value, ast.Call) and not (
                        isinstance(by_alias, ast.Constant) and by_alias.value is False
                    ):
                        alias = option(member.value, "serialization_alias") or option(
                            member.value, "alias"
                        )
                        if alias:
                            attr = literal(alias)
                            if not attr:
                                continue
                    field = parent + attr
                    fields[field] = dict(
                        file=model_path, start=member.lineno, end=member.end_lineno
                    )
                    expand(member.annotation, field + ".", seen + (name,))

            by_alias = option(dec, "response_model_by_alias")
            if by_alias is None or isinstance(by_alias, ast.Constant):
                expand(option(dec, "response_model") or node.returns)
            routes[key] = {
                "request_fields": parameters,
                "response_fields": fields,
                "file": path,
                "symbol": node.name,
                "start": node.lineno,
                "end": node.end_lineno,
                "parameters": params,
                "depends": deps,
                "ambiguous": False,
            }
    return {"operations": routes, "middleware": middleware, "uncertain": uncertain}


def _extract_middleware_paths(node):
    """Extract static route path literals guarded by a middleware function."""
    paths = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Compare):
            left_text = ast.unparse(sub.left) if hasattr(ast, "unparse") else ""
            if "path" in left_text.lower():
                for comp in sub.comparators:
                    for item in ast.walk(comp):
                        if (
                            isinstance(item, ast.Constant)
                            and isinstance(item.value, str)
                            and item.value.startswith("/")
                            and len(item.value) > 1
                            and item.value not in paths
                        ):
                            paths.append(item.value)
        elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
            if sub.func.attr in ("startswith", "match", "fullmatch"):
                target_text = dotted(sub.func.value).lower()
                if "path" in target_text and sub.args:
                    val = literal(sub.args[0])
                    if val and val.startswith("/") and len(val) > 1 and val not in paths:
                        paths.append(val)
    return paths


def _looks_like_auth_guard(node, calls):
    if AUTH_NAME_RE.search(node.name):
        return True
    if any(AUTH_NAME_RE.search(c) for c in calls):
        return True
    has_deny_status = False
    has_role_ref = False
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant):
            if sub.value in (401, 403):
                has_deny_status = True
            elif isinstance(sub.value, str) and AUTH_NAME_RE.search(sub.value):
                has_role_ref = True
        elif isinstance(sub, ast.Name) and AUTH_NAME_RE.search(sub.id):
            has_role_ref = True
    return has_deny_status and has_role_ref


def extract_chunks(files, routes, cleaner, max_chunks=2000):
    """Read-only AST semantic chunking. Never imports or executes target source code."""
    parsed = {}
    aliases = {}
    filtered = 0
    for path, source in sorted(files.items()):
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            filtered += 1
            continue
        parsed[path] = (tree, source.splitlines())
        file_mod = path.removesuffix(".py").replace("/", ".")
        for node in tree.body:
            if isinstance(node, ast.ImportFrom):
                prefix = file_mod.split(".")[: -node.level] if node.level else []
                module = ".".join(filter(None, [*prefix, node.module]))
                for alias in node.names:
                    aliases[(file_mod, alias.asname or alias.name)] = (
                        f"{module}.{alias.name}" if module else alias.name
                    )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    aliases[(file_mod, alias.asname or alias.name)] = alias.name

    def resolve_name(file_mod, raw_name):
        if not raw_name:
            return ""
        head, _, tail = raw_name.partition(".")
        base = aliases.get((file_mod, head), f"{file_mod}.{head}")
        return f"{base}.{tail}" if tail else base

    route_lookup = {}
    for op_name, meta in (routes.get("operations") or {}).items():
        method, _, rpath = op_name.partition(" ")
        route_lookup[(meta["file"], meta["symbol"], meta["start"])] = (
            method,
            rpath,
            meta,
        )

    dep_symbols = set()
    mw_symbols = set()
    called_symbols = set()
    func_deps = {}

    for path, (tree, _) in parsed.items():
        file_mod = path.removesuffix(".py").replace("/", ".")
        for node in tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                call = node.value
                if dotted(call.func).endswith("add_middleware") and call.args:
                    mw_symbols.add(resolve_name(file_mod, dotted(call.args[0])))
                for d in dependencies([call]):
                    dep_symbols.add(resolve_name(file_mod, d))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(
                node.value, ast.Call
            ):
                for d in dependencies([node.value]):
                    dep_symbols.add(resolve_name(file_mod, d))
            elif isinstance(node, FUNCTION):
                qname = f"{file_mod}.{node.name}"
                dlist = [
                    resolve_name(file_mod, d)
                    for d in dependencies([node.args, *node.decorator_list])
                    if d
                ]
                func_deps[qname] = dlist
                dep_symbols.update(dlist)
                for dec in node.decorator_list:
                    if isinstance(dec, ast.Call) and dotted(dec.func).endswith(
                        "middleware"
                    ):
                        mw_symbols.add(qname)
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        cname = dotted(sub.func)
                        if cname and cname.split(".")[-1] not in ("Depends", "Security"):
                            called_symbols.add(resolve_name(file_mod, cname))

    # Propagate transitive dependencies
    todo = list(dep_symbols)
    while todo:
        sym = todo.pop()
        for child in func_deps.get(sym, []):
            if child not in dep_symbols:
                dep_symbols.add(child)
                todo.append(child)

    raw_chunks = []
    seen_keys = set()

    def make_summary(lines, start_line, end_line, fallback_sig):
        nonlocal filtered
        raw_text = "\n".join(lines[start_line - 1 : end_line])[:1200]
        cleaned = cleaner.clean(raw_text) if cleaner else raw_text
        if cleaned != raw_text:
            filtered += 1
        if not isinstance(cleaned, str) or cleaned == "***" or not cleaned.strip():
            sig = cleaner.clean(fallback_sig) if cleaner else fallback_sig
            return sig if isinstance(sig, str) and sig != "***" else fallback_sig.split("(")[0]
        return cleaned

    for path, (tree, lines) in parsed.items():
        file_mod = path.removesuffix(".py").replace("/", ".")
        for node in tree.body:
            if isinstance(node, FUNCTION):
                qname = f"{file_mod}.{node.name}"
                route_info = route_lookup.get((path, node.name, node.lineno))
                dec_lines = [d.lineno for d in node.decorator_list if hasattr(d, "lineno")]
                start_line = min(dec_lines) if dec_lines else node.lineno
                end_line = max(start_line, getattr(node, "end_lineno", node.lineno) or node.lineno)

                calls = []
                for d in dependencies([node.args, *node.decorator_list]):
                    if d:
                        rd = resolve_name(file_mod, d)
                        if rd not in calls:
                            calls.append(rd)
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        cname = dotted(sub.func)
                        if cname and cname.split(".")[-1] not in ("Depends", "Security"):
                            rc = resolve_name(file_mod, cname)
                            if rc not in calls:
                                calls.append(rc)

                is_mw = qname in mw_symbols or any(
                    isinstance(dec, ast.Call) and dotted(dec.func).endswith("middleware")
                    for dec in node.decorator_list
                )
                if route_info:
                    kind = "route_handler"
                elif is_mw:
                    kind = "middleware"
                elif qname in dep_symbols:
                    kind = "dependency"
                elif "service" in path.lower() or qname in called_symbols:
                    kind = "service_fn"
                else:
                    kind = "helper_fn"

                summary_text = make_summary(
                    lines, start_line, end_line, f"def {node.name}(...):"
                )
                mw_paths = _extract_middleware_paths(node) if is_mw else []
                is_guard = _looks_like_auth_guard(node, calls)
                r_method = route_info[0] if route_info else ""
                r_path = route_info[1] if route_info else ""
                ckey = (path, qname, start_line)
                if ckey in seen_keys:
                    continue
                seen_keys.add(ckey)
                cdigest = digest(
                    {
                        "file_path": path,
                        "symbol_name": qname,
                        "start_line": start_line,
                        "end_line": end_line,
                        "summary_text": summary_text,
                    }
                )
                toks = tokenize(
                    " ".join([path, qname, r_method, r_path, summary_text, *calls])
                )
                raw_chunks.append(
                    {
                        "file_path": path,
                        "symbol_name": qname,
                        "chunk_kind": kind,
                        "start_line": start_line,
                        "end_line": end_line,
                        "chunk_digest": cdigest,
                        "summary_text": summary_text,
                        "tokens": toks,
                        "calls": calls,
                        "route_method": r_method,
                        "route_path": r_path,
                        "is_middleware": is_mw,
                        "middleware_paths": mw_paths,
                        "is_auth_guard": is_guard,
                    }
                )
            elif isinstance(node, ast.ClassDef):
                qname = f"{file_mod}.{node.name}"
                base_names = {dotted(b).split(".")[-1] for b in node.bases}
                is_schema = "BaseModel" in base_names or any(
                    dotted(d).split(".")[-1] == "dataclass" for d in node.decorator_list
                )
                is_mw = qname in mw_symbols
                if not is_schema and not is_mw:
                    continue
                start_line = node.lineno
                end_line = max(start_line, getattr(node, "end_lineno", node.lineno) or node.lineno)
                ckey = (path, qname, start_line)
                if ckey in seen_keys:
                    continue
                seen_keys.add(ckey)
                summary_text = make_summary(
                    lines, start_line, end_line, f"class {node.name}:"
                )
                cdigest = digest(
                    {
                        "file_path": path,
                        "symbol_name": qname,
                        "start_line": start_line,
                        "end_line": end_line,
                        "summary_text": summary_text,
                    }
                )
                kind = "middleware" if is_mw else "schema_class"
                toks = tokenize(" ".join([path, qname, summary_text]))
                raw_chunks.append(
                    {
                        "file_path": path,
                        "symbol_name": qname,
                        "chunk_kind": kind,
                        "start_line": start_line,
                        "end_line": end_line,
                        "chunk_digest": cdigest,
                        "summary_text": summary_text,
                        "tokens": toks,
                        "calls": [],
                        "route_method": "",
                        "route_path": "",
                        "is_middleware": is_mw,
                        "middleware_paths": [],
                        "is_auth_guard": False,
                    }
                )

    raw_chunks.sort(
        key=lambda c: (
            CHUNK_PRIORITY.get(c["chunk_kind"], 99),
            c["file_path"],
            c["start_line"],
            c["symbol_name"],
        )
    )
    truncated = max(0, len(raw_chunks) - max_chunks)
    return raw_chunks[:max_chunks], truncated, filtered


class ASTChunker:
    def extract(self, files, routes, cleaner, max_chunks=2000):
        return extract_chunks(files, routes, cleaner, max_chunks=max_chunks)
