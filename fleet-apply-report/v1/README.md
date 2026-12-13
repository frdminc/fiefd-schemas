# fleet-apply-report v1

The outcome of one [`fleet-profile/v1`](../../fleet-profile/v1/README.md) apply. On Android, starting an activity reports success whatever the apply did, and a silent apply shows no toast. So the app writes this report, and the deploy tool or a fleet health probe reads it, for example with `adb shell cat`, to tell a failed apply from a good one.

v1 codifies the `last-apply.json` report that ShizukuTendCF and ShizukuPlus already write (operator ruling, 2026-12-13). Shizuku writes it to `fleet/last-apply.json` under its app-specific external files directory (`getExternalFilesDir(null)`) on Android 11 (API 30) and later, and under its internal files directory (`getFilesDir()`) on Android 10 (API 29) and earlier. A reader MUST look in the right one for the device's API level.

## Writing the report

- Write it atomically: write a sibling temporary file, sync it, then rename it over the report, so a reader sees either the whole old report or the whole new one.
- A failure to write the report never changes the outcome of the apply.
- Every bound in [Fields](#fields) is a producer requirement. A producer MUST truncate or replace text that would exceed one, rather than write an invalid report.
- The report never contains profile contents, setting values or secrets.

## Reading the report

A report only describes the last apply whose report was written. If a later apply could not write its report, the file still holds the earlier outcome, which may be a success. So a reader that sent a profile MUST check that the report is fresh before trusting `success`:

- `ts` is not earlier than the time it sent the profile, allowing for clock skew between hosts; and
- `profile_sha256` equals the SHA-256 of the bytes it sent.

If either check fails, or the report is missing or invalid, the reader MUST treat the outcome as unknown, not as success.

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
| `skipped` | integer 0–65536 | Settings not applied: 1 when the profile was rejected by the `_meta` or setting checks, the number of failed settings after a partial apply, and 0 when the profile was never parsed (too large, unreadable or not JSON) |
| `errors` | array of at most 256 strings, each at most 512 code points | Short error descriptions |
| `message` | string, at most 1024 code points | One-line summary |
| `profile_sha256` | 64 lowercase hex digits, or `null` | SHA-256 of the complete profile bytes as read, even if they then failed to parse; `null` (never omitted) when no complete profile digest is available, for example when the file was too large or could not be read |
| `source` | `"path"` or `"uri"` | How the profile was passed |
| `app_version` | 1–128 printable ASCII characters | The applying app's version name |

`errors` and `message` are free text for people, kept for compatibility. Tools MUST decide on `success`, never on this text. Producers MUST NOT echo profile values into it. No string contains a C0 control character or DEL. A later major version may replace the free text with closed error codes.

**Known gap:** ShizukuPlus (`feat/tendcf-integration-20261129` at `33bd852`) writes a setter's exception message into `errors` as `"<key>: <message>"` without bounding its length, so a long exception message could make a report invalid. It conforms once it truncates that text. Its other errors and messages are fixed strings.

## Vectors

The vector format is the same as for [`fleet-profile/v1`](../../fleet-profile/v1/README.md#vectors), without app profiles: `error.layer` is `parse` or `schema`.
