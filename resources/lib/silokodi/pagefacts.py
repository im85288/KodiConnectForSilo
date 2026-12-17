# -*- coding: utf-8 -*-
"""An info page's Details section and its colours, as Silo's Apple TV app
draws them.

Details (DetailFacts in Silo's apps): director, writers, studio or network,
country and the date it came out, each as a label and a value, names cut
to three. A skin lists them from silo.fact.<n>.label / .value.

Colours (HeroBackdropPalette): the page is the backdrop's average colour
over black, with a glow of its most vivid hue and one of its shadows. Silo
sends each picture's ThumbHash, a 32-pixel sketch of it, which is enough
to sample, so no picture is downloaded for it."""
import base64
import math
from datetime import date

MAX_NAMES = 3
MAX_FACTS = 6
MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
          'November', 'December')
# Silo and Kodi keep countries as ISO codes (US); the page names them.
COUNTRIES = {
    'US': 'United States', 'GB': 'United Kingdom', 'UK': 'United Kingdom', 'CA': 'Canada', 'AU': 'Australia',
    'NZ': 'New Zealand', 'IE': 'Ireland', 'FR': 'France', 'DE': 'Germany', 'IT': 'Italy', 'ES': 'Spain',
    'PT': 'Portugal', 'NL': 'Netherlands', 'BE': 'Belgium', 'LU': 'Luxembourg', 'CH': 'Switzerland',
    'AT': 'Austria', 'SE': 'Sweden', 'NO': 'Norway', 'DK': 'Denmark', 'FI': 'Finland', 'IS': 'Iceland',
    'PL': 'Poland', 'CZ': 'Czech Republic', 'HU': 'Hungary', 'RO': 'Romania', 'BG': 'Bulgaria', 'GR': 'Greece',
    'TR': 'Turkey', 'RU': 'Russia', 'UA': 'Ukraine', 'IL': 'Israel', 'AE': 'United Arab Emirates',
    'SA': 'Saudi Arabia', 'EG': 'Egypt', 'ZA': 'South Africa', 'NG': 'Nigeria', 'MA': 'Morocco', 'IN': 'India',
    'PK': 'Pakistan', 'CN': 'China', 'HK': 'Hong Kong', 'TW': 'Taiwan', 'JP': 'Japan', 'KR': 'South Korea',
    'TH': 'Thailand', 'VN': 'Vietnam', 'PH': 'Philippines', 'ID': 'Indonesia', 'MY': 'Malaysia', 'SG': 'Singapore',
    'MX': 'Mexico', 'BR': 'Brazil', 'AR': 'Argentina', 'CL': 'Chile', 'CO': 'Colombia', 'PE': 'Peru',
    'HR': 'Croatia', 'RS': 'Serbia', 'SI': 'Slovenia', 'SK': 'Slovakia', 'EE': 'Estonia', 'LV': 'Latvia',
    'LT': 'Lithuania', 'MT': 'Malta', 'CY': 'Cyprus', 'IR': 'Iran', 'QA': 'Qatar', 'JO': 'Jordan', 'LB': 'Lebanon',
}


def names(values):
    """'A, B, C' (three at most, then '…'), without repeats."""
    seen = []
    for value in values or []:
        for name in str(value).split(' / '):
            name = name.strip()
            if name and name not in seen:
                seen.append(name)
    text = ', '.join(seen[:MAX_NAMES])
    return text + (', …' if len(seen) > MAX_NAMES else '')


def long_date(text):
    """'25 December 2019' from '2019-12-25' ('' if it isn't a date)."""
    try:
        day = date(int(text[:4]), int(text[5:7]), int(text[8:10]))
    except (TypeError, ValueError):
        return ''
    return '%d %s %d' % (day.day, MONTHS[day.month - 1], day.year)


