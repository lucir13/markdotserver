# Security policy

## Supported versions

| Version | Supported |
|---|---|
| 0.2.x | Yes |

Only the current release receives fixes.

## Reporting a vulnerability

Please do not open a public issue for security problems.

Use GitHub's private reporting form: **Security** tab → **Report a vulnerability**
(<https://github.com/lucir13/markdotserver/security/advisories/new>). Include the
affected version or commit, a minimal reproduction, the impact you observed and any
suggested fix.

You can expect an acknowledgement within 7 days and a status update within 30 days.
Fixes are released as a patch version and credited in the advisory unless you prefer
to stay anonymous. There is no bug bounty.

## Threat model

markdotserver is a single-user, read-only viewer for documentation you already trust.
It has no authentication, no TLS and no per-user isolation. The trust boundary is the
documentation root: files inside it are content, files outside it must never be
reachable, and nothing in it may ever be written.

Run it on `127.0.0.1` (the default) and reach it over SSH port forwarding. Do not
expose it to an untrusted network, even behind a reverse proxy, without adding
authentication first.

## In scope

- Reading or listing anything outside the configured root through `..`, encoded
  separators, absolute paths, null bytes or symlinks.
- Creating, modifying or deleting files in the documentation root.
- Script execution in the browser from Markdown, raw HTML, link targets, DOT sources
  or SVG files.
- Command injection through the Graphviz invocation.
- Bypassing the file-kind allowlist, reading limits or render timeout.
- A server error that leaks absolute paths or tracebacks to the client.

## Out of scope

- Vulnerabilities in Graphviz, the OS `dot` binary or the packages declared in
  `pyproject.toml`; report those upstream.
- Denial of service from a documentation tree you control, beyond the documented
  limits.
- Missing authentication, HTTPS or rate limiting as such; these are documented
  limitations.
- Issues that require the server to be publicly exposed in the first place.

## Hardening checklist

- Bind to `127.0.0.1` and use SSH forwarding.
- Keep `dot` and the Python dependencies up to date.
- Serve only documentation you would be comfortable publishing.
- Use a low-privilege account or container for less-trusted content.

See [docs/security.md](docs/security.md) for the implemented controls and
[docs/limitations.md](docs/limitations.md) for known constraints.
