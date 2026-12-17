# -*- coding: utf-8 -*-
"""The info page's Details section and colours (pagefacts.py)."""
from resources.lib.silokodi import pagefacts

FILM = {'director': ['Sam Mendes'], 'writer': ['Krysty Wilson-Cairns', 'Sam Mendes'],
        'studio': ['DreamWorks Pictures', 'Reliance Entertainment', 'New Republic Pictures', 'Neal Street Productions'],
        'country': ['US', 'GB'], 'premiered': '2019-12-25'}
# Real ThumbHashes from Silo: The Grand Tour's backdrop (a French flag on its right) and 1917's.
GRAND_TOUR = 'GxgKHIgGNpmegoc9k4r0WzbPdQ=='
NINETEEN_SEVENTEEN = 'VCgGHIQ1ZWtsapZhh39HgHIEJw=='


def test_a_films_details_as_silos_apps_list_them():
    assert pagefacts.facts('movie', FILM) == [
        ('Director', 'Sam Mendes'), ('Writer', 'Krysty Wilson-Cairns, Sam Mendes'),
        ('Studio', 'DreamWorks Pictures, Reliance Entertainment, New Republic Pictures, …'),
        ('Country', 'United States, United Kingdom'), ('Released', '25 December 2019')]


def test_a_shows_and_an_episodes_details():
    assert pagefacts.facts('tvshow', {'studio': ['Prime Video'], 'premiered': '2016-11-18'}) == [
        ('Network', 'Prime Video'), ('First aired', '18 November 2016')]
    assert pagefacts.facts('episode', {'director': [], 'writer': ['A / B'], 'firstaired': '2016-11-18'}) == [
        ('Writer', 'A, B'), ('Aired', '18 November 2016')]
    assert pagefacts.facts('movie', {'premiered': 'soon'}) == []


def test_every_slot_is_set_so_an_earlier_pages_facts_go():
    props = pagefacts.properties('tvshow', {'studio': ['Prime Video']})
    assert props['silo.fact.1.label'] == 'NETWORK' and props['silo.fact.1.value'] == 'Prime Video'
    assert props['silo.fact.2.label'] == '' and props['silo.fact.6.value'] == ''
    assert len(props) == 2 * pagefacts.MAX_FACTS


def test_a_thumbhash_decodes_to_the_colour_it_carries():
    pixels = pagefacts.thumbhash_pixels(GRAND_TOUR)
    assert len(pixels) == 32 * 18
    # Its average is the colour in its header.
    assert [round(c, 3) for c in pagefacts._mean(pixels)] == [0.458, 0.41, 0.418]
    # The flag's red on the right, the sky's blue-grey in the middle.
    right, middle = pixels[31 + 32 * 6], pixels[16 + 32 * 6]
    assert right[0] > 4 * right[1] and right[0] > 4 * right[2]
    assert middle[2] > middle[0]
    assert pagefacts.thumbhash_pixels('') == [] and pagefacts.thumbhash_pixels('not a hash!') == []


def test_the_page_colours_are_the_backdrops_average_its_vivid_hue_and_its_shadows():
    grand_tour = pagefacts.tints(GRAND_TOUR)
    assert grand_tour == {'base': 'FF3D3738', 'accent': 'FF642D26', 'shadow': 'FF1A100E'}
    assert pagefacts.tints(NINETEEN_SEVENTEEN)['base'] == 'FF443534'
    assert pagefacts.tints('') == {}


def test_grey_art_has_no_accent_of_its_own():
    grey = [(0.4, 0.4, 0.4)] * 10
    assert pagefacts._dominant_hue(grey) is None


def test_the_layers_carry_their_strength():
    assert pagefacts.page_colours(pagefacts.tints(GRAND_TOUR)) == {
        'silo.tint.base': '6B3D3738', 'silo.tint.accent': '4D642D26', 'silo.tint.shadow': '8C1A100E'}
    assert pagefacts.page_colours({}) == {'silo.tint.base': '', 'silo.tint.accent': '', 'silo.tint.shadow': ''}
