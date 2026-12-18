# BidSuite Web

BidSuite Web is a self-hosted, browser-based estimating, takeoff and purchasing system for
companies that bid mechanical construction work, quote cleaning, testing and fabrication
services, or both. Each company runs its own copy on its own Ubuntu server.

## Install

On a fresh Ubuntu Server 26.04 LTS or 24.04 LTS (amd64), as a user who can use `sudo`.
Give the server at least 4 GiB of memory: a 1.9 GiB test machine stopped responding once
BidSuite started (the design leaves the minimum Unknown, so 4 GiB is a working guess):

```
curl -fsSL https://github.com/williamfross0-hash/BidSuite/releases/latest/download/install.sh | sudo bash
```

The installer adds what it needs (Docker Engine from Docker's apt repository, cosign),
verifies every release file and image with Sigstore cosign, then asks the setup questions
(site address, certificate, security profile, sign-in mode, password and session rules, first
Administrator, example content, work types, business units). For an unattended install, put
the answers in a file and add `-s -- --answers FILE` after `sudo bash`.
To install one release, replace `latest/download` with `download/v1.0.0`.

After the install, sign in as the first Administrator, enrol an authenticator app and choose
your own password. The installer asks your work types and business units; units left blank
can be added later under **Administration**. Use **Configuration review** to set the AI
connectors, mail server, backup schedule, thresholds and other company values. Practice bids
need at least one business unit.

Update an installed copy with `sudo bidsuite update`.

## What is in this repository

- `app/` – the Django application
- `installer/` – `install.sh` and the `bidsuite` command
- `deploy/` – container compose file, Caddy configuration, release manifest tooling
- `library/` – master templates and forms shipped at install (SAMPLE templates and public forms)
- `docs/design/` – the design specification (SDD v10.1)
- `tests/` – acceptance and unit tests (synthetic SAMPLE data only)

No company data, customer documents or keys belong in this repository.
