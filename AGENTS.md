# AGENTS.md — frdminc/fiefd-schemas

`CLAUDE.md` is a symlink to this file. Human overview: [README.md](README.md).

Versioned JSON Schemas and golden test vectors for fiefd's cross-language wire formats. The scope was ruled in fiefd `docs/03` §3.3 and `docs/06` row 18.

## Rules

1. **Apache-2.0 only, no GPL code.** Never copy code from GPL repositories (for example `tendcf/tools/audit_log.py`). You may run a GPL implementation as a test oracle outside the repository, but do not commit it or code derived from it.
2. **Public only.** Do not commit real hostnames, home paths, keys, tokens or other secrets. Vectors use placeholder values such as `example-host`.
3. **Frozen after release.** `<name>/v<N>/` is frozen once `vN.0.0` is tagged. A breaking change goes in a new `v<N+1>/` directory.
4. **Vectors are golden.** Never regenerate a vector to match an implementation. Change a vector only in a reviewed PR that explains why the old one was wrong.
5. **Fail closed.** `$id` values are identifiers, not URLs. Tools resolve schemas only from local files, never over the network.
6. **CI hygiene.** Pin actions to 40-hex commit SHAs with `permissions: {}` at the top level, and install tools only from the hash-locked files under `.github/requirements/`.
7. **Review.** A schema or vector change needs a frontier or adversarial review before merge. Keep pull requests limited to collaborators until the fiefd contributor agreement ships.

## Check

`python3 -I tools/check_vectors.py`, using the dependencies in `.github/requirements/check.txt`; see README.md.
