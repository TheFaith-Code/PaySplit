"""Generate docs/PaySplit.postman_collection.json from api/openapi.json."""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SAMPLE = {
    "email": "ada@example.com", "password": "password123", "full_name": "Ada Lovelace",
    "bvn": "12345678901", "label": "Mother", "kind": "percent", "bank_code": "058",
    "selfie_image": "data:image/jpeg;base64,ZGVtbyBzZWxmaWUgaW1hZ2UgcGxhY2Vob2xkZXIgZm9yIHRoZSBtb2NrIEtZQyBwcm92aWRlcg==",
    "account_number": "0123456789", "recipient_id": "{{recipient_id}}",
    "rule_id": "{{rule_id}}", "income_id": "{{income_id}}", "amount": 60000000,
    "pay_day": 25, "value": 1000, "priority": 1, "account": "ada@example.com",
    "direction": "credit", "limit": 50,
}
CASES = {("RecipientIn", "kind"): "external", ("RuleIn", "kind"): "percent"}


def sample(name, schema, spec):
    if "$ref" in schema:
        ref = schema["$ref"].split("/")[-1]
        return sample(ref, spec["components"]["schemas"].get(ref, {}), spec)
    if name in SAMPLE:
        return SAMPLE[name]
    if "enum" in schema:
        return schema["enum"][0]
    t = schema.get("type", "object")
    if t == "object":
        return {k: CASES.get((name, k)) or sample(k, v, spec)
                for k, v in schema.get("properties", {}).items()}
    if t == "array":
        return [sample(name, schema.get("items", {}), spec)]
    if t == "integer":
        return 1
    if t == "number":
        return 1
    if t == "boolean":
        return True
    return "string"


def sample_for(schema_name, spec):
    return sample(schema_name, {"$ref": f"#/components/schemas/{schema_name}"}, spec)


def body_for(op, spec):
    content = op.get("requestBody", {}).get("content", {}).get("application/json")
    if not content:
        return None
    return json.dumps(sample("body", content["schema"], spec), indent=2)


def query_for(path, op):
    params = [p for p in op.get("parameters", []) if p["in"] == "query"]
    if not params:
        return []
    return [{"key": p["name"], "value": "{{" + p["name"] + "}}" if p["name"] in SAMPLE else ""} for p in params]


def request_item(path, method, op, spec):
    url = "{{base_url}}" + path
    item = {"name": op.get("summary") or f"{method.upper()} {path}", "request": {
        "method": method.upper(), "header": [], "url": {"raw": url, "host": ["{{base_url}}"],
        "path": [re.sub(r"\{(\w+)\}", r"{{\1}}", p) for p in path.split("/") if p],
        "query": query_for(path, op)},
        "description": op.get("description", "")}}
    body = body_for(op, spec)
    if body:
        item["request"]["header"].append({"key": "content-type", "value": "application/json"})
        item["request"]["body"] = {"mode": "raw", "raw": body, "options": {"raw": {"language": "json"}}}
    if op.get("security"):
        item["request"]["auth"] = {"type": "bearer",
                                   "bearer": [{"key": "token", "value": "{{token}}", "type": "string"}]}
    if path in ("/v1/auth/signup", "/v1/auth/login"):
        item["event"] = [{"listen": "test", "script": {"type": "text/javascript", "exec": [
            "const body = pm.response.json();",
            "if (body.access_token) pm.collectionVariables.set('token', body.access_token);"]}}]
    return item


def main():
    spec = json.load(open(os.path.join(ROOT, "api", "openapi.json")))
    groups = {}
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            if method not in ("get", "post", "put", "patch", "delete"):
                continue
            tag = (op.get("tags") or ["default"])[0]
            groups.setdefault(tag, []).append(request_item(path, method, op, spec))
    collection = {
        "info": {"name": "PaySplit API", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
                 "description": "Automatic salary splitting API. Amounts are kobo; percent values are basis points."},
        "item": [{"name": tag, "item": items} for tag, items in groups.items()],
        "auth": {"type": "bearer", "bearer": [{"key": "token", "value": "{{token}}", "type": "string"}]},
        "variable": [
            {"key": "base_url", "value": "http://127.0.0.1:8000"},
            {"key": "token", "value": ""},
            {"key": "recipient_id", "value": ""},
            {"key": "rule_id", "value": ""},
            {"key": "income_id", "value": ""},
            {"key": "run_id", "value": ""},
            {"key": "account_number", "value": "0123456789"},
            {"key": "bank_code", "value": "058"},
        ],
    }
    out = os.path.join(ROOT, "docs", "PaySplit.postman_collection.json")
    with open(out, "w") as f:
        json.dump(collection, f, indent=2)
    print(f"wrote {os.path.relpath(out, ROOT)} ({sum(len(v) for v in groups.values())} requests)")


if __name__ == "__main__":
    main()
