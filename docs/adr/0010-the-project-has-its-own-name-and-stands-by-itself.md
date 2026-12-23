# 10. The project has its own name and stands by itself

Date: 2026-12-23. Status: accepted. Settled with Cody (#313).

## Context

The project began as a fork of SM-Elite and kept its name, package and folders. By 0.2.24+fork52 it was more than 350 commits and 90,000 lines past the version it started from, and its README still led people to install another program.

Some working rules came from being a fork: code marked with `Fork feature` comments, small edits to inherited files, and one self-contained commit per feature, so a feature could be picked by itself.

## Decision

- **The name is ASL Repeater Manager**, `asl-rm` for short. The package and repo are `asl-repeater-manager`. The service, user, folders, config file and web path are `asl-rm`, and the Python module is `asl_rm`.
- **Everything is renamed**, the module included.
- **The README credits SM-Elite** by name, with a link, near the top. The repo stays a GitHub fork, and the license stays MIT with both copyright lines.
- **Versions start again at 1.0.0.**
- **The three fork rules end.** Edit any file as the change needs. New code carries no `Fork feature` comments; old ones go when the code around them is touched.
- **Features stay opt-in and general** (ADR 0003): no club's names, node numbers or colors in code, and a site with no roles sees no change unless ADR 0003's Exceptions say so.

## Considered options

- **Rename only what users see**, and keep the module. Commits would be easier to exchange with SM-Elite, but the command, the logs and the code would keep the old name for good.
- **A name with "AllStarLink" in it.** Rejected: it is AllStarLink, Inc.'s trademark, and the name would read as an official product. It appears only where we say what the software works with.
- **Hubkeeper.** More distinctive, but it doesn't say what the software is.

## Consequences

- Commits no longer apply cleanly between this project and SM-Elite.
- Settings backups and saved browser choices from before 1.0.0 need the small translations in `asl_rm/backup.py` and `web/js/old-names.js`.
- The old repo address redirects only while no repo takes its name again.
