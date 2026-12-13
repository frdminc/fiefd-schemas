# fleet-apply-report v1

The outcome of one [`fleet-profile/v1`](../../fleet-profile/v1/README.md) apply. On Android, starting an activity reports success whatever the apply did, and a silent apply shows no toast. So the app writes this report, and the deploy tool or a fleet health probe reads it, for example with `adb shell cat`, to tell a failed apply from a good one.

v1 codifies the `last-apply.json` report that ShizukuTendCF and ShizukuPlus already write (operator ruling, 2026-12-13). Shizuku writes it to `fleet/last-apply.json` under its app-specific external files directory (`getExternalFilesDir(null)`) on Android 11 (API 30) and later, and under its internal files directory (`getFilesDir()`) on Android 10 (API 29) and earlier. A reader MUST look in the right one for the device's API level.

## Writing the report

- Write it atomically: write a sibling temporary file, sync it, then rename it over the report, so a reader sees either the whole old report or the whole new one.
- A failure to write the report never changes the outcome of the apply.
- Every bound in [Fields](#fields) is a producer requirement. A producer MUST replace text that would exceed one with a fixed string, or truncate it at a code point boundary, rather than write an invalid report.
- The report never contains profile contents, setting values or secrets.

## Reading the report

A report only describes the last apply whose report was written. If a later apply could not write its report, the file still holds the earlier outcome, which may be a success for the same bytes in the same second. Matching `ts` against the host's clock and `profile_sha256` against the bytes sent cannot tell those two attempts apart. So a reader that sent a profile MUST have independent evidence that the report is new before it trusts `success`:

1. **Serialize.** Send at most one profile to an app at a time, and send nothing else to it until this procedure ends.
2. **Before sending**, read the device's own clock in Unix seconds, *T0* (for example `adb shell date +%s`), and read the current report, if any. If that report's `ts` is *T0* or later, wait until the device clock passes it and read *T0* again.
3. **After sending**, accept a report only if it is valid, its `ts` is *T0* or later, and its `profile_sha256` equals the SHA-256 of the bytes sent. Every earlier report has a `ts` before *T0*, so it cannot pass.

If the reader cannot follow these steps (for example it cannot read the device clock, or another sender may be active), or no accepted report appears, it MUST treat the outcome as unknown, not as success. A device clock that steps backward during the procedure can defeat step 3; a reader that sees the device clock go backward MUST also treat the outcome as unknown.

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

Producers MUST NOT copy diagnostic text they do not control (exception messages, file paths, URIs) into `errors` or `message` unchecked. They MUST replace any such text that contains a control character or would break a bound with a fixed string, and MUST check the bounds on the final document, including the 65536-byte limit on its encoded size.

**Known gap:** ShizukuPlus (`feat/tendcf-integration-20261129` at `33bd852`) does not yet do this. Exception text reaches the report unchecked in three places: a setter failure is recorded as `"<key>: <message>"` in `errors`; `FleetProfileActivity.handleIntent` copies any other exception's message into both `errors` and `message`; and a refused path puts the allowed directories into `message`. An exception message may be long or contain a line feed, either of which makes the report invalid. It conforms once it replaces unsafe diagnostics and checks the encoded size.

## Vectors

The vector format is the same as for [`fleet-profile/v1`](../../fleet-profile/v1/README.md#vectors), without app profiles: `error.layer` is `parse` or `schema`.
