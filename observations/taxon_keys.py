"""Dichotomous keys and the sea-slug tree on the taxon pages.

Data: observations/data/taxon_keys.json (written from the reviewed draft, 2026-12-11):
  * keys    -- one key to families per order, keyed by the order's short code (see `orders`);
  * gkeys   -- one key to genera per family with more than one genus, keyed by the family name;
  * orders  -- the eleven orders shown in the tree's top row (code, Latin name, short line he/en);
  * dor/cla/oth -- the nudibranch superfamilies under Doridina, Cladobranchia and "Others";
  * icons   -- an SVG icon (64x40, drawn in currentColor) per order and superfamily.

A couplet is [n, lead_a_he, lead_a_en, target_a, lead_b_he, lead_b_en, target_b]; a target is the number of
the next couplet or taxon names joined by " · ". In lead texts <L>..</L> marks a Latin name, <I>..</I> an italic
genus or species, ✱ a split that rests on internal anatomy and ⚠ a step not yet confirmed in the literature.
Couplets are renumbered 1..n in their stored order. A name links to its page only when that page exists
(a taxon with gallery species); otherwise it stays plain text.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

from django.urls import reverse
from django.utils.html import escape
from django.utils.safestring import mark_safe

DATA = Path(__file__).resolve().parent / 'data' / 'taxon_keys.json'

UI = {
    'family_key': {'he': 'מגדיר למשפחות', 'en': 'Key to families'},
    'genus_key': {'he': 'מגדיר לסוגים', 'en': 'Key to genera'},
    'key_help': {'he': 'מתחילים בצמד 1, בוחרים בכל צמד את התיאור המתאים ועוברים לצמד הבא או לטקסון.',
                 'en': 'Start at couplet 1, choose the matching lead and go on to the next couplet or taxon.'},
    'anatomy': {'he': 'ההפרדה נשענת על אנטומיה פנימית (שיננית, לסתות, מערכת רבייה) – הסימן החיצוני הוא רמז בלבד',
                'en': 'The split rests on internal anatomy (radula, jaws, reproductive system) – the external character is only a hint'},
    'unverified': {'he': 'צעד שעדיין לא אושר בספרות', 'en': 'A step not yet confirmed in the literature'},
    'based_on': {'he': 'מבוסס על', 'en': 'Based on'},
    'a': {'he': 'א.', 'en': 'a.'}, 'b': {'he': 'ב.', 'en': 'b.'},
    'tree': {'he': 'החלוקה לקבוצות', 'en': 'The groups'},
    'tree_orders': {'he': 'סדרות חינניות הים', 'en': 'Sea-slug orders'},
    'others': {'he': 'אחרים', 'en': 'Others'},
    'family_1': {'he': 'משפחה 1', 'en': '1 family'}, 'families': {'he': 'משפחות', 'en': 'families'},
    'doridina': {'he': 'מעטפת גב רחבה; זר זימים סביב פי הטבעת על אחורי הגב',
                 'en': 'Broad mantle; a wreath of gills around the anus on the rear of the back'},
    'cladobranchia': {'he': 'בלוטת העיכול מסתעפת אל זיזי הגב (צרטות); אצל רבות – תאים צורבים מהטרף בקצות הצרטות',
                      'en': 'Digestive gland branches into the dorsal appendages (cerata); many keep stinging cells from prey at their tips'},
}


def ui(key, lang):
    return UI[key]['en' if lang == 'en' else 'he']


@lru_cache(maxsize=1)
def data():
    return json.loads(DATA.read_text(encoding='utf-8'))


def _lang_suffix(lang):
    return '?lang=en' if lang == 'en' else ''


def mark(text):
    """Escaped lead text with Latin names, italics and the ✱ / ⚠ flags marked up (safe HTML)."""
    out = escape(text)
    out = re.sub(r'&lt;L&gt;(.*?)&lt;/L&gt;', r'<bdi class="key-latin" dir="ltr">\1</bdi>', out)
    out = re.sub(r'&lt;I&gt;(.*?)&lt;/I&gt;', r'<i dir="ltr">\1</i>', out)
    out = out.replace('✱', '<span class="key-anatomy" title="internal anatomy">✱</span>')
    out = out.replace('⚠', '<span class="key-unverified">⚠</span>')
    return mark_safe(out)


def order_code(order_name):
    for row in data()['orders']:
        if order_name in (row['lat'], row.get('old')):
            return row['k']
    return None


def family_key_couplets(order_name):
    code = order_code(order_name)
    return next((k for k in data()['keys'] if k['k'] == code), None)


def genus_key_couplets(family_name):
    return data()['gkeys'].get(family_name)


def _renumber(couplets):
    numbers = {c[0]: i + 1 for i, c in enumerate(couplets)}
    return [[numbers[c[0]], c[1], c[2], numbers.get(c[3], c[3]) if isinstance(c[3], int) else c[3],
             c[4], c[5], numbers.get(c[6], c[6]) if isinstance(c[6], int) else c[6]] for c in couplets]


def _target(target, anchor, rank, pages, lang):
    """{'jump': n} for a couplet number, else {'taxa': [{'name', 'url'}]} -- url only when the page exists."""
    if isinstance(target, int):
        return {'jump': target, 'anchor': f'{anchor}-{target}'}
    taxa = []
    for name in [n.strip() for n in target.split('·') if n.strip()]:
        url = ''
        if name in pages:
            url = reverse('family-page' if rank == 'family' else 'genus-page', args=[name]) + _lang_suffix(lang)
        taxa.append({'name': name, 'url': url})
    return {'taxa': taxa}


def build_key(entry, rank, pages, lang, anchor):
    """Template context for one key: rank 'family' (key to families) or 'genus' (key to genera); `pages` is the
    set of names of that rank that have a page."""
    if not entry:
        return None
    he = lang != 'en'
    couplets = []
    for n, a_he, a_en, ta, b_he, b_en, tb in _renumber(entry['c']):
        couplets.append({'n': n, 'anchor': f'{anchor}-{n}', 'leads': [
            {'label': ui('a', lang), 'text': mark(a_he if he else a_en), 'target': _target(ta, anchor, rank, pages, lang)},
            {'label': ui('b', lang), 'text': mark(b_he if he else b_en), 'target': _target(tb, anchor, rank, pages, lang)}]})
    return {'title': ui('family_key' if rank == 'family' else 'genus_key', lang), 'help': ui('key_help', lang),
            'anatomy': ui('anatomy', lang), 'unverified': ui('unverified', lang), 'based_on': ui('based_on', lang),
            'source': entry.get('src', ''), 'couplets': couplets, 'anchor': anchor}


def gallery_names(areas):
    """(family names, genus names) that have a gallery page, from the gallery's species areas."""
    families, genera = set(), set()
    for area in areas:
        if getattr(area, 'taxon_family', None) is not None:
            families.add(area.taxon_family.name)
        if getattr(area, 'taxon_genus', None) is not None:
            genera.add(area.taxon_genus.name)
    return families, genera


