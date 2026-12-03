"""Calculos puros de atributos e proficiencia do SRD 5.1."""


def _require_integer(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} deve ser um inteiro")
    return value


def ability_modifier(score: int) -> int:
    """Calcula o modificador de atributo para um valor entre 1 e 30."""

    score = _require_integer(score, "O valor do atributo")
    if not 1 <= score <= 30:
        raise ValueError("O valor do atributo deve estar entre 1 e 30")
    return (score - 10) // 2


def proficiency_bonus(level: int) -> int:
    """Calcula o bonus de proficiencia para um nivel entre 1 e 20."""

    level = _require_integer(level, "O nivel")
    if not 1 <= level <= 20:
        raise ValueError("O nivel deve estar entre 1 e 20")
    return ((level - 1) // 4) + 2
