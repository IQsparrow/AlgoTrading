"""Broker framework (D90): one contract, a registry, and per-user connections.

Engines and the live runner never name a broker. They ask the registry for the broker behind a
connection. Market data only: the contract has no order method (D75).
"""
