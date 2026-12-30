# fiefd-schemas

Versioned JSON Schemas and golden test vectors for the wire formats that [fiefd](https://github.com/frdminc/fiefd) projects share across languages. Implementations in Python, Rust, Kotlin and other languages each test against the same files, so they agree without depending on one another's code.

Licensed under [Apache-2.0](LICENSE), so permissive and copyleft projects alike can vendor the files. The repository holds no GPL code. Its scope was ruled in fiefd [`docs/03` §3.3](https://github.com/frdminc/fiefd/blob/main/docs/03-deduplication-and-shared-submodules.md) and [`docs/06` row 18](https://github.com/frdminc/fiefd/blob/main/docs/06-frontier-consults-and-open-questions.md).

## Contents

| Schema | Status | What it is |
| --- | --- | --- |
| [`append-ledger/v1`](append-ledger/v1/README.md) | draft (frozen at `v1.0.0`) | Tamper-evident hash-chained audit records (JSON Lines, SHA-256 over RFC 8785 JCS) |
| [`fleet-profile/v1`](fleet-profile/v1/README.md) | draft (frozen at `v1.0.0`) | Android fleet tool settings profiles (`APPLY_FLEET_PROFILE`): generic document plus per-app profiles, Shizuku first |
| [`fleet-apply-report/v1`](fleet-apply-report/v1/README.md) | draft (frozen at `v1.0.0`) | The outcome report an app writes after applying a fleet profile (`last-apply.json`) |

SecretSpec manifests are not defined here. Consumers vendor upstream's published `secretspec.schema.json` and pin it by SHA-256.

## Layout

```text
<name>/v<N>/schema.json            JSON Schema 2020-12, $id https://fiefd.com/schemas/<name>/v<N>/schema.json
<name>/v<N>/README.md              normative contract, including the rules JSON Schema cannot express
<name>/v<N>/vectors/valid/*.json   inputs every implementation must accept
<name>/v<N>/vectors/invalid/*.json inputs every implementation must reject
tools/check_vectors.py             checks every schema and vector, offline
```

## Versioning

`v<N>` semantics freeze at the first `vN.0.0` tag. After that, a breaking change means a new `v<N+1>/` directory, never an edit. Until then the schemas are drafts and may change.

The current release is the [`v0.1.0` pre-release](https://github.com/frdminc/fiefd-schemas/releases/tag/v0.1.0) (published 2026-12-12 ET, commit `dbea78e`, with a `SHA256SUMS` asset); the schemas stay drafts until `v1.0.0`.

Releases are `vX.Y.Z` tags, protected by a tag ruleset that blocks deletion and updates. Each release lists a `SHA256SUMS` file as a convenience. Repository admins can bypass a ruleset, and `SHA256SUMS` is unsigned, so neither is a trust anchor: the consumer's lock file is.

## Using these files

Vendor, do not depend. Copy the files you need into your repository: for example `tests/fixtures/` in Rust, `src/test/resources/` in Kotlin, or a vendored directory in Python. Next to them, commit a `fiefd-schemas.lock` that records where they came from:

```json
{
  "repo": "https://github.com/frdminc/fiefd-schemas",
  "tag": "v0.1.0",
  "commit": "<40-hex commit the tag pointed to when you vendored>",
  "files": {
    "append-ledger/v1/schema.json": "sha256:<64 lowercase hex>"
  }
}
```

`v0.1.0` is the current pre-release tag; `v1.0.0` is illustrative and should be used only once that release exists.

Then:

1. Run a CI drift check that recomputes the SHA-256 of every vendored file and fails if any file is missing, extra or different.
2. Load schemas only from the vendored copies, into an offline registry with remote retrieval disabled. `$id` values are identifiers, not URLs to fetch, and `fiefd.com` does not serve them. An unresolved `$id` or `$ref` must fail closed.
3. Run every valid and invalid vector in your test suite.
4. Update deliberately, in one reviewed change: bump the tag and commit, re-vendor, and update the lock. While making and reviewing that change (not at build time), check against upstream that the tag resolves to the recorded commit, and that each vendored file's SHA-256 equals that of `git show <commit>:<path>`. To resolve the tag, run `git ls-remote https://github.com/frdminc/fiefd-schemas refs/tags/vX.Y.Z 'refs/tags/vX.Y.Z^{}'`. Fail if the output is empty. If a `^{}` (peeled) line is present, the tag is annotated and that line holds the commit; otherwise the plain tag line does. The drift check only compares local files with local digests, so it cannot catch a lock that records new digests without the matching commit.

Do not use git submodules or package dependencies for these files.

## Development

```sh
python3 -m venv .venv
.venv/bin/pip install --require-hashes --only-binary :all: -r .github/requirements/check.txt
.venv/bin/python -I tools/check_vectors.py
```

CI also runs `reuse lint` and `zizmor`. Every tool is installed from a hash-locked requirements file, and every action is pinned to a full commit SHA.

## Contributing

Pull requests are limited to collaborators until fiefd's contributor agreement is in place. Report security issues privately through GitHub's private vulnerability reporting; see [SECURITY.md](SECURITY.md).
