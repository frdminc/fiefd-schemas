# fleet-apply-report v1

The outcome of one [`fleet-profile/v1`](../../fleet-profile/v1/README.md) apply. On Android, starting an activity reports success whatever the apply did, and a silent apply shows no toast. So the app writes this report, and the deploy tool or a fleet health probe reads it, for example with `adb shell cat`, to tell a failed apply from a good one.

v1 codifies the `last-apply.json` report that ShizukuTendCF and ShizukuPlus already write (operator ruling, 2026-12-13). Shizuku writes it to `<external files dir>/fleet/last-apply.json`.

## Writing the report

- Write it atomically: write a sibling temporary file, sync it, then rename it over the report, so a reader sees either the whole old report or the whole new one.
- A failure to write the report never changes the outcome of the apply.
- The report never contains profile contents, setting values or secrets.

## Parse

As for [`fleet-profile/v1`](../../fleet-profile/v1/README.md#1-parse): one strict UTF-8 JSON object of at most 65536 bytes, with no duplicate keys and with plain integer number tokens. Escaped slashes (`\/`), which `org.json` writes, are ordinary JSON.

## Fields

All ten fields are required, and no others are allowed. See [`schema.json`](schema.json).

| Field | Type | Meaning |
| --- | --- | --- |
| `schema` | `1` | Report format version |
| `ts` | integer ≥ 0 | When the apply finished, in Unix seconds |
| `success` | boolean | True only if the profile was read, valid, and every setting was applied |
| `applied` | integer 0–65536 | Settings applied |
| `skipped` | integer 0–65536 | Settings not applied; 1 when the whole profile was rejected |
| `errors` | array of at most 256 strings, each at most 512 code points | Short error descriptions |
| `message` | string, at most 1024 code points | One-line summary |
| `profile_sha256` | 64 lowercase hex digits, or `null` | SHA-256 of the profile bytes as read; `null` (never omitted) when they were never read |
| `source` | `"path"` or `"uri"` | How the profile was passed |
| `app_version` | 1–128 printable ASCII characters | The applying app's version name |

`errors` and `message` are free text for people, kept for compatibility. Tools MUST decide on `success`, never on this text. Producers MUST NOT echo profile values into it. No string contains a C0 control character or DEL. A later major version may replace the free text with closed error codes.

## Vectors

The vector format is the same as for [`fleet-profile/v1`](../../fleet-profile/v1/README.md#vectors), without app profiles: `error.layer` is `parse` or `schema`.
