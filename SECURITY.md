# Security policy

OmniMemory stores private photos, recordings, and personal text. Please report
vulnerabilities privately through GitHub's **Report a vulnerability**
(Security Advisories) on this repository. Do not open a public issue. Include
the affected version or commit, the steps to reproduce, and the impact you
observed. Expect an acknowledgement within a week.

Never attach real household data, databases, tokens, or `.env` files to a
report; synthetic reproductions are enough.

## Supported versions

Security fixes target the latest release branch and `develop`.

## Dependency updates

Dependencies are pinned through `uv.lock` and `package-lock.json`, and the home
runtime pins container images. Update them in dedicated pull requests that run
the full test suite.

See [the threat model](docs/threat-model.md) for what OmniMemory defends
against and what it does not.
