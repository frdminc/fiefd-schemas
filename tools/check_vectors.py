#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Freedom Included / Daniel Joseph Barnhart Clark
# SPDX-License-Identifier: Apache-2.0
"""Check every schema and golden test vector in this repository, offline.

For each <name>/v<N>/schema.json:
  - the schema is a valid JSON Schema 2020-12 document whose $id is
    https://fiefd.com/schemas/<name>/v<N>/schema.json;
  - every vector under <name>/v<N>/vectors/valid/ passes every layer of the
    contract, and every vector under vectors/invalid/ fails at exactly the
    line and layer it declares.

Schemas resolve only from an in-memory registry of this repository's files.
Nothing is fetched over the network: an unresolved $id or $ref is an error.
Run with: python3 -I tools/check_vectors.py
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Callable

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
ID_PREFIX = "https://fiefd.com/schemas/"
HEX_RE = re.compile(r"^(?:[0-9a-f]{2})+$")
VECTOR_NAME_RE = re.compile(r"^[0-9]{3}-[a-z0-9]+(?:-[a-z0-9]+)*\.json$")
LAYERS = ("parse", "schema", "contract", "hash", "chain", "app")


class Reject(Exception):
    """A line was rejected by one layer of a wire contract."""

    def __init__(self, layer: str, detail: str) -> None:
        assert layer in LAYERS, layer
        super().__init__(f"{layer}: {detail}")
        self.layer = layer
        self.detail = detail


# ---------------------------------------------------------------------------
# Strict JSON (shared by every wire format and by the vector files themselves)
# ---------------------------------------------------------------------------

MAX_LINE_BYTES = 65536
MAX_DEPTH = 16


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise Reject("parse", f"duplicate object key {key!r}")
        out[key] = value
    return out


def _no_constants(token: str) -> Any:
    raise Reject("parse", f"non-finite number {token}")


MAX_SAFE_INT = 2**53 - 1
_INT_TOKEN_RE = re.compile(r"^(?:0|-?[1-9][0-9]{0,15})$")


def _int_token(token: str) -> int:
    # Checked on the token itself, before any conversion, so every language
    # rejects the same inputs: no -0, no leading zeros, at most 16 digits.
    if not _INT_TOKEN_RE.fullmatch(token):
        raise Reject("parse", f"integer token {token[:24]!r} is not allowed")
    value = int(token)
    if not -MAX_SAFE_INT <= value <= MAX_SAFE_INT:
        raise Reject("parse", f"integer {token} is outside +/-(2^53 - 1)")
    return value


def _no_fraction(token: str) -> Any:
    raise Reject("parse", f"number {token[:24]!r} has a fraction or exponent part")


def _nesting_depth(text: str) -> int:
    depth = deepest = 0
    in_string = escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "{[":
            depth += 1
            deepest = max(deepest, depth)
        elif ch in "}]":
            depth -= 1
    return deepest


def strict_parse_line(raw: bytes) -> dict[str, Any]:
    """Parse one wire line (bytes, without its LF) under the shared parse layer, or raise Reject."""
    return _strict_loads(raw, forbidden=((b"\x00", "NUL"), (b"\r", "CR"), (b"\n", "LF")))


def strict_parse_document(raw: bytes) -> dict[str, Any]:
    """Parse one whole JSON document (a file); CR and LF are ordinary whitespace here."""
    return _strict_loads(raw, forbidden=((b"\x00", "NUL"),))


def _strict_loads(raw: bytes, *, forbidden: tuple[tuple[bytes, str], ...]) -> dict[str, Any]:
    if len(raw) > MAX_LINE_BYTES:
        raise Reject("parse", f"input is {len(raw)} bytes, limit {MAX_LINE_BYTES}")
    if raw.startswith(b"\xef\xbb\xbf"):
        raise Reject("parse", "UTF-8 byte order mark")
    for byte, name in forbidden:
        if byte in raw:
            raise Reject("parse", f"input contains a {name} byte")
    try:
        line = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise Reject("parse", "input is not valid UTF-8") from exc
    if _nesting_depth(line) > MAX_DEPTH:
        raise Reject("parse", f"nesting deeper than {MAX_DEPTH}")
    try:
        obj = json.loads(
            line,
            object_pairs_hook=_no_duplicates,
            parse_constant=_no_constants,
            parse_int=_int_token,
            parse_float=_no_fraction,
        )
    except Reject:
        raise
    except (ValueError, RecursionError) as exc:
        raise Reject("parse", f"malformed JSON ({type(exc).__name__})") from exc
    if not isinstance(obj, dict):
        raise Reject("parse", "top level is not an object")
    return obj


def load_json_file(path: Path) -> Any:
    """Load a repository JSON file strictly (no duplicate keys, no NaN)."""
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constants)
    except Reject as exc:
        raise SystemExit(f"{path.relative_to(ROOT)}: {exc}") from exc


# ---------------------------------------------------------------------------
# RFC 8785 JSON Canonicalization Scheme, for the value types the ledger allows
# (objects, strings, integers, booleans). Written for this repository.
# ---------------------------------------------------------------------------

_JCS_SHORT_ESCAPES = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def _jcs_string(s: str) -> str:
    out = ['"']
    for ch in s:
        if ch in _JCS_SHORT_ESCAPES:
            out.append(_JCS_SHORT_ESCAPES[ch])
        elif ord(ch) < 0x20:
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def jcs(value: Any) -> bytes:
    """Serialize value with RFC 8785. Rejects types the ledger does not allow."""

    def emit(v: Any) -> str:
        if v is True:
            return "true"
        if v is False:
            return "false"
        if type(v) is int:
            if not -(2**53 - 1) <= v <= 2**53 - 1:
                raise ValueError("integer outside the I-JSON range")
            return str(v)
        if isinstance(v, str):
            return _jcs_string(v)
        if isinstance(v, dict):
            # RFC 8785 section 3.2.3: sort keys by their UTF-16 code units.
            keys = sorted(v, key=lambda k: k.encode("utf-16-be"))
            return "{" + ",".join(_jcs_string(k) + ":" + emit(v[k]) for k in keys) + "}"
        raise ValueError(f"type {type(v).__name__} is not allowed in a ledger record")

    return emit(value).encode("utf-8")


# ---------------------------------------------------------------------------
# append-ledger v1 contract, hash and chain layers (see append-ledger/v1/README.md)
# ---------------------------------------------------------------------------

GENESIS = "sha256:" + "0" * 64
FORBIDDEN_DATA_KEYS = frozenset(
    {
        "api_key", "cmdb", "cmdb_values", "command_output", "content", "contents",
        "env", "environment", "goal_file", "host_specific", "key_material", "message",
        "output", "passwd", "password", "private_key", "prompt", "raw_input", "reason",
        "reason_text", "secret", "secrets", "stderr", "stdout", "token", "typed_text", "vars",
    }
)
_TS_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})")


def _walk(value: Any, path: str, visit: Callable[[Any, str], None]) -> None:
    visit(value, path)
    if isinstance(value, dict):
        for key, child in value.items():
            visit(key, f"{path} key")
            _walk(child, f"{path}.{key}", visit)


def _check_string(s: str, where: str) -> None:
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in s):
        raise Reject("contract", f"{where}: lone surrogate")
    if unicodedata.normalize("NFC", s) != s:
        raise Reject("contract", f"{where}: string is not in Unicode NFC")


def ledger_contract(rec: dict[str, Any], raw: bytes) -> None:
    def visit(value: Any, where: str) -> None:
        if isinstance(value, str):
            _check_string(value, where)

    _walk(rec, "record", visit)
    m = _TS_RE.match(rec["ts"])
    assert m, "schema layer guarantees the ts shape"
    try:
        datetime.datetime(*(int(m.group(i)) for i in range(1, 7)))
    except ValueError as exc:
        raise Reject("contract", f"ts is not a real calendar date ({exc})") from exc

    def forbid(value: Any, where: str) -> None:
        if isinstance(value, dict):
            for key in value:
                if key.isascii() and key.lower() in FORBIDDEN_DATA_KEYS:
                    raise Reject("contract", f"{where}: forbidden data key {key!r}")

    _walk(rec["data"], "data", forbid)
    if raw != jcs(rec):
        raise Reject("contract", "line is not the RFC 8785 (JCS) serialization of the record")


def ledger_hash(rec: dict[str, Any]) -> str:
    unsigned = {k: v for k, v in rec.items() if k != "h"}
    return "sha256:" + hashlib.sha256(rec["prev"].encode("ascii") + jcs(unsigned)).hexdigest()


class AppendLedgerV1:
    """Layered evaluation of one append-ledger v1 stream."""

    vector_keys = {"description", "lines", "lines_hex", "canonical", "profiles"}

    def __init__(self) -> None:
        self.expect_seq = 1
        self.expect_prev = GENESIS
        self.host: str | None = None
        self.src: str | None = None

    def after_schema(self, rec: dict[str, Any], raw: bytes) -> None:
        ledger_contract(rec, raw)
        # Digests are schema-validated ASCII here; compare in constant time as README.md requires.
        if not hmac.compare_digest(rec["h"].encode("ascii"), ledger_hash(rec).encode("ascii")):
            raise Reject("hash", f"h does not match the record (seq {rec['seq']})")
        if rec["seq"] != self.expect_seq:
            raise Reject("chain", f"expected seq {self.expect_seq}, got {rec['seq']}")
        if not hmac.compare_digest(rec["prev"].encode("ascii"), self.expect_prev.encode("ascii")):
            raise Reject("chain", f"prev does not equal the previous record's h (seq {rec['seq']})")
        if self.host is not None and (rec["host"], rec["src"]) != (self.host, self.src):
            raise Reject("chain", "host or src changed within one stream")
        self.host, self.src = rec["host"], rec["src"]
        self.expect_seq += 1
        self.expect_prev = rec["h"]

    @classmethod
    def check(cls, vector: dict[str, Any], validator: Draft202012Validator, registry: Registry, valid: bool, where: str) -> list[str]:
        allowed = cls.vector_keys if valid else {"description", "lines", "lines_hex", "error"}
        if not set(vector) <= allowed:
            return [f"{where}: keys must be a subset of {sorted(allowed)}"]
        if ("lines" in vector) == ("lines_hex" in vector):
            return [f"{where}: give exactly one of 'lines' or 'lines_hex'"]
        given = vector.get("lines", vector.get("lines_hex"))
        if not isinstance(given, list) or not given or not all(isinstance(x, str) for x in given):
            return [f"{where}: 'lines' or 'lines_hex' must be a non-empty list of strings"]
        if "lines_hex" in vector and not all(HEX_RE.fullmatch(x) for x in given):
            return [f"{where}: 'lines_hex' entries must be lowercase hex byte pairs"]
        lines = [bytes.fromhex(x) for x in given] if "lines_hex" in vector else [x.encode("utf-8") for x in given]
        records, failure = evaluate(lines, validator, cls)
        if valid:
            if failure is not None:
                return [f"{where}: valid vector rejected at line {failure[0]}: {failure[1]}"]
            profiles = vector.get("profiles", [])
            if not isinstance(profiles, list) or not all(isinstance(p, str) for p in profiles):
                return [f"{where}: 'profiles' must be a list of strings"]
            return cls.check_valid_extras(vector, records, where)
        expected = vector.get("error")
        if not isinstance(expected, dict) or set(expected) != {"line", "layer"} or expected["layer"] not in LAYERS:
            return [f"{where}: 'error' must be {{\"line\": <index>, \"layer\": one of {list(LAYERS)}}}"]
        if failure is None:
            return [f"{where}: invalid vector was accepted"]
        line, rej = failure
        if (line, rej.layer) != (expected["line"], expected["layer"]):
            return [f"{where}: expected rejection at line {expected['line']} by {expected['layer']}, got line {line} by {rej}"]
        return []

    @staticmethod
    def check_valid_extras(vector: dict[str, Any], records: list[dict[str, Any]], where: str) -> list[str]:
        errors = []
        canonical = vector.get("canonical")
        if not isinstance(canonical, list) or len(canonical) != len(records):
            return [f"{where}: 'canonical' must list one string per line"]
        for i, (rec, expected) in enumerate(zip(records, canonical)):
            actual = jcs({k: v for k, v in rec.items() if k != "h"}).decode("utf-8")
            if actual != expected:
                errors.append(f"{where}: canonical[{i}] differs from the JCS of line {i} without h")
        return errors


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def evaluate(lines: list[bytes], validator: Draft202012Validator, rules_cls: type) -> tuple[list[dict[str, Any]], tuple[int, Reject] | None]:
    rules = rules_cls()
    records = []
    for i, line in enumerate(lines):
        try:
            rec = strict_parse_line(line)
            errs = sorted(validator.iter_errors(rec), key=lambda e: list(e.absolute_path))
            if errs:
                path = "/".join(str(p) for p in errs[0].absolute_path) or "(root)"
                raise Reject("schema", f"{path}: {errs[0].message[:200]}")
            rules.after_schema(rec, line)
        except Reject as rej:
            return records, (i, rej)
        records.append(rec)
    return records, None


def check_vector(path: Path, validator: Draft202012Validator, registry: Registry, rules_cls: type, valid: bool) -> list[str]:
    where = str(path.relative_to(ROOT))
    if not VECTOR_NAME_RE.fullmatch(path.name):
        return [f"{where}: file name must look like 001-short-name.json"]
    vector = load_json_file(path)
    if not isinstance(vector, dict) or "description" not in vector:
        return [f"{where}: a vector is an object with a description"]
    return rules_cls.check(vector, validator, registry, valid, where)


def _schema_errors(validator: Draft202012Validator, instance: Any) -> str | None:
    errs = sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))
    if not errs:
        return None
    path = "/".join(str(p) for p in errs[0].absolute_path) or "(root)"
    return f"{path}: {errs[0].message[:200]}"


def _same(a: Any, b: Any) -> bool:
    """Equal as JSON: unlike ==, true is not 1."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


