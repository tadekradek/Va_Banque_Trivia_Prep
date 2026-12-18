from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import math
from random import Random

from features.vabanque_engine.data import Domain, children_by_parent


_WEIGHT_PRECISION = 1_000_000


@dataclass(frozen=True)
class GeneratedCategory:
    level1: Domain
    level2: Domain | None = None
    level3: Domain | None = None

    @property
    def path(self) -> tuple[Domain, ...]:
        return tuple(
            domain
            for domain in (self.level1, self.level2, self.level3)
            if domain is not None
        )


def initial_weights(domain_ids: tuple[str, ...]) -> dict[str, float]:
    if not domain_ids:
        raise ValueError("At least one level-1 domain is required.")
    if len(set(domain_ids)) != len(domain_ids):
        raise ValueError("Level-1 domain IDs must be unique.")

    base, remainder = divmod(_WEIGHT_PRECISION, len(domain_ids))
    return {
        domain_id: (base + int(index < remainder)) / _WEIGHT_PRECISION
        for index, domain_id in enumerate(domain_ids)
    }


def random_level1_weights(
    domain_ids: tuple[str, ...],
    *,
    rng: Random | None = None,
) -> dict[str, float]:
    if not domain_ids:
        raise ValueError("At least one level-1 domain is required.")
    if len(set(domain_ids)) != len(domain_ids):
        raise ValueError("Level-1 domain IDs must be unique.")

    random_source = rng if rng is not None else Random()
    raw_weights = {
        domain_id: random_source.random() + 1e-12
        for domain_id in domain_ids
    }
    total_weight = math.fsum(raw_weights.values())
    return {
        domain_id: weight / total_weight
        for domain_id, weight in raw_weights.items()
    }


def default_level1_weights(
    level1_domains: tuple[Domain, ...],
) -> dict[str, float]:
    if not level1_domains:
        raise ValueError("At least one level-1 domain is required.")

    domain_ids = tuple(domain.domain_id for domain in level1_domains)
    if len(set(domain_ids)) != len(domain_ids):
        raise ValueError("Level-1 domain IDs must be unique.")
    if any(domain.hierarchy_level != 1 for domain in level1_domains):
        raise ValueError("Default category weights require level-1 domains.")

    raw_weights: dict[str, float] = {}
    for domain in level1_domains:
        weight = domain.waga
        if (
            isinstance(weight, bool)
            or not isinstance(weight, (int, float))
            or not math.isfinite(weight)
            or weight < 0
        ):
            raise ValueError(
                f"waga for domain {domain.domain_id!r} must be a "
                "non-negative number."
            )
        raw_weights[domain.domain_id] = float(weight)

    total_weight = math.fsum(raw_weights.values())
    if total_weight <= 0:
        raise ValueError("Level-1 waga values must have a positive total.")

    scaled = {
        domain_id: weight / total_weight * _WEIGHT_PRECISION
        for domain_id, weight in raw_weights.items()
    }
    units = {
        domain_id: math.floor(value)
        for domain_id, value in scaled.items()
    }
    remaining_units = _WEIGHT_PRECISION - sum(units.values())
    remainder_order = sorted(
        domain_ids,
        key=lambda domain_id: scaled[domain_id] - units[domain_id],
        reverse=True,
    )
    for domain_id in remainder_order[:remaining_units]:
        units[domain_id] += 1

    return {
        domain_id: units[domain_id] / _WEIGHT_PRECISION
        for domain_id in domain_ids
    }


def rebalance_weights(
    weights: Mapping[str, float],
    selected_domain_id: str,
    new_weight: float,
) -> dict[str, float]:
    current = {
        domain_id: _validate_probability(value, f"Weight for {domain_id}")
        for domain_id, value in weights.items()
    }
    if selected_domain_id not in current:
        raise ValueError(f"Unknown level-1 domain: {selected_domain_id}.")
    if len(current) == 1 and new_weight != 1:
        raise ValueError("A single level-1 domain must have weight 1.")
    if not math.isclose(math.fsum(current.values()), 1.0, abs_tol=1e-9):
        raise ValueError("Level-1 domain weights must sum to 1.")

    updated_weight = _validate_probability(new_weight, "Weight")
    difference = updated_weight - current[selected_domain_id]
    updated = current.copy()
    updated[selected_domain_id] = updated_weight
    remaining_ids = [
        domain_id for domain_id in updated if domain_id != selected_domain_id
    ]

    if difference > 0:
        _redistribute(updated, remaining_ids, difference, decrease=True)
    elif difference < 0:
        _redistribute(updated, remaining_ids, -difference, decrease=False)

    rounding_residual = 1.0 - math.fsum(updated.values())
    if abs(rounding_residual) > 1e-9:
        raise ArithmeticError("Rebalanced level-1 weights do not sum to 1.")
    if rounding_residual:
        for domain_id in remaining_ids:
            adjusted = updated[domain_id] + rounding_residual
            if 0.0 <= adjusted <= 1.0:
                updated[domain_id] = adjusted
                break

    return updated