def facts(kind, details):
    """[(label, value)] for a library title's Details, from Kodi's details:
    a film's director, writers, studio, country, release date; a show's
    network and first episode; an episode's director, writers, air date."""
    out = []

    def add(label, value):
        if value:
            out.append((label, value))
    if kind in ('movie', 'episode'):
        add('Director', names(details.get('director')))
        add('Writer', names(details.get('writer')))
    if kind == 'movie':
        add('Studio', names(details.get('studio')))
    if kind == 'tvshow':
        add('Network', names(details.get('studio')))
    if kind in ('movie', 'tvshow'):
        add('Country', names(COUNTRIES.get(str(code).upper(), code) for code in details.get('country') or []))
    if kind == 'movie':
        add('Released', long_date(details.get('premiered')))
    elif kind == 'tvshow':
        add('First aired', long_date(details.get('premiered')))
    elif kind == 'episode':
        add('Aired', long_date(details.get('firstaired')))
    return out[:MAX_FACTS]


def properties(kind, details):
    """The facts as silo.fact.<n>.label / .value, each slot set ('' past the last)."""
    props = {}
    found = facts(kind, details)
    for n in range(1, MAX_FACTS + 1):
        label, value = found[n - 1] if n <= len(found) else ('', '')
        props['silo.fact.%d.label' % n] = label.upper()
        props['silo.fact.%d.value' % n] = value
    return props


# ----- colours -----

def thumbhash_pixels(thumbhash):
    """A ThumbHash's picture as [(r, g, b)] in 0-1 (evanw/thumbhash's
    thumbHashToRGBA), or [] if it isn't one."""
    try:
        hash_ = base64.b64decode(thumbhash.replace('-', '+').replace('_', '/') + '=' * (-len(thumbhash) % 4))
    except (AttributeError, ValueError, TypeError):
        return []
    if len(hash_) < 5:
        return []
    header24 = hash_[0] | hash_[1] << 8 | hash_[2] << 16
    header16 = hash_[3] | hash_[4] << 8
    l_dc = (header24 & 63) / 63.0
    p_dc = ((header24 >> 6) & 63) / 31.5 - 1
    q_dc = ((header24 >> 12) & 63) / 31.5 - 1
    l_scale = ((header24 >> 18) & 31) / 31.0
    has_alpha = header24 >> 23
    p_scale = ((header16 >> 3) & 63) / 63.0
    q_scale = ((header16 >> 9) & 63) / 63.0
    landscape = header16 >> 15
    lx = max(3, (5 if has_alpha else 7) if landscape else header16 & 7)
    ly = max(3, header16 & 7 if landscape else (5 if has_alpha else 7))
    start = 6 if has_alpha else 5
    index = [0]

    def channel(nx, ny, scale):
        ac = []
        for cy in range(ny):
            cx = 0 if cy else 1
            while cx * ny < nx * (ny - cy):
                at = start + (index[0] >> 1)
                if at >= len(hash_):
                    raise ValueError('short thumbhash')
                ac.append((((hash_[at] >> ((index[0] & 1) << 2)) & 15) / 7.5 - 1) * scale)
                index[0] += 1
                cx += 1
        return ac
    try:
        l_ac = channel(lx, ly, l_scale)
        p_ac = channel(3, 3, p_scale * 1.25)
        q_ac = channel(3, 3, q_scale * 1.25)
    except ValueError:
        return []
    alx = (5 if has_alpha else 7) if landscape else hash_[3] & 7
    aly = hash_[3] & 7 if landscape else (5 if has_alpha else 7)
    ratio = alx / float(aly) if aly else 1.0
    w = int(round(32 if ratio > 1 else 32 * ratio)) or 1
    h = int(round(32 / ratio if ratio > 1 else 32)) or 1
    pixels = []
    for y in range(h):
        fy = [math.cos(math.pi / h * (y + 0.5) * cy) for cy in range(max(ly, 3))]
        for x in range(w):
            fx = [math.cos(math.pi / w * (x + 0.5) * cx) for cx in range(max(lx, 3))]
            l, p, q = l_dc, p_dc, q_dc
            j = 0
            for cy in range(ly):
                cx = 0 if cy else 1
                while cx * ly < lx * (ly - cy):
                    l += l_ac[j] * fx[cx] * fy[cy] * 2
                    j += 1
                    cx += 1
            j = 0
            for cy in range(3):
                for cx in range(0 if cy else 1, 3 - cy):
                    f = fx[cx] * fy[cy] * 2
                    p += p_ac[j] * f
                    q += q_ac[j] * f
                    j += 1
            b = l - 2.0 / 3 * p
            r = (3 * l - b + q) / 2
            g = r - q
            pixels.append(tuple(min(1.0, max(0.0, c)) for c in (r, g, b)))
    return pixels


