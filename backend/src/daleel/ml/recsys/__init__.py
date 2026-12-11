"""The ML recommender (phase 2): which units a customer will engage with next, learned instead of hand-weighted.

    simulate.py   a synthetic site: a catalog that sells out and relists, customers with a hidden taste and a hidden
                  journey between markets (buy · rent · land), who see slates of cards, open, stay, save, ask Daleel,
                  book — or scroll past; the chat's searches, stated preferences and shown units too. It writes the
                  SAME records the database keeps, so everything after it runs on real data unchanged.
    features.py   (next) a customer and a unit at one moment → the ranker's numbers (only what was known by then)
    train.py      (next) weekly snapshots → groups → LambdaRank, baselines, a ceiling, NDCG / Recall / HitRate
    model.py      (next) a trained version on disk: load it, rank a customer's units
"""