def generate_categories(
    domains: tuple[Domain, ...],
    weights: Mapping[str, float],
    level2_probabilities: Mapping[str, float],
    level3_probabilities: Mapping[str, float],
    count: int,
    *,
    rng: Random | None = None,
) -> tuple[GeneratedCategory, ...]:
    level1_domains = tuple(
        domain for domain in domains if domain.hierarchy_level == 1
    )
    domain_ids = {domain.domain_id for domain in level1_domains}
    validated_weights = _validate_probability_map("Weights", weights, domain_ids)
    level2_values = _validate_probability_map(
        "Level-2 probabilities", level2_probabilities, domain_ids
    )
    level3_values = _validate_probability_map(
        "Level-3 probabilities", level3_probabilities, domain_ids
    )
    if not math.isclose(math.fsum(validated_weights.values()), 1.0, abs_tol=1e-9):
        raise ValueError("Level-1 domain weights must sum to 1.")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("The number of categories must be a positive integer.")

    available_domains = tuple(
        domain
        for domain in level1_domains
        if validated_weights[domain.domain_id] > 0
    )
    if count > len(available_domains):
        raise ValueError(
            "The requested count cannot exceed the number of level-1 "
            "domains with a positive weight."
        )

    random_source = rng if rng is not None else Random()
    children = children_by_parent(domains)
    remaining_domains = list(available_domains)
    draws: list[GeneratedCategory] = []
    for _ in range(count):
        level1 = random_source.choices(
            remaining_domains,
            weights=[
                validated_weights[domain.domain_id]
                for domain in remaining_domains
            ],
            k=1,
        )[0]
        remaining_domains.remove(level1)

        level2: Domain | None = None
        level3: Domain | None = None
        level2_candidates = tuple(
            domain
            for domain in children.get(level1.domain_id, ())
            if domain.hierarchy_level == 2
        )
        if level2_candidates and random_source.random() < level2_values[level1.domain_id]:
            level2 = random_source.choice(level2_candidates)
            level3_candidates = tuple(
                domain
                for domain in children.get(level2.domain_id, ())
                if domain.hierarchy_level == 3
            )
            if (
                level3_candidates
                and random_source.random() < level3_values[level1.domain_id]
            ):
                level3 = random_source.choice(level3_candidates)

        draws.append(GeneratedCategory(level1, level2, level3))

    return tuple(draws)


def _redistribute(
    weights: dict[str, float],
    domain_ids: list[str],
    amount: float,
    *,
    decrease: bool,
) -> None:
    active_ids = domain_ids.copy()
    remaining_amount = amount
    while remaining_amount > 1e-12 and active_ids:
        share = remaining_amount / len(active_ids)
        saturated_ids = [
            domain_id
            for domain_id in active_ids
            if (
                weights[domain_id] < share
                if decrease
                else 1.0 - weights[domain_id] < share
            )
        ]
        if not saturated_ids:
            for domain_id in active_ids:
                weights[domain_id] += -share if decrease else share
            return

        for domain_id in saturated_ids:
            capacity = (
                weights[domain_id]
                if decrease
                else 1.0 - weights[domain_id]
            )
            weights[domain_id] += -capacity if decrease else capacity
            remaining_amount -= capacity
        saturated = set(saturated_ids)
        active_ids = [
            domain_id for domain_id in active_ids if domain_id not in saturated
        ]

    if remaining_amount > 1e-9:
        raise ArithmeticError("Could not redistribute level-1 weight.")


def _validate_probability_map(
    label: str,
    values: Mapping[str, float],
    domain_ids: set[str],
) -> dict[str, float]:
    if set(values) != domain_ids:
        raise ValueError(f"{label} must contain every level-1 domain exactly once.")
    return {
        domain_id: _validate_probability(value, f"{label} for {domain_id}")
        for domain_id, value in values.items()
    }


def _validate_probability(value: float, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number from 0 to 1.")
    result = float(value)
    if not math.isfinite(result) or not 0.0 <= result <= 1.0:
        raise ValueError(f"{label} must be a number from 0 to 1.")
    return result
