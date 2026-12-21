"""Core data types."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Order:
    """A part-load shipment that a shipper wants moved from A to B.

    Times are hours from the start of the planning horizon.
    """

    id: int
    origin: tuple[float, float]  # (lat, lng)
    destination: tuple[float, float]
    weight_kg: float
    ldm: float  # loading metres of trailer floor used
    pickup_start: float
    pickup_end: float


@dataclass(frozen=True)
class Truck:
    """A standard European curtainsider (13.6 m trailer, ~24 t payload)."""

    max_weight_kg: float = 24_000.0
    max_ldm: float = 13.6
    max_stops: int = 6  # pickups + drops
    cost_per_km: float = 1.6  # EUR, a typical 2024-25 EU spot rate for FTL
    fixed_cost: float = 120.0  # EUR per dispatched truck (driver time, admin)


@dataclass
class Bundle:
    """Orders that share one truck, with the route that serves them."""

    orders: list[Order]
    route: list[tuple[str, Order]] = field(default_factory=list)  # ("P"|"D", order)
    distance_km: float = 0.0

    @property
    def ids(self) -> tuple[int, ...]:
        return tuple(sorted(o.id for o in self.orders))