class DocumentRules:
    """Schemas whose vectors are one whole JSON document: layers parse, schema, then app profiles."""

    apps: dict[str, str] = {}

    @classmethod
    def check(cls, vector: dict[str, Any], validator: Draft202012Validator, registry: Registry, valid: bool, where: str) -> list[str]:
        allowed = {"description", "document", "document_hex", "apps"} if valid else {"description", "document", "document_hex", "app", "error", "applier"}
        if not set(vector) <= allowed:
            return [f"{where}: keys must be a subset of {sorted(allowed)}"]
        if ("document" in vector) == ("document_hex" in vector):
            return [f"{where}: give exactly one of 'document' or 'document_hex'"]
        given = vector.get("document", vector.get("document_hex"))
        if not isinstance(given, str):
            return [f"{where}: 'document' or 'document_hex' must be a string"]
        if "document_hex" in vector and not HEX_RE.fullmatch(given):
            return [f"{where}: 'document_hex' must be lowercase hex byte pairs"]
        raw = bytes.fromhex(given) if "document_hex" in vector else given.encode("utf-8")
        names = vector.get("apps", []) if valid else ([vector["app"]] if "app" in vector else [])
        if not isinstance(names, list) or any(not isinstance(n, str) or n not in cls.apps for n in names):
            return [f"{where}: unknown app profile; known: {sorted(cls.apps)}"]
        app_validators = {n: Draft202012Validator({"$ref": cls.apps[n]}, registry=registry) for n in names}
        failure: Reject | None = None
        doc: Any = None
        try:
            doc = strict_parse_document(raw)
            problem = _schema_errors(validator, doc)
            if problem:
                raise Reject("schema", problem)
            for name, app_validator in app_validators.items():
                problem = _schema_errors(app_validator, doc)
                if problem:
                    raise Reject("app", f"{name}: {problem}")
        except Reject as rej:
            failure = rej
        if valid:
            if failure:
                return [f"{where}: valid vector rejected: {failure}"]
            settings = {k: v for k, v in doc.items() if not k.startswith("_")}
            clear = doc.get("_meta", {}).get("clear_existing", False)
            for name in names:
                outcome = cls.applier(doc, name, registry)
                if not _same(outcome, ("apply", settings, clear)):
                    return [f"{where}: the {name} applier model gives {outcome}, expected it to apply the document as written"]
            return []
        parsed = failure is None or failure.layer != "parse"
        problems = cls.check_applier(vector, doc if parsed else None, registry, where)
        if problems:
            return problems
        expected = vector.get("error")
        if not isinstance(expected, dict) or set(expected) != {"layer"} or expected["layer"] not in ("parse", "schema", "app"):
            return [f"{where}: 'error' must be {{\"layer\": \"parse\" | \"schema\" | \"app\"}}"]
        if (expected["layer"] == "app") != ("app" in vector):
            return [f"{where}: name the app profile with 'app' exactly when the layer is app"]
        if failure is None:
            return [f"{where}: invalid vector was accepted"]
        if failure.layer != expected["layer"]:
            return [f"{where}: expected rejection by {expected['layer']}, got {failure}"]
        return []


    @classmethod
    def applier(cls, doc: Any, app: str, registry: Registry) -> tuple:
        return ("reject", "no applier model")

    @classmethod
    def check_applier(cls, vector: dict[str, Any], doc: Any, registry: Registry, where: str) -> list[str]:
        """An invalid vector is rejected by every applier unless 'applier' says one applies a normalized result."""
        spec = vector.get("applier")
        if "applier" in vector:
            if not isinstance(spec, dict) or not isinstance(spec.get("app"), str) or spec["app"] not in cls.apps or spec.get("result") != "apply":
                return [f"{where}: 'applier' must be {{\"app\": <known app>, \"result\": \"apply\", \"settings\": {{...}}, \"clear_existing\": <bool>}}"]
            if set(spec) != {"app", "result", "settings", "clear_existing"}:
                return [f"{where}: 'applier' gives exactly app, result, settings and clear_existing"]
        for app in cls.apps:
            outcome = cls.applier(doc, app, registry) if doc is not None else ("reject", "parse")
            if spec is not None and spec["app"] == app:
                if not _same(outcome, ("apply", spec["settings"], spec["clear_existing"])):
                    return [f"{where}: the {app} applier model gives {outcome}, expected {spec}"]
            elif outcome[0] != "reject":
                return [f"{where}: the {app} applier model applies {outcome[1:]}, but this vector expects rejection"]
        return []


