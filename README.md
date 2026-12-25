# Silo MCP

An MCP server for Silo's v2 issue reports and administrator issue queue. It
does not change Plex, Ombi, or existing workflows.

## Setup

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/). Install with
`uv sync`. Configure the process environment (or a local `.env` file):

| Variable | Meaning |
| --- | --- |
| `SILO_URL` | Silo server origin or base URL, e.g. `http://localhost:3000` |
| `SILO_API_KEY` | Silo API key or session token, sent as a Bearer token |
| `SILO_PROFILE_ID` | Profile ID for reporter tools; optional for a profile-scoped API key |
| `SILO_PROFILE_TOKEN` | Optional verification token for a PIN-locked profile when using a session |
| `MCP_HOST` | HTTP listener address, default `localhost` |
| `MCP_PORT` | HTTP listener port, default `8787` |

Keep tokens out of source control and chat. An account API key needs
`SILO_PROFILE_ID` for reporter operations; a profile API key supplies its own
profile. Admin operations require an appropriately authorized account/key:
only counts is included in the `admin:monitor:read` scope. See Silo's API key
scope documentation for other permissions. An account API key does not need
a profile verification token for a PIN-protected profile.

Run `uv run python main.py` for HTTP MCP at
`http://localhost:8787/mcp`. The default listener is local; do not expose it
to an untrusted network without appropriate access controls. Supply the
environment to the MCP process through your client or deployment's secret
management.

## Container

Pushes to `main` build and publish `ghcr.io/t-sean/silo-mcp:latest` and a
timestamped `0.1.<timestamp>` tag, matching the other media MCP repositories.
The workflow needs GitHub Actions enabled and `packages: write` permission for
its `GITHUB_TOKEN`. If a package already exists, the repository must have
permission to publish it. Package visibility and pull access are managed in
GHCR; private images require an authenticated pull.

After an image has been published, run it with a local environment file:

```sh
docker run --rm --env-file .env -p 127.0.0.1:8787:8787 ghcr.io/t-sean/silo-mcp:latest
```

In the container `MCP_HOST` defaults to `0.0.0.0`, allowing the port mapping
to reach the server; the command binds the host port only to localhost. Do not
override `MCP_HOST` to `localhost` when accessing it through a port mapping.
Keep the `.env` file private and out of the image. If `MCP_PORT` is changed,
adjust both container and host ports in the mapping.

## Issue tools

Reporter tools provide feature status, list/get/create reports, comments,
resolve, reopen, and withdraw. Create requires a caller-generated
`submission_id`: reuse it only for the same report when retrying. Comments
may be shared with an external tracker only when Silo permits it and
`tracker_disclosure_shown` truthfully records that the viewer was informed.
The status and report details expose Silo's sharing indicators.

Administrator tools provide queue filters and pagination, counts, details,
status changes, replies, forwarding and deletion. Get an issue first and pass
its returned **exact ETag** to update or delete; stale tags are rejected by
Silo. Deleting an issue does not delete a tracker copy. Destructive and
write operations act on the configured Silo instance.

Errors are surfaced to the MCP client. Requests use connection and read
timeouts and are not automatically retried; a timed-out write may have
succeeded, so inspect Silo before retrying. A response includes Silo's status
code and `Retry-After` when provided, without exposing credentials.

Run tests with `uv run python -m unittest discover -s tests`.

The implementation follows the supplied live OpenAPI contract and
[Silo issue API documentation](https://github.com/Silo-Server/silo-server/blob/af1c3dc5481b538640ba3528049d1d38f84c14d8/docs/issues-api.md).
