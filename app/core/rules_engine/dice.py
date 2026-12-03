"""Contrato simples e injetavel para rolagens de um dado."""

from random import SystemRandom
from typing import Protocol


class RandomSource(Protocol):
    """Fonte de inteiros aleatorios inclusivos usada pelo rolador."""

    def randint(self, a: int, b: int) -> int: ...


class DiceRoller:
    """Rola um dado usando uma fonte aleatoria substituivel."""

    def __init__(self, source: RandomSource | None = None) -> None:
        self._source = source if source is not None else SystemRandom()

    def roll(self, sides: int) -> int:
        """Retorna um valor no intervalo inclusivo de 1 ate ``sides``."""

        if isinstance(sides, bool) or not isinstance(sides, int):
            raise ValueError("O numero de faces deve ser um inteiro")
        if sides < 1:
            raise ValueError("O numero de faces deve ser positivo")

        result = self._source.randint(1, sides)
        if (
            isinstance(result, bool)
            or not isinstance(result, int)
            or not 1 <= result <= sides
        ):
            raise ValueError(
                "A fonte aleatoria retornou um valor fora dos limites do dado"
            )
        return result
