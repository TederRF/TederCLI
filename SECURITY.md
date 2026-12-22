# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | Yes |
| < 0.1.0 | No |

## Reporting a vulnerability

Use GitHub's private **Report a vulnerability** feature on
[TederRF/TederCLI](https://github.com/TederRF/TederCLI/security/advisories/new). Do not open
a public issue. Expect an acknowledgement within 7 days.

Please include the affected version, platform, reproduction steps and impact. Do not attach
proprietary antenna designs, Ansys projects or credentials.

## Security model

- No telemetry and no outbound network calls from the CLI/GUI.
- Project files, images and SVGs are untrusted input. YAML uses a safe loader, schemas are
  validated, and SVGs with `DOCTYPE`/`ENTITY` declarations, scripts or external references
  are rejected.
- No `shell=True` for project-derived values. Process arguments are arrays; executable paths
  are resolved explicitly.
- Run directories are confined to the configured runs root. `..` and absolute run ids are
  rejected with `PATH_ESCAPE`.
- Process cleanup only targets AEDT sessions the tool can identify as its own. A session
  opened by the user is never stopped.
- The MCP server speaks stdio only and opens no network port. For remote use, run it over
  SSH with key authentication and a restricted account.
- Secrets and full environment dumps must not appear in logs, manifests or reports.

## Release security

No signed PyPI release has been published yet. The release workflow is designed to use PyPI
trusted publishing (OIDC), Sigstore signatures, an SBOM and GitHub artifact attestations once
configured on the repository; verify release artifacts before installing in controlled
environments.

> **Local gRPC note:** On Ansys Electronics Desktop 2024 R1, PyAEDT connects over local gRPC
> with `grpc_secure_mode=False`. Avoid running untrusted processes as the same user on shared
> Windows hosts while AEDT is active.
