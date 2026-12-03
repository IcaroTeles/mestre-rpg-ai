"""Tipos compartilhados pelo nucleo de regras."""

from enum import StrEnum


class Ability(StrEnum):
    STR = "STR"
    DEX = "DEX"
    CON = "CON"
    INT = "INT"
    WIS = "WIS"
    CHA = "CHA"
