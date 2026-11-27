"""Signal sources (D96): where a deployment's entry and exit decisions come from.

A strategy's rules are one source. Signals from outside (a webhook, a person, later a Telegram
reader or an AI parser) are another. Either way the decision is taken at a bar's close and then
goes through the same engine: sizing, margin, kill switch, loss limits, expiry rules, fills.
"""
