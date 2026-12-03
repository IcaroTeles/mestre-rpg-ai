import pytest

from app.core.rules_engine import (
    Ability,
    DiceRoller,
    ability_modifier,
    proficiency_bonus,
)


@pytest.mark.parametrize(
    ("ability", "value"),
    [
        (Ability.STR, "STR"),
        (Ability.DEX, "DEX"),
        (Ability.CON, "CON"),
        (Ability.INT, "INT"),
        (Ability.WIS, "WIS"),
        (Ability.CHA, "CHA"),
    ],
)
def test_ability_enum_contains_the_srd_abilities(ability, value) -> None:
    assert ability.value == value


@pytest.mark.parametrize(
    ("score", "expected_modifier"),
    [
        (1, -5),
        (7, -2),
        (8, -1),
        (9, -1),
        (10, 0),
        (11, 0),
        (12, 1),
        (13, 1),
        (20, 5),
        (30, 10),
    ],
)
def test_ability_modifier_uses_floor_for_even_and_odd_scores(
    score,
    expected_modifier,
) -> None:
    assert ability_modifier(score) == expected_modifier


@pytest.mark.parametrize("score", [0, -1, 31, 100])
def test_ability_modifier_rejects_scores_outside_srd_bounds(score) -> None:
    with pytest.raises(ValueError):
        ability_modifier(score)


@pytest.mark.parametrize("score", [True, False, 10.0, 10.5, "10", None])
def test_ability_modifier_rejects_invalid_types(score) -> None:
    with pytest.raises(ValueError):
        ability_modifier(score)


@pytest.mark.parametrize(
    ("level", "expected_bonus"),
    [
        (1, 2),
        (2, 2),
        (3, 2),
        (4, 2),
        (5, 3),
        (6, 3),
        (7, 3),
        (8, 3),
        (9, 4),
        (10, 4),
        (11, 4),
        (12, 4),
        (13, 5),
        (14, 5),
        (15, 5),
        (16, 5),
        (17, 6),
        (18, 6),
        (19, 6),
        (20, 6),
    ],
)
def test_proficiency_bonus_by_level(level, expected_bonus) -> None:
    assert proficiency_bonus(level) == expected_bonus


@pytest.mark.parametrize("level", [0, -1, 21, 100])
def test_proficiency_bonus_rejects_levels_outside_srd_bounds(level) -> None:
    with pytest.raises(ValueError):
        proficiency_bonus(level)


@pytest.mark.parametrize("level", [True, False, 1.0, 1.5, "1", None])
def test_proficiency_bonus_rejects_invalid_types(level) -> None:
    with pytest.raises(ValueError):
        proficiency_bonus(level)


class ControlledRandomSource:
    def __init__(self, result) -> None:
        self.result = result
        self.bounds = []

    def randint(self, a: int, b: int) -> int:
        self.bounds.append((a, b))
        return self.result


@pytest.mark.parametrize("result", [1, 20])
def test_dice_roller_accepts_a_controlled_random_source(result) -> None:
    source = ControlledRandomSource(result)

    assert DiceRoller(source).roll(20) == result
    assert source.bounds == [(1, 20)]


@pytest.mark.parametrize("result", [0, -1, 21, 20.5, "20", True, None])
def test_dice_roller_rejects_invalid_random_results(result) -> None:
    with pytest.raises(ValueError):
        DiceRoller(ControlledRandomSource(result)).roll(20)


@pytest.mark.parametrize("sides", [0, -1, True, 20.0, "20", None])
def test_dice_roller_rejects_invalid_die_sizes(sides) -> None:
    source = ControlledRandomSource(1)

    with pytest.raises(ValueError):
        DiceRoller(source).roll(sides)
    assert source.bounds == []


def test_dice_roller_uses_a_real_random_source_by_default() -> None:
    result = DiceRoller().roll(20)

    assert 1 <= result <= 20
