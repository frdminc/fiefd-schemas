# fleet-profile v1

A fleet profile is one JSON file that an Android fleet tool applies to its own settings, for example when the deploy host sends it an `APPLY_FLEET_PROFILE` intent. The app reports the outcome in a [`fleet-apply-report/v1`](../../fleet-apply-report/v1/README.md) file.

v1 codifies the format that ShizukuTendCF and ShizukuPlus already use (operator ruling, 2026-12-13). [`schema.json`](schema.json) has two parts:

- **The root schema** describes the generic document that every app shares.
- **App profiles** in `$defs` fix each app's setting keys. The first is `#shizuku`. Reference it as `https://fiefd.com/schemas/fleet-profile/v1/schema.json#shizuku`. A profile does not name its app; the deploy tool picks the app profile from the app it is sending the profile to.

A document is valid only if it passes every layer in order: parse, schema, then the app profile.

## 1. Parse

The file is one UTF-8 JSON text ([RFC 8259](https://www.rfc-editor.org/rfc/rfc8259)) of at most 65536 bytes. CR, LF, tab and space are ordinary whitespace. The parser rejects:

- a UTF-8 byte order mark, any NUL byte, and invalid UTF-8;
- extensions that lenient parsers accept: comments, trailing commas, single quotes, unquoted keys, `NaN` and `Infinity`;
- duplicate object keys;
- nesting deeper than 16 levels;
- a top level that is not an object;
- any number token that is not a plain integer: it must match `0|-?[1-9][0-9]{0,15}` and lie within ±(2^53 - 1). Check the token text before converting it.

## 2. Schema (generic document)

- Keys are `_meta` or a setting key matching `^[a-z][a-z0-9_]{0,63}$`. Other keys starting with `_` are reserved: producers MUST NOT write them, and appliers MUST ignore them.
- `_meta` is optional and closed:

  | Field | Type | Meaning |
  | --- | --- | --- |
  | `name` | string, at most 256 code points | Informational |
  | `description` | string, at most 1024 code points | Informational |
  | `version` | integer ≥ 1 | Informational: the profile's own revision |
  | `clear_existing` | boolean, default `false` | If true, reset every setting the app's profile can set to its default, then apply the profile's settings |

  Appliers may ignore the values of the informational fields, but producers MUST write them with these types.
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

The applier also accepts legacy spellings that producers MUST NOT write: `mode` in any letter case, `"none"`, or the integers -1, 0 and 1; `update_mode` in any letter case, `"beta"` (meaning `"dev"`), or the integers 0, 1 and 2; and `tcp_port` as a numeric string. None of these appear in the vectors.

## Applying a profile

An applier MUST check the whole document against all three layers before it changes any setting. If any check fails, it MUST reject the whole profile, change nothing, and say so in its report. Runtime failures that occur after validation are reported per setting.

**Known gap:** today's Shizuku applier parses with Android's `org.json`, which is lenient. It accepts comments, trailing commas and other extensions, so it probably accepts some parse-layer vectors that it should reject. It conforms once it rejects every invalid vector, for example by checking the bytes with a strict parser first. The ShizukuPlus JVM test that runs these vectors (fiefd `docs/03` §3.3) is the cross-check.

## Vectors

Each file in `vectors/valid/` and `vectors/invalid/` is a JSON object:

- `description`: what the vector tests;
- `document`: the whole file as a JSON string, or `document_hex` (lowercase hex of the raw bytes) for files that are not valid UTF-8;
- `apps` (valid only, optional): app profiles the document also conforms to. An applier for a listed app MUST accept and apply it;
- `error` (invalid only): `{"layer": "parse" | "schema" | "app"}`, the first layer that fails;
- `app` (invalid only, required when the layer is `app`): the app profile that rejects it.

Every validator MUST reject every invalid vector at the stated layer. An applier MUST reject every parse and schema vector, and every app vector for its own app, without changing any setting. [`tools/check_vectors.py`](../../tools/check_vectors.py) checks them all.
