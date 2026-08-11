# Security Policy

## Supported version

Security fixes are currently provided for the latest code on the v0.1 development line.

## Reporting a vulnerability

Do not include vulnerability details, credentials, private repository data, or exploit material in
a public issue. Use the repository host's private security-reporting mechanism or contact the
maintainers privately through the repository's documented maintainer channel.

Include a concise description, affected version, reproduction steps using non-sensitive fixtures,
impact, and any suggested mitigation. Maintainers will acknowledge and triage reports through the
same private channel. Disclosure timing should be coordinated after a fix is available.

## v0.1 security boundary

RegLane parses plain configuration data and inspects local Git state. It does not execute commands
from configuration, run selected checks, make network calls, contact Git remotes, collect telemetry,
or persist repository contents. Product output must not expose absolute paths, environment values,
raw exceptions, or raw Git diagnostics.

