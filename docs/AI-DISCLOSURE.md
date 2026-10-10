# AI disclosure

> *"A hunter must hunt. A workshop must keep its ledger."*

Someone in the Discord asked whether this project has an AI disclosure. It
does now. This is written in the voice of the game because the game is why
any of us are here, but every line underneath the flavour is a checkable fact
about the repository, with the command that proves it where one exists.

---

## The short version, for people who don't want the lore

Most of the code in this repository was written with LLM assistance, reviewed
and directed by one human (Alaric, `4laric`), and tested against a real game
by human playtesters. The models have never launched Bloodborne. Every release
is built on public GitHub Actions, hashed, attested, and scanned, and you can
verify all of that without trusting me or the models.

If you would rather not use software built this way, that is a reasonable
position, and this page exists so you can make that call with the facts in
front of you.

---

## Insight: what the models actually did

In Bloodborne, Insight is what you gain from seeing things as they are. Here
is the ledger as of 2026-10-06, counted from `git log origin/main`:

| What | Count | How to check |
|---|---|---|
| Commits on `main` since the first import (2026-08-18) | 1,085 | `git rev-list --count origin/main` |
| Commits carrying a Claude co-author trailer | 145 | `git log --format=%B \| grep -c 'Co-Authored-By: Claude'` |
| ...of which Claude Fable 5.1 / Opus 5.5 / Sonnet 5 | 79 / 34 / 31 | same, grouped by model |
| Commits whose git author is literally `Claude` | 29 | `git log --format=%an \| sort \| uniq -c` |
| Branches with the `agent/` prefix | 149 | `git branch -r` |
| Branches with the `codex/` prefix | 148 | `git branch -r` |
| Merged pull requests | 371 | `gh pr list -s merged` |
| Test files under `tests/` | 232 | `ls tests/test_*.py` |
| Design and research documents under `docs/` | 79 | `ls docs/*.md` |

Two honesty notes on those numbers:

- **The trailer count undercounts.** Work done in the OpenAI Codex lane (the
  `codex/*` branches) does not carry a co-author trailer, and a lot of
  Claude-assisted work was committed under my own name after I edited it.
  Treat "most of the code" as the true figure, not 145 of 1,085.
- **Which models.** Claude (Anthropic) and GPT / Codex (OpenAI) did the large
  majority. I have also used a third model for odd jobs; I named it in the
  Discord as "kiki k3". *(Alaric: confirm the exact product name here.)*

What the models were used for, concretely:

- Writing and refactoring Python in the apworld, the launcher, and the
  enemizer, and C# in the event and param writers.
- Reading decompiled EMEVD, MSB, and param dumps and turning them into tables,
  with the provenance rules below as the leash.
- Writing tests, and quite often writing the test that then failed and exposed
  the model's own earlier mistake.
- Drafting most of the documents in `docs/`, including this one. I edit; they
  draft.
- Triage. When a player posts a log, a model usually reads it first and
  proposes a cause. I decide whether the cause is real before anything ships.

One piece of that deserves its own line. **The models mapped the memory of
Bloodborne as it runs inside the shadPS4 process.** There was no address table
to start from, because this project does not reuse the existing Bloodborne
randomizer's. What there was: a user-owned dump of `CUSA03173` at update
01.09, Ghidra, Cheat Engine, and the published shadPS4 cheat corpus for
`CUSA00900` credited to Shiningami and bloo. The models read the displaced
instructions behind those cheat detours and turned them into candidate
structure offsets for HP, Blood Echoes, stamina, Frenzy, and consumable
quantity. They then designed the probes that found the save, event-flag, and
inventory structures the client reads today, and the native item-grant path
that replaced Cheat Engine. I and the client contributors ran every probe
against the live emulator, recorded the readbacks, and promoted or rejected
each claim on that evidence. The trail is in `docs/RESEARCH-BASELINE.md` and
the provenance strings in `worlds/bloodborne/runtime_bindings.py`, where every
binding still says whether it is `inferred` or has been witnessed in a live
inventory. That is the one piece of work in this project I could not have
done alone at this pace, and it is the piece most worth checking.

---

## The Hunter's Dream: what only humans did

Some things a model cannot do, and in this project they never did:

