"""Spotters: the people who find the animals and point them out to the photographer.

Most dives have a dive guide, but some trips have a personal spotter who knows the habitats and finds most of the
species. The site credits him beside the photographer.

Rules:
- A spotter is a user in the "Spotter" group (migration 0162), usually without an account of his own: an inactive
  user with no password, set up by a manager on /observations/spotters/new/ (spotter_new). An existing member becomes
  one by being added to the group in the admin's user page.
- Every photographer (photographers.py) can be a spotter too -- of someone else's picture -- so the lists offer both
  groups. He is credited as a spotter only where he is not the photographer.
- Two optional fields name him: DiveTrip.spotter (the whole trip) and Sample.spotter (one observation). An
  observation's spotter is its own, else its trip's; with neither, no spotter is mentioned (Sample.credited_spotter).
- An observation the photographer found on his own, on a trip with a spotter, names the photographer himself as its
  spotter: then none is mentioned. (Sample admin: an action does it for many observations at once.)
- The gallery filters by spotter, and /?spotter=<username> opens the gallery on everything he found, in alphabetical
  order unless the link names another sort (app.js defaultSort).
"""
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import full_name_for
from .photographers import PHOTOGRAPHER_GROUP

SPOTTER_GROUP = 'Spotter'


def spotter_users(also=()):
    """The spotter group's users and the photographers, active or not; `also` adds given user ids (the current spotter of an edited trip or
    observation, so opening it never changes him by itself)."""
    condition = Q(groups__name__in=(SPOTTER_GROUP, PHOTOGRAPHER_GROUP))
    extra = [pk for pk in also if pk]
    if extra:
        condition |= Q(pk__in=extra)
    return get_user_model().objects.filter(condition).select_related('profile').distinct().order_by('first_name', 'last_name', 'username')


def spotter_label(user, lang='he'):
    return full_name_for(user, lang) or user.get_username()


def spotter_gallery_url(user, lang='he'):
    """The shareable gallery address of everything the spotter found."""
    query = {'spotter': user.get_username()}
    if lang == 'en':
        query['lang'] = 'en'
    return '/?' + urlencode(query)


def setup_spotter_field(form, empty_label):
    """The optional spotter list of a trip / observation form: the spotters by name; on an observation also its
    photographer, whoever he is (choosing him = he found it on his own)."""
    field = form.fields['spotter']
    field.queryset = spotter_users(also=[form.instance.spotter_id, getattr(form.instance, 'owner_id', None)])
    field.label_from_instance = spotter_label
    field.required = False
    field.empty_label = empty_label
