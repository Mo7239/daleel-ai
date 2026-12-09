"""The ML lead score (batch L1): the probability that a lead reserves or buys a unit within the next 30 days, its band
(hot / warm / cold) and the reasons for it in Arabic.

    history.py    what the system knows about one lead, as plain records — read from the database for a real lead,
                  or written by the simulator for a synthetic one: one shape, so training and serving can never drift
    shelf.py      the units on sale and their prices (what "a unit that fits the budget" means)
    features.py   a lead's history at one moment → the model's numbers (only what was known by then)
    simulate.py   a synthetic market of customers with hidden intent who browse, chat, view, haggle, buy or vanish
    train.py      snapshots → a time-split dataset → baselines, LightGBM, calibration, bands, metrics, report
    model.py      a trained version on disk: load it, score a lead, explain the score
    reasons.py    a model's contributions → short Arabic reasons a sales rep can act on
"""
