"""Turn shippers' part loads into fuller load offers for carriers.

A clean-room rebuild, on synthetic data, of a load-bundling system first
built at Alpega (a European freight marketplace) in 2022.
"""

from .bundler import Result, bundle_exhaustive, bundle_orders
from .candidates import H3Config, all_pairs, h3_pairs
from .data import generate_orders, read_csv, write_csv
from .distances import HaversineDistances, OSRMDistances
from .drivers import DriverRules
from .fast import plan_fast, screen_all_pairs, screen_pairs
from .model import Bundle, Order, Truck
from .optimize import optimise
from .routing import RouteRules, best_route

__all__ = [
    "Bundle", "DriverRules", "H3Config", "HaversineDistances", "OSRMDistances", "Order",
    "Result", "RouteRules", "Truck",
    "all_pairs", "best_route", "bundle_exhaustive", "bundle_orders", "generate_orders",
    "h3_pairs", "optimise", "plan_fast", "read_csv", "screen_all_pairs", "screen_pairs",
    "write_csv",
]
__version__ = "0.3.0"
