# 11. The AMI gate lives here, as its own program

Date: 2026-12-24. Status: accepted.

## Context

`allstar-ami-gate` had its own repo. The dashboard speaks, links and reads node figures through it, and a change to one often needs the other: the demo and the tests imitate the gate's replies, and the docs of each point at the other.

## Decision

- **The gate is in `gate/`**, with its history. Its old commits keep their hashes, so a hash noted on a node still names the version it runs. In those commits, `#N` is an issue of the old repo.
- **It stays a program of its own:** one file, standard library only, importing nothing from `asl_rm`. It runs on small machines that have no dashboard, and it holds the node's most powerful login, so it has to stay short enough to read. Other dashboards use it too.
- **Its name, service, user and paths don't change.**
- **The `.deb` doesn't include it.** The package is for the machine with the dashboard; the gate goes on each node by hand, as before.
- **One test run covers both** (`tests/run.sh`), so a change that breaks either one stops the commit.

## Consequences

- A version of the gate is still named by its commit. The dashboard's version numbers and changelog don't cover it.
- Everyone who clones the repo for the gate gets the dashboard's code as well.
- A package for the gate could be added later without moving anything.
