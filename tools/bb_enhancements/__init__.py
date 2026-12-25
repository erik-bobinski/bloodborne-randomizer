"""Optional passes applied to a verified standalone build before it is published.

``shops`` shuffles shop stock, quest gifts and ordinary pickups together.
``effects`` copies the visual effects a moved enemy needs into its new area.
Both read the player's own files and write only into the unpublished build.
"""
from .rules import Rules

__all__ = ["Rules"]
