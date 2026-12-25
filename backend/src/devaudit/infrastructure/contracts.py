"""Read-only, bounded OpenAPI projections. No network reference resolver."""

import re

import yaml

from devaudit.domain.safety import Problem, digest, require

METHODS = {"get", "head", "options", "post", "put", "patch", "delete", "trace"}


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = {}
        for key_node, val_node in node.value:
            key = str(self.construct_object(key_node, deep=deep))
            require(key not in result)
            result[key] = self.construct_object(val_node, deep=deep)
        return result


def document(raw):
    try:
        require(len(raw) <= 2_000_000)
        for event in yaml.parse(raw, Loader=UniqueLoader):
            require(not isinstance(event, yaml.AliasEvent))
        return yaml.load(raw, Loader=UniqueLoader)
    except (yaml.YAMLError, ValueError, RecursionError, TypeError):
        raise Problem() from None


def contract(raw, source, cleaner):
    spec = document(raw)
    require(
        isinstance(spec, dict)
        and re.fullmatch(r"3\.1\.\d+", str(spec.get("openapi", "")))
        and isinstance(spec.get("paths"), dict)
    )
    complete = True
    require(isinstance(spec.get("components", {}), dict))
    schemes = spec.get("components", {}).get("securitySchemes", {})
    require(isinstance(schemes, dict))
    budget = 50000

    def resolve(node, seen=(), depth=0):
        nonlocal complete, budget
        budget -= 1
        require(depth < 60 and budget >= 0)
        if isinstance(node, list):
            return [resolve(item, seen, depth + 1) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            ref = node["$ref"]
            if not isinstance(ref, str) or not ref.startswith("#/") or ref in seen:
                complete = False
                return {}
            target = spec
            for key in ref[2:].split("/"):
                target = (
                    target.get(key.replace("~1", "/").replace("~0", "~"))
                    if isinstance(target, dict)
                    else None
                )
            if not isinstance(target, dict):
                complete = False
                return {}
            return resolve(
                {**target, **{k: v for k, v in node.items() if k != "$ref"}},
                (*seen, ref),
                depth + 1,
            )
        return {key: resolve(value, seen, depth + 1) for key, value in node.items()}

    def pointer_for(pointer):
        # Preserve the concrete declaration behind a local reference.
        node = spec
        path = "#"
        for segment in pointer[2:].split("/"):
            key = segment.replace("~1", "/").replace("~0", "~")
            seen = set()
            while isinstance(node, dict) and key not in node and "$ref" in node:
                ref = node["$ref"]
                if not isinstance(ref, str) or ref in seen or not ref.startswith("#/"):
                    return None
                seen.add(ref)
                path = ref
                node = spec
                for part in ref[2:].split("/"):
                    node = (
                        node.get(part.replace("~1", "/").replace("~0", "~"))
                        if isinstance(node, dict)
                        else None
                    )
            if isinstance(node, list) and key.isdigit() and int(key) < len(node):
                node = node[int(key)]
            elif isinstance(node, dict) and key in node:
                node = node[key]
            else:
                return None
            path += "/" + segment
        return path

    def normalized(item, key=""):
        if isinstance(item, list):
            values = [normalized(x) for x in item]
            return (
                sorted(values, key=digest)
                if key
                in (
                    "security",
                    "enum",
                    "required",
                    "type",
                    "allOf",
                    "oneOf",
                    "anyOf",
                    "parameters",
                )
                else values
            )
        if isinstance(item, dict):
            # Never remove a property merely because its name is also an annotation.
            labels = (
                "properties",
                "patternProperties",
                "headers",
                "content",
                "$defs",
                "dependentSchemas",
            )
            return {
                k: normalized(v, "" if key in labels else k)
                for k, v in item.items()
                if key in labels
                or k
                not in (
                    "summary",
                    "description",
                    "operationId",
                    "tags",
                    "title",
                    "example",
                    "examples",
                    "externalDocs",
                    "servers",
                )
            }
        return item

    index = {}
    fingerprints = {}
    for path, group in resolve(spec["paths"]).items():
        if not path.startswith("/") or not isinstance(group, dict):
            complete = False
            continue
        for method, op in group.items():
            if method.lower() not in METHODS:
                continue
            operation = method.upper() + " " + path
            if not isinstance(op, dict) or operation in index:
                complete = False
                continue
            responses = op.get("responses", {})
            security = op.get("security", spec.get("security", []))
            if (
                not isinstance(responses, dict)
                or not responses
                or not isinstance(security, list)
                or not all(isinstance(x, dict) for x in security)
            ):
                complete = False
                continue
            params = {}
            for items in [group.get("parameters", []), op.get("parameters", [])]:
                seen_params = set()
                require(isinstance(items, list))
                for param in items:
                    if (
                        not isinstance(param, dict)
                        or not isinstance(param.get("name"), str)
                        or param.get("in") not in ("query", "path", "cookie", "header")
                    ):
                        complete = False
                        continue
                    pair = (param["in"], param["name"])
                    if (
                        pair in seen_params
                        or (pair[0] == "path" and param.get("required") is not True)
                        or not ("schema" in param or "content" in param)
                    ):
                        complete = False
                    seen_params.add(pair)
                    params[pair] = param
            if any(("path", p) not in params for p in re.findall(r"{([^}]+)}", path)):
                complete = False
            if any(
                not re.fullmatch(r"(?:[1-5](?:XX|[0-9]{2})|default)", k)
                or not isinstance(v, dict)
                or not isinstance(v.get("description"), str)
                for k, v in responses.items()
            ):
                complete = False
            if any(
                name not in schemes
                or not isinstance(scopes, list)
                or not all(isinstance(s, str) for s in scopes)
                for rule in security
                for name, scopes in rule.items()
            ):
                complete = False
            used = {
                name: resolve(schemes.get(name)) for rule in security for name in rule
            }
            if any(
                not isinstance(scheme, dict) or not scheme.get("type")
                for scheme in used.values()
            ):
                complete = False
            fingerprints[operation] = digest(
                normalized(
                    {
                        "parameters": list(params.values()),
                        "security": security,
                        "schemes": used,
                        "responses": responses,
                        "requestBody": op.get("requestBody"),
                    }
                )
            )
            fields = {}

            def extract(schema, pointer, group, parent=""):
                if not isinstance(schema, dict):
                    return
                if "items" in schema:
                    extract(schema["items"], pointer + "/items", group, parent)
                props = schema.get("properties")
                if not isinstance(props, dict):
                    return
                for key, prop in props.items():
                    ptr = (
                        pointer
                        + "/properties/"
                        + key.replace("~", "~0").replace("/", "~1")
                    )
                    fields.setdefault(group, {})[parent + key] = ptr
                    extract(prop, ptr, group, parent + key + ".")

            root = (
                "#/paths/" + path.replace("~", "~0").replace("/", "~1") + "/" + method
            )
            for code, response in responses.items():
                if isinstance(response, dict) and isinstance(
                    response.get("content"), dict
                ):
                    media = response["content"].get("application/json")
                    if isinstance(media, dict):
                        extract(
                            media.get("schema"),
                            root
                            + "/responses/"
                            + code
                            + "/content/application~1json/schema",
                            "response:" + code,
                        )
            body = op.get("requestBody")
            if isinstance(body, dict) and isinstance(body.get("content"), dict):
                media = body["content"].get("application/json")
                if isinstance(media, dict):
                    extract(
                        media.get("schema"),
                        root + "/requestBody/content/application~1json/schema",
                        "request:body",
                    )
            for origin, parameters in (
                (root.rsplit("/", 1)[0], group.get("parameters", [])),
                (root, op.get("parameters", [])),
            ):
                for pos, param in enumerate(parameters):
                    if (
                        isinstance(param, dict)
                        and isinstance(param.get("name"), str)
                        and param.get("in") in ("path", "query", "header", "cookie")
                    ):
                        fields.setdefault("request:" + param["in"], {})[
                            param["name"]
                        ] = origin + "/parameters/" + str(pos) + "/name"
            fields["status"] = {code: root + "/responses/" + code for code in responses}
            fields = {
                direction: {
                    name: actual
                    for name, ptr in names.items()
                    if (actual := pointer_for(ptr))
                }
                for direction, names in fields.items()
            }
            query_bounds = {}
            invalid_statuses = [int(c) for c in ("400", "422") if c in responses]
            for (loc, pname), param in sorted(params.items()):
                schema = param.get("schema") if isinstance(param, dict) else None
                if (
                    loc == "query"
                    and isinstance(schema, dict)
                    and schema.get("type") == "integer"
                    and type(schema.get("minimum")) is int
                    and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,63}", pname)
                ):
                    query_bounds[pname] = {
                        "minimum": schema["minimum"],
                        "invalid_statuses": invalid_statuses or [400, 422],
                    }
            index[operation] = {
                "fields": fields,
                "security": bool(security) and all(security),
                "responses": sorted(responses),
                "description": str(op.get("description", "")),
                "parameters": sorted(p[1] for p in params),
                **({"query_bounds": query_bounds} if query_bounds else {}),
            }
    safe = cleaner.clean(index)
    return {
        "source": source,
        "index": safe,
        "complete": complete and safe == index and bool(index),
        "digest": digest(fingerprints),
        "operations": len(index),
    }
