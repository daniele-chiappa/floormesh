"""Every phrase a draft's check or build gives (ADR-0074): what `contracts/phrases.json`
holds for clients."""

from typing import Final

from floormesh.core.phrases import Phrasebook, merged
from floormesh.mapping.check_phrases import CHECKS
from floormesh.mapping.generators.phrases import WARNINGS

PHRASES: Final[Phrasebook] = merged((CHECKS, WARNINGS))
