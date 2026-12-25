"""Extract static declarations only. Never import the inspected application."""

import ast
import re

METHODS = {"get", "post", "put", "delete", "patch", "options", "head"}
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)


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