- **Play the game.** Every live observation in this repository came from a
  person running Bloodborne under shadPS4: me, or a playtester in the Discord.
  Bosses fought in the wrong arena, One Reborn with broken AI, a Shadow of
  Yharnam stuck in a carriage, the launcher that started the emulator and then
  forgot to press start. Humans found all of those.
- **Decide what the project is.** The architecture choices that matter, the
  move off Cheat Engine to native item delivery, the overlay-and-undo install
  model, what ships in a release and when, are mine.
- **Decide what gets restricted.** `CONTRIBUTING.md` has a whole section
  called *Don't invent randomization restrictions* because language models,
  when unsure, quietly narrow the pool to make a test pass. Every restriction
  in the randomizer must cite a source a human can read. An unsourced
  restriction is a defect, and anyone may remove it.
- **Press merge.** Every pull request into `main` was merged by me.

---

## Frenzy: the ways this goes wrong, and the guards

Frenzy builds while you look at something you shouldn't. The failure modes of
LLM-written code are specific, and the project's rules exist because each one
has already bitten us at least once.

| Failure mode | Guard | Where |
|---|---|---|
| A model invents a plausible-looking flag, param, or item ID that does nothing | Every numeric game ID must trace to a named source: a committed param row, an EMEVD or MSB reference, a runtime probe, or a recorded readback | `CONTRIBUTING.md`, *Do not invent game IDs* |
| A model asserts a game fact it never observed | Three-word evidence vocabulary (`inferred`, `observed`, `validated`), and a claim may not be promoted without the named experiment | `docs/RESEARCH-BASELINE.md` |
| A model narrows the randomizer to make a test pass | Default to permissive; restrictions cite a source or get deleted | `CONTRIBUTING.md`, *Don't invent randomization restrictions* |
| A model hands the next model a heuristic as if it were a requirement | Constraints must say who chose them, why, and what evidence could overturn them | `CONTRIBUTING.md`, *Own constraints* |
| A model "fixes" a launch by adding another guard check that blocks real launches | Documented post-mortem; the functional fix lands first, against a packaged build, before anything cosmetic | `CONTRIBUTING.md`, launcher gauntlet item |
| Code that looks right but is not | CI test tiers, expected-count ratchets, and the Archipelago generation tests run on every pull request | `.github/workflows/tests.yaml`, `tests/expected_counts*.tsv` |

None of these makes the code correct. They make "it looks right" an
insufficient answer, which is the standard I hold my own diffs to.

---

## The Hunter's Mark: how to verify a release without trusting anyone

The security concern raised in the Discord was fair. Software written with a
model's help, that reads another process's memory, deserves scrutiny. So do not
take my word for it.

- **Builds are public.** Every official release is produced by this
  repository's GitHub Actions workflow. The release notes link the run.
- **Hashes are published.** Release notes list SHA-256 for the launcher
  archive and `bloodborne.apworld`.
- **Builds are attested.** With the GitHub CLI installed:

  ```text
  gh attestation verify BloodborneAPLauncher-win-x64.zip --repo 4laric/bb-archipelago
  ```

- **Scans are linked.** Each release links a VirusTotal scan. Memory-reading
  tools draw a few heuristic flags; compare across releases and against the
  provenance above.
- **The memory access is narrow and documented.** The client reads save,
  event-flag, inventory, and runtime state from shadPS4, and writes only
  through the documented native item-delivery path. The launcher writes a
  seed-specific overlay into the configured game directory, records every file
  it manages in a manifest, verifies ownership before replacing anything, and
  can undo. It does not touch your base or update game trees. See
  `SECURITY.md`.
- **The source is all here.** If you see something you don't like, open an
  issue, or say so in the Discord. That is how most of the bugs in this project
  were found.

---

## Blood Echoes: where the credit and the blame should land

Credit for this project working belongs to the people who played broken seeds
and sent logs, to the shadPS4 team, to the authors of SoulsFormatsNEXT and the
rest of the FromSoftware modding lineage, and to the Archipelago community.
Blame for anything that breaks belongs to me. The models are tools. I chose to
use them, I chose what to ship, and a disclosure that pointed at the tool
instead of the person holding it would not be worth reading.

If the Archipelago server's moderators publish guidance on AI use, this project
will follow it, and this page will be updated to say how.

*Last updated 2026-10-06. The numbers above are a snapshot; the commands next
to them give the current values.*
