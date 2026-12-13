"""pm_analytics — private equity & private credit performance analytics engine.

Pure numpy/pandas implementations, reused by the data generator, the Lakeflow
gold layer (via Spark applyInPandas), ML notebooks and the Databricks App.
"""

from .cashflows import annualise, chain_link, irr_with_terminal_value, modified_dietz, xirr, xnpv
from .credit import (
    RATING_PD,
    SENIORITY_LGD,
    all_in_yield,
    covenant_headroom,
    current_coupon,
    durations,
    expected_loss,
    herfindahl,
    price_from_yield,
    yield_from_price,
    yield_to_worst,
)
from .fund_metrics import capital_weighted_duration, j_curve, loss_ratio, multiples, performance_summary, quartile_rank
from .pme import compute_pme
from .value_creation import value_creation_bridge
from .waterfall import FundTerms, accrued_preferred_return, european_waterfall, management_fee

__version__ = "0.1.0"
