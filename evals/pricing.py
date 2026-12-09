"""What a row cost, from the tokens the provider counted and the price of the model that
answered. Worked out when a report is made, never stored: a row can't carry a stale price.
"""

from genai_prices import Usage, calc_price

from evals.rows import Row


def cost_usd(row: Row) -> float | None:
    """The dollars of a row at Anthropic's prices; None for a model with no known price, a
    stub among them. An unknown price is never a price of zero.
    """
    if row.model is None:
        return None
    usage = Usage(
        input_tokens=row.usage.input_tokens,
        output_tokens=row.usage.output_tokens,
        cache_read_tokens=row.usage.cache_read_tokens,
        cache_write_tokens=row.usage.cache_write_tokens,
    )
    try:
        return float(calc_price(usage, row.model, provider_id="anthropic").total_price)
    except LookupError:
        return None
