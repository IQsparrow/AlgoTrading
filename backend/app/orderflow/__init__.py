"""OrderFlow: venue-neutral order book and trade flow (docs/orderflow).

Market data only. Nothing in this package can place, change or cancel an order.
Exchange-specific code lives in `adapters/`; the engines see only the types in `types.py`.
"""
