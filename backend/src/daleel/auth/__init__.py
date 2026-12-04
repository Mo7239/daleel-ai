"""Accounts security building blocks — no database, no HTTP.

passwords  argon2id hashes and the strength rule
contacts   phone / email normalization, masking, and the login identifier
keys       one server secret → separate keyed digests (codes, contact keys) per purpose
tokens     access tokens (JWT, minutes, names its session) and refresh tokens (random, stored as sha256)
"""