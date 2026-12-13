# fleet-profile v1

A fleet profile is one JSON file that an Android fleet tool applies to its own settings, for example when the deploy host sends it an `APPLY_FLEET_PROFILE` intent. The app reports the outcome in a [`fleet-apply-report/v1`](../../fleet-apply-report/v1/README.md) file.

v1 codifies the format that ShizukuTendCF and ShizukuPlus already use (operator ruling, 2026-12-13). [`schema.json`](schema.json) has two parts:

- **The root schema** describes the generic document that every app shares.
- **App profiles** in `$defs` fix each app's setting keys. The first is `#shizuku`. Reference it as `https://fiefd.com/schemas/fleet-profile/v1/schema.json#shizuku`. A profile does not name its app; the deploy tool picks the app profile from the app it is sending the profile to.

A document is valid only if it passes every layer in order: parse, schema, then the app profile. Validity is a rule for **producers**: whatever writes a profile MUST write a valid one. An **applier** (the app reading a profile) follows the procedure in [Applying a profile](#applying-a-profile), which accepts a few documented departures from the canonical form and rejects everything else.

## 1. Parse

The file is one UTF-8 JSON text ([RFC 8259](https://www.rfc-editor.org/rfc/rfc8259)) of at most 65536 bytes. CR, LF, tab and space are ordinary whitespace. The parser rejects:

- a UTF-8 byte order mark, any NUL byte, and invalid UTF-8;
- extensions that lenient parsers accept: comments, trailing commas, single quotes, unquoted keys, `NaN` and `Infinity`;
- duplicate object keys;
- nesting deeper than 16 levels;
- a top level that is not an object;
- any number token that is not a plain integer: it must match `0|-?[1-9][0-9]{0,15}` and lie within ±(2^53 - 1). Check the token text before converting it.

## 2. Schema (generic document)

- Keys are `_meta` or a setting key matching `^[a-z][a-z0-9_]{0,63}$`. Other keys starting with `_` are reserved: producers MUST NOT write them, so a document containing one is invalid. Appliers drop them (procedure step 3).
- `_meta` is optional and closed:

  | Field | Type | Meaning |
  | --- | --- | --- |
  | `name` | string, at most 256 code points | Informational |
  | `description` | string, at most 1024 code points | Informational |
  | `version` | integer ≥ 1 | Informational: the profile's own revision |
  | `clear_existing` | boolean, default `false` | If true, reset every setting the app's profile can set to its default, then apply the profile's settings |

  Producers MUST write the fields with these types and no others. Appliers check only that `_meta` is an object and that `clear_existing`, if present, is a boolean (procedure step 2).
- Setting values are booleans, integers or strings of at most 256 code points. Objects, arrays, `null` and fractions are not allowed. To leave a setting unchanged, omit it.
- No string contains a C0 control character or DEL.

`_meta.profile_user` and a `result_path` setting are not part of v1 (operator ruling, 2026-12-13). They may be added before `v1.0.0` if an implementation defines them.

## 3. App profile: Shizuku (`#shizuku`)

The Shizuku manager (ShizukuPlus, and ShizukuTendCF before it) accepts exactly these keys besides `_meta`:

| Key | Canonical value | Meaning |
| --- | --- | --- |
| `mode` | `"unknown"`, `"root"` or `"adb"` | How Shizuku starts |
| `start_on_boot` | boolean | Start Shizuku when the device boots |
| `watchdog` | boolean | Restart Shizuku if it stops |
| `tcp_mode` | boolean | Keep ADB listening on TCP |
| `tcp_port` | integer 1–65535 | ADB TCP port |
| `auto_disable_usb_debugging` | boolean | Turn USB debugging off when Shizuku stops |
| `legacy_pairing` | boolean | Enter the wireless pairing code in a dialog instead of a notification |
| `update_mode` | `"off"`, `"stable"` or `"dev"` | Self-update: off, or on with that channel |

With `clear_existing`, Shizuku resets these keys only: never its auth token or other hardening settings.

### Legacy spellings

Older Shizuku forks wrote some values differently. Producers MUST NOT write these spellings, so a document containing one fails the app layer. A Shizuku applier MUST normalize exactly these, before it validates (procedure step 4), and no others:

| Key | Legacy spelling | Normalized value |
| --- | --- | --- |
| `mode` | a canonical value in another ASCII letter case, e.g. `"ADB"` | that value |
| `mode` | `"none"`, in any ASCII letter case | `"unknown"` |
| `mode` | the integer -1, 0 or 1 | `"unknown"`, `"root"` or `"adb"` |
| `update_mode` | a canonical value in another ASCII letter case | that value |
| `update_mode` | `"beta"`, in any ASCII letter case | `"dev"` |
| `update_mode` | the integer 0, 1 or 2 | `"off"`, `"stable"` or `"dev"` |
| `tcp_port` | a string of 1–5 ASCII digits, e.g. `"5555"` | that integer, which must then lie in 1–65535 |

Invalid vectors 208–212 cover these spellings, and 213 shows one that is not normalized.

## Applying a profile

An applier for app *A* runs these steps in order. If a step rejects, the applier MUST change no setting and MUST write a report saying the profile was rejected.

1. **Parse.** Apply every rule in section 1. Reject on any failure.
2. **Check `_meta`.** If `_meta` is present, it must be an object, and its `clear_existing`, if present, must be a boolean. Otherwise reject. Ignore every other `_meta` member, including `name`, `description`, `version` and members v1 does not define.
3. **Drop reserved keys.** Remove every other key that starts with `_`.
4. **Normalize.** Rewrite the legacy spellings that *A*'s app profile documents (for Shizuku, the table above). Change nothing else.
5. **Validate.** Check the remaining settings against *A*'s app profile, which includes the root schema's rules for setting keys and values. Reject the whole profile if any setting fails.
6. **Apply.** If `clear_existing` is true, reset every setting *A*'s app profile can set to its default. Then apply each setting. A failure at this step is reported per setting; settings already applied stay applied.

So an applier MUST apply every valid document, and it also applies some documents that are invalid for a producer: those whose only faults are informational `_meta` members, reserved keys or documented legacy spellings. Each such vector says what the applier applies (see [Vectors](#vectors)). [`tools/check_vectors.py`](../../tools/check_vectors.py) holds a reference model of steps 2–5 and checks every vector against it.

### Implementations

- **ShizukuPlus** (`frdminc/ShizukuPlus`, branch `feat/tendcf-integration-20261129` at `33bd852`, `FleetProfileApplier.kt`) is the reference applier. It follows steps 2–6, with these known gaps against steps 1 and 4:
  - It parses with Android's `org.json`, which is lenient, so it may accept some parse-layer vectors (for example comments or single-quoted strings). Which ones has not been measured. It also keeps the last value of a duplicate key (`JSONObject.put` replaces the earlier one), so it applies vector 004 as `mode` `"root"`. The strict duplicate-key rule in section 1 stands.
  - It normalizes more than step 4 allows: it trims whitespace around a `tcp_port` string and accepts a leading `+` (vector 213), and its letter-case folding is Unicode, not ASCII.

  It conforms once it checks the bytes with a strict parser first and narrows its normalization. A ShizukuPlus JVM test that runs these vectors (fiefd `docs/03` §3.3) is planned; until it runs, no conformance claim is made for any Android build.
- **ShizukuTendCF** (`master`), the predecessor, does not conform. It applies settings one at a time instead of validating first, so an invalid setting can leave earlier settings applied (vector 201). It also coerces values with `org.json` `getBoolean`, so it accepts the string `"true"` for a boolean (vector 202).

## Vectors

Each file in `vectors/valid/` and `vectors/invalid/` is a JSON object:

- `description`: what the vector tests;
- `document`: the whole file as a JSON string, or `document_hex` (lowercase hex of the raw bytes) for files that are not valid UTF-8;
- `apps` (valid only, optional): app profiles the document also conforms to. An applier for a listed app MUST accept and apply it;
- `error` (invalid only): `{"layer": "parse" | "schema" | "app"}`, the first layer that fails;
- `app` (invalid only, required when the layer is `app`): the app profile that rejects it;
- `applier` (invalid only, optional): `{"app": <name>, "result": "apply", "settings": {...}, "clear_existing": <bool>}`, when that app's applier applies the document anyway. `settings` is the result of steps 2–4: what the applier applies.

Every validator MUST reject every invalid vector at the stated layer. An applier MUST apply each valid vector that lists its app, as written. For each invalid vector, an applier MUST apply exactly the stated `settings` if the vector has an `applier` entry for its app, and otherwise MUST reject it without changing any setting. [`tools/check_vectors.py`](../../tools/check_vectors.py) checks them all.