def _luminance(rgb):
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def _normalize(rgb, target):
    """Dark art lifted, bright art dimmed, to the luminance target (Silo's normalize)."""
    lum = _luminance(rgb)
    if lum <= 0.001:
        scale = 0.0
    elif lum > target:
        scale = target / lum
    else:
        scale = max(1.0, target / max(lum, 0.05))
    return tuple(min(1.0, c * scale) for c in rgb)


def _mean(pixels):
    n = float(len(pixels))
    return tuple(sum(p[i] for p in pixels) / n for i in range(3))


def _dominant_hue(pixels):
    """The strongest of twelve hue buckets, each pixel weighted by
    (saturation x value) squared; None for near-grey art."""
    weights, sums = [0.0] * 12, [[0.0, 0.0, 0.0] for _ in range(12)]
    for r, g, b in pixels:
        top, low = max(r, g, b), min(r, g, b)
        chroma = top - low
        if top <= 0.15 or chroma <= 0:
            continue
        saturation = chroma / top
        if saturation <= 0.2:
            continue
        if top == r:
            hue = (g - b) / chroma
        elif top == g:
            hue = (b - r) / chroma + 2
        else:
            hue = (r - g) / chroma + 4
        hue = (hue / 6) % 1.0
        bucket = min(11, int(hue * 12))
        weight = (saturation * top) ** 2
        weights[bucket] += weight
        for i, c in enumerate((r, g, b)):
            sums[bucket][i] += c * weight
    best = max(range(12), key=lambda i: weights[i])
    if weights[best] < len(pixels) * 0.01:
        return None
    return tuple(s / weights[best] for s in sums[best])


def _hex(rgb):
    return 'FF%02X%02X%02X' % tuple(int(round(c * 255)) for c in rgb)


def tints(thumbhash):
    """{'base', 'accent', 'shadow'} as Kodi ARGB for a picture's ThumbHash
    ({} if none): the average at luminance 0.22, the most vivid hue at 0.22
    (else the base), the darkest quarter at 0.07."""
    pixels = thumbhash_pixels(thumbhash or '')
    if not pixels:
        return {}
    base = _normalize(_mean(pixels), 0.22)
    darkest = sorted(pixels, key=_luminance)[:max(1, len(pixels) // 4)]
    shadow = _normalize(_mean(darkest), 0.07)
    vivid = _dominant_hue(pixels)
    accent = _normalize(vivid, 0.22) if vivid else base
    return {'base': _hex(base), 'accent': _hex(accent), 'shadow': _hex(shadow)}


# How strongly each lies on the page (TVDetailPageSurface, TVBackdropTintWash):
# the base over black at 42%, the accent's glow from 30%, the shadow's from 55%.
STRENGTHS = {'base': '6B', 'accent': '4D', 'shadow': '8C'}


def page_colours(colours):
    """The page's layers as Kodi colours with their strength, for the
    properties silo.tint.base, .accent, .shadow ('' each when none)."""
    return {'silo.tint.%s' % layer: (STRENGTHS[layer] + colours[layer][2:]) if colours.get(layer) else ''
            for layer in STRENGTHS}
