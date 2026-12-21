"""Exact historical species aliases approved on 2026-10-08 after the GSC audit.

The manifest records literal URL pairs and a historical observation's transfer UUID.
No species-name or geographic-suffix matching is performed. The UUID also prevents a
reused destination slug from redirecting visitors to an unrelated population.
"""
import json
from pathlib import Path
import re
from types import MappingProxyType
from uuid import UUID

from django.core.exceptions import ValidationError
from django.http import HttpResponsePermanentRedirect
from django.urls import reverse

from .gallery_data import area_samples, taxon_media
from .models import SpeciesArea


def validate_mappings(records):
    """Reject malformed paths, duplicate sources, self redirects and chains/loops."""
    if not isinstance(records, list):
        raise ValueError('Historical species redirects must be a list.')
    mappings = {}
    for record in records:
        if not isinstance(record, dict) or set(record) != {'old_slug', 'current_slug', 'sample_transfer_id'}:
            raise ValueError('Each redirect must specify two slugs and a sample transfer UUID.')
        old, current = record['old_slug'], record['current_slug']
        for slug in (old, current):
            if not isinstance(slug, str) or not re.fullmatch(r'[a-z0-9-]{1,220}', slug):
                raise ValueError('Redirect slugs must be literal species slugs, without paths or queries.')
        if old == current or old in mappings:
            raise ValueError('Self redirects and duplicate historical slugs are not allowed.')
        try:
            sample_id = UUID(record['sample_transfer_id'])
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError('A valid historical sample transfer UUID is required.') from exc
        mappings[old] = (current, sample_id)
    if any(current in mappings for current, _ in mappings.values()):
        raise ValueError('Historical species redirects must point directly to current URLs, without chains.')
    return MappingProxyType(mappings)


HISTORICAL_SPECIES_REDIRECTS = validate_mappings(json.loads(
    (Path(__file__).parent / 'data' / 'historical_species_redirects.json').read_text(encoding='utf-8')))


def _valid_target(current, sample_id):
    """The approved (manifest) target still serves the verified population."""
    area = SpeciesArea.objects.select_related('defining_sample').filter(slug=current).first()
    if area is None:
        return False
    try:
        has_media = any(taxon_media(area.defining_sample)[1:])
    except ValidationError:
        # Invalid imported media cannot be a publicly available redirect target.
        return False
    # Uses exactly the species page's publication, geography and variant checks.
    return has_media and area_samples(area).filter(transfer_id=sample_id).exists()


def _live(slug):
    """A card that shows: it has media and at least one published observation."""
    area = SpeciesArea.objects.select_related('defining_sample').filter(slug=slug).first()
    if area is None:
        return False
    try:
        has_media = any(taxon_media(area.defining_sample)[1:])
    except ValidationError:
        return False
    return has_media and area_samples(area).exists()


def redirect_target(slug):
    """Where an old card address leads now, or None. The approved manifest first (its target verified by the
    historical observation); then the addresses the site recorded itself (SpeciesRedirect), followed along at most a
    few steps, so that an old address whose card moved again still arrives (a -> b, then b -> c)."""
    from .models import SpeciesRedirect
    mapping = HISTORICAL_SPECIES_REDIRECTS.get(slug)
    current, seen = slug, {slug}
    if mapping is not None:
        if _valid_target(*mapping):
            return mapping[0]
        current = mapping[0]; seen.add(current)
    for _ in range(5):
        step = SpeciesRedirect.objects.filter(old_slug=current).values_list('current_slug', flat=True).first()
        if not step or step in seen:
            return None
        if _live(step):
            return step
        current = step; seen.add(step)
    return None


def historical_species_redirect(request, slug):
    """Return a 301 only when an approved or recorded target is a live card."""
    current = redirect_target(slug)
    if current is None:
        return None
    target = reverse('species-page', args=[current])
    lang = request.GET.get('lang')
    if lang in ('en', 'he'):
        target += '?lang=' + lang
    return HttpResponsePermanentRedirect(target)


def record_move(previous_identity, landing):
    """After an observation left the card of `previous_identity` (species, country, sea, variant) -- its species
    changed in place, or it was folded into `landing`, another observation -- and that card has no published
    observation left, its address leads from now on to the card `landing` belongs to. Earlier addresses that led to
    the emptied card are pointed straight at the new one (no chains); an address that comes back to life loses its
    redirect. Returns (old slug, new slug), or None when nothing was recorded."""
    from .models import SpeciesRedirect
    if not previous_identity or landing is None or landing.status != landing.Status.PUBLISHED:
        return None
    identity = landing.gallery_identity()
    if not identity or identity == tuple(previous_identity):
        return None
    keys = ('species_id', 'country_id', 'sea_id', 'undetermined_variant')
    old = SpeciesArea.objects.filter(**dict(zip(keys, previous_identity))).first()
    new = SpeciesArea.objects.filter(**dict(zip(keys, identity))).first()
    if old is None or new is None or not old.slug or not new.slug or old.slug == new.slug:
        return None
    if area_samples(old).exists():
        return None                                   # the old card still shows other observations
    SpeciesRedirect.objects.filter(old_slug=new.slug).delete()
    SpeciesRedirect.objects.filter(current_slug=old.slug).update(current_slug=new.slug)
    SpeciesRedirect.objects.update_or_create(old_slug=old.slug, defaults={
        'current_slug': new.slug, 'sample_transfer_id': landing.transfer_id})
    return old.slug, new.slug