def _icon(code):
    return mark_safe(data()['icons'].get(code, ''))


def orders_panel(lang, order_rows, row_url, current):
    """The row of all sea-slug orders shown on every order's own page: icon, name, Latin name and a short line.
    A card links to its order's page only when that page exists (the order is in the gallery); the current
    order is marked and not linked."""
    he = lang != 'en'
    cards = []
    for o in data()['orders']:
        row = order_rows.get((o['lat'], '', ''))
        name = ((row.name_he if he else row.name_en) if row is not None else '') or (o['he'] if he else o['en'])
        is_current = current in (o['lat'], o.get('old'))
        cards.append({'code': o['k'], 'latin': o['lat'], 'name': name, 'line': o['sh']['he' if he else 'en'],
                      'icon': _icon(o['k']), 'current': is_current,
                      'url': '' if is_current or row is None else row_url(row)})
    return {'title': ui('tree_orders', lang), 'orders': cards}


def order_tree(lang, order_rows, row_url, family_pages=()):
    """The sea-slug tree for the Nudibranchia page: the orders' row, then Doridina and Cladobranchia with their
    superfamilies, then "Others". `order_rows` maps (name, sub_order, superfamily) to a TaxonOrder row and
    `row_url(row)` gives its page URL or '' when it has no page."""
    he = lang != 'en'

    def row_link(name, sub_order='', superfamily=''):
        row = order_rows.get((name, sub_order, superfamily))
        return row_url(row) if row is not None else ''

    def label(row, fallback):
        if row is None:
            return fallback
        return (row.name_he if he else row.name_en) or fallback

    def groups(rows, sub_order):
        out = []
        for latin, _pk, name_he, name_en, families, examples, icon, _proposed in rows:
            row = order_rows.get(('Nudibranchia', sub_order, latin))
            count = ui('family_1', lang) if families == 1 else f'{families} {ui("families", lang)}'
            out.append({'latin': latin, 'name': label(row, name_he if he else name_en), 'count': count,
                        'examples': examples, 'icon': _icon(icon), 'url': row_url(row) if row is not None else ''})
        return out

    base = order_rows.get(('Nudibranchia', '', ''))
    doridina = order_rows.get(('Nudibranchia', 'Doridina', ''))
    clado = order_rows.get(('Nudibranchia', 'Cladobranchia', ''))
    others = []
    for latin, _pk, name_he, name_en, families, examples, icon, _p in data()['oth']:
        row = order_rows.get(('Nudibranchia', '', latin))
        url = row_url(row) if row is not None else ''
        if latin.endswith('idae') and latin in family_pages:   # a family without a superfamily (Heroidae)
            url = reverse('family-page', args=[latin]) + _lang_suffix(lang)
        others.append({'latin': latin, 'name': name_he if he else name_en, 'examples': examples, 'icon': _icon(icon),
                       'url': url, 'count': ui('family_1', lang)})
    return {
        'title': ui('tree', lang), 'others_title': ui('others', lang),
        'root': {'name': label(base, 'חשופיות' if he else 'Nudibranchs'), 'icon': _icon('nudi')},
        'lineages': [
            {'latin': 'Doridina', 'name': label(doridina, 'חשופיות זר' if he else 'Dorid nudibranchs'),
             'line': ui('doridina', lang), 'icon': _icon('dor'), 'url': row_url(doridina) if doridina else '',
             'kind': 'dor', 'groups': groups(data()['dor'], 'Doridina')},
            {'latin': 'Cladobranchia', 'name': label(clado, 'חשופיות אונות' if he else 'Cladobranch nudibranchs'),
             'line': ui('cladobranchia', lang), 'icon': _icon('aeol'), 'url': row_url(clado) if clado else '',
             'kind': 'cla', 'groups': groups(data()['cla'], 'Cladobranchia')}],
        'others': others,
    }
