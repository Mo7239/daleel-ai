"""A pasted Google Maps link → its pin (batch T2b): the shapes Google's links come in, including what a short
maps.app.goo.gl link redirects to (a dropped pin: "/search/30.054926,+31.534557") and a pin in degrees."""
from __future__ import annotations

from decimal import Decimal

import pytest

from daleel.services.places import parse_maps_link

D = Decimal


@pytest.mark.parametrize(("link", "pin"), [
    ("https://www.google.com/maps/search/30.054926,+31.534557?entry=tts", (D("30.054926"), D("31.534557"))),
    ("https://www.google.com/maps/search/30.054926,%2031.534557", (D("30.054926"), D("31.534557"))),
    ("https://www.google.com/maps/place/X/@30.0101,31.4999/data=!3d30.0102!4d31.5003", (D("30.0102"), D("31.5003"))),
    ("https://maps.google.com/?q=30.0074,31.4913", (D("30.0074"), D("31.4913"))),
    ("https://www.google.com/maps/@30.0074,31.4913,15z", (D("30.0074"), D("31.4913"))),
    ("https://www.google.com/maps/place/30%C2%B002'37.8%22N+31%C2%B027'12.0%22E/", (D("30.043833"), D("31.453333"))),
])
def test_the_pin_in_every_shape_of_link(link: str, pin: tuple[Decimal, Decimal]) -> None:
    assert parse_maps_link(link) == (pin[0].quantize(D("0.000001")), pin[1].quantize(D("0.000001")))


def test_a_link_without_a_place() -> None:
    assert parse_maps_link("https://www.google.com/maps/place/City+Gate") is None
    assert parse_maps_link("https://example.com/x") is None
