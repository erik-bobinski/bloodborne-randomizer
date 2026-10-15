# Public release checks

Never publish `research/bb_inputs.db`, extracted game archives, or a binary or
source archive containing them. This includes experimental and inspection-only
downloads. A not-game-tested label, private repository, source obligation, or
passing functional tests does not authorize public distribution of game data.

Before publishing any new artifact, run `python packaging/release_guard.py`
against every exact binary archive, source archive, and loose attachment being
uploaded. Review the contents and the resulting hashes. A failure blocks
publication; do not bypass the check or substitute an older artifact. Changes
after checking require a fresh check. Source bundles need the same checks as
binaries. This scanner detects known prohibited content; passing it is not a
general redistribution clearance.

The withdrawn CUSA00900 preview contained the inputs database. It must remain
unpublished until that dependency is removed from the distribution and the
replacement artifacts pass the release check. Preserve unrelated local changes.
