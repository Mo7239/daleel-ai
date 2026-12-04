"""Fixtures shared by the API tests: `api` (the app over ASGI, a recording mailbox, a customer helper) lives in
test_bookings_api.py; other API test files use it by name."""
from tests.integration.api.test_bookings_api import api  # noqa: F401
