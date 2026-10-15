# BBFormats provenance

MIT, like the rest of this repository. This library replaces our use of SoulsFormatsNEXT
(GPL-3.0) for the Bloodborne formats our tools read and write.

**Sources used:** only the clean-room specs in `docs/SPEC-cleanroom-*.md`, the evidence probes under
`tools/cleanroom/`, and the game files those specs were measured against.

**Sources not used:** SoulsFormats, SoulsFormatsNEXT, any fork of them, or a decompilation of a build
of them. Nothing in this directory was copied, translated, or paraphrased from them, and this project
references no SoulsFormats assembly. Do not add one, and do not paste code from one into this
directory.

**Authorship disclosure.** The code was written by an AI assistant (Claude) working from the specs
above, in the same project where it wrote those specs from file measurements. It did not open
SoulsFormats source while doing either. Its training data very likely includes that source, though,
so this is a spec-driven implementation with that caveat, not a strict two-person clean room. The
API is deliberately our own (names, shapes and behaviour), not a mirror of the old library's.

**How it is checked:** `tests/bb_formats` round-trips every applicable file in the game through
this library and compares bytes, and the output it writes is fed back through the independent
Python probes in `tools/cleanroom/`.
