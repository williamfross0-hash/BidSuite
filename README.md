# BidSuite Web

BidSuite Web is a self-hosted, browser-based estimating, takeoff and purchasing system for
companies that bid mechanical construction work, quote cleaning, testing and fabrication
services, or both. Each company runs its own copy on its own Ubuntu server.

## Install

On a fresh Ubuntu Server 26.04 LTS or 24.04 LTS (amd64), as a user who can use `sudo`:

```
curl -fsSL https://github.com/williamfross0-hash/BidSuite/releases/latest/download/install.sh | sudo bash
```

The installer adds what it needs (Docker Engine from Docker's apt repository, cosign),
verifies every release file and image with Sigstore cosign, then asks the setup questions
(company, work types, business units, security profile, sign-in mode, first Administrator).
To install one release, replace `latest/download` with `download/v1.0.0`.

After the install, sign in as the first Administrator, enrol an authenticator app and choose
your own password. Then use **Administration > Configuration review** to set the AI
connectors, mail server, backup schedule, thresholds and other company values.

Update an installed copy with `sudo bidsuite update`.

## What is in this repository

- `app/` – the Django application
- `installer/` – `install.sh` and the `bidsuite` command
- `deploy/` – container compose file, Caddy configuration, release manifest tooling
- `library/` – master templates and forms shipped at install (SAMPLE templates and public forms)
- `docs/design/` – the design specification (SDD v10.1)
- `tests/` – acceptance and unit tests (synthetic SAMPLE data only)

No company data, customer documents or keys belong in this repository.