# The documented legacy spellings a Shizuku applier normalizes (fleet-profile/v1/README.md), and no others.
_SHIZUKU_MODE: dict[Any, str] = {"unknown": "unknown", "none": "unknown", "root": "root", "adb": "adb", -1: "unknown", 0: "root", 1: "adb"}
_SHIZUKU_UPDATE: dict[Any, str] = {"off": "off", "stable": "stable", "beta": "dev", "dev": "dev", 0: "off", 1: "stable", 2: "dev"}
_DIGITS_RE = re.compile(r"^[0-9]{1,5}$")


def _normalize_shizuku(settings: dict[str, Any]) -> dict[str, Any]:
    out = dict(settings)
    for key, table in (("mode", _SHIZUKU_MODE), ("update_mode", _SHIZUKU_UPDATE)):
        value = out.get(key)
        if isinstance(value, str) and value.isascii():
            value = value.lower()
        elif not isinstance(value, int) or isinstance(value, bool):
            continue  # Only strings and non-boolean integers have legacy spellings.
        if value in table:
            out[key] = table[value]
    port = out.get("tcp_port")
    if isinstance(port, str) and _DIGITS_RE.fullmatch(port):
        out["tcp_port"] = int(port)
    return out


class FleetProfileV1(DocumentRules):
    apps = {"shizuku": "https://fiefd.com/schemas/fleet-profile/v1/schema.json#shizuku"}
    normalizers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {"shizuku": _normalize_shizuku}

    @classmethod
    def applier(cls, doc: Any, app: str, registry: Registry) -> tuple:
        """Reference model of the applier procedure in fleet-profile/v1/README.md, steps 2 to 5."""
        if "_meta" in doc and not isinstance(doc["_meta"], dict):
            return ("reject", "_meta is not an object")
        clear = doc.get("_meta", {}).get("clear_existing", False)
        if not isinstance(clear, bool):
            return ("reject", "clear_existing is not a boolean")
        settings = cls.normalizers[app]({k: v for k, v in doc.items() if not k.startswith("_")})
        problem = _schema_errors(Draft202012Validator({"$ref": cls.apps[app]}, registry=registry), settings)
        if problem:
            return ("reject", problem)
        return ("apply", settings, clear)


