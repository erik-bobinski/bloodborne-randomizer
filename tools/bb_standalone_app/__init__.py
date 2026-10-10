"""Desktop front end for the standalone (non-Archipelago) randomizer.

Everything except :mod:`tools.bb_standalone_app.gui` is plain Python with no
tkinter import, so path resolution, validation, option mapping, settings and
pipeline orchestration are unit-testable without a display.  This package must
never import ``bb_launcher``: the standalone package excludes that module so no
Archipelago runtime can ship with it.
"""