class FleetApplyReportV1(DocumentRules):
    apps: dict[str, str] = {}


RULES: dict[str, type] = {
    "append-ledger/v1": AppendLedgerV1,
    "fleet-profile/v1": FleetProfileV1,
    "fleet-apply-report/v1": FleetApplyReportV1,
}


def main() -> int:
    schema_paths = sorted(ROOT.glob("*/v*/schema.json"))
    if not schema_paths:
        print("ERROR: no schemas found", file=sys.stderr)
        return 1
    schemas = {}
    for path in schema_paths:
        schemas[path] = load_json_file(path)
    registry = Registry().with_resources(
        (doc.get("$id", ""), Resource.from_contents(doc, default_specification=DRAFT202012)) for doc in schemas.values()
    )
    errors: list[str] = []
    checked = 0
    for path, schema in schemas.items():
        rel = path.relative_to(ROOT)
        key = f"{rel.parts[0]}/{rel.parts[1]}"
        if schema.get("$schema") != SCHEMA_DIALECT:
            errors.append(f"{rel}: $schema must be {SCHEMA_DIALECT}")
        if schema.get("$id") != f"{ID_PREFIX}{key}/schema.json":
            errors.append(f"{rel}: $id must be {ID_PREFIX}{key}/schema.json")
        Draft202012Validator.check_schema(schema)
        rules_cls = RULES.get(key)
        if rules_cls is None:
            errors.append(f"{rel}: no contract rules registered in tools/check_vectors.py for {key}")
            continue
        validator = Draft202012Validator(schema, registry=registry)
        for kind in ("valid", "invalid"):
            vectors = sorted((path.parent / "vectors" / kind).glob("*"))
            if not vectors:
                errors.append(f"{rel.parent}/vectors/{kind}/ has no vectors")
            for vpath in vectors:
                errors.extend(check_vector(vpath, validator, registry, rules_cls, valid=(kind == "valid")))
                checked += 1
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    if errors:
        return 1
    print(f"OK: {len(schemas)} schema(s), {checked} vector(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
