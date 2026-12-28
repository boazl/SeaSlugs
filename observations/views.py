from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django import forms
import hashlib

from django.http import Http404, HttpResponse, FileResponse, HttpResponseNotModified, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from .models import Sample, Profile, Region, Site, DiveTrip, SiteImage, Species, Country, SpeciesArea, SampleKind, KIND_EN_NAMES, TaxonGenus, TaxonFamily, TaxonOrder, full_name_for, LIBRARY_TRIP_CODES
from .forms import SiteQuickForm, SpeciesQuickForm, SignupForm, SampleForm, ProfileForm, DiveTripForm, TripQuickForm, GuestPhotographerForm, taxonomy_for_form, species_name_options
from .notifications import notify_new_user_registered
from . import seo_text
from .gallery_data import TaxonResolver, taxon_media, area_samples, annotate_area_cards, annotate_same_species
from .i18n import get_lang
from .templatetags.seaslugs_i18n import loc
from .species_redirects import historical_species_redirect
from .articles import article_links, note_html
from .names import known_binomials


def is_manager(user): return user.is_authenticated and user.is_staff and user.has_perm('observations.change_sample')


def trips(request):
    from .planned_trips import plan_new_url
    from .templatetags.seaslugs_i18n import with_lang
    from django.db.models import Prefetch
    published = Sample.objects.filter(status='published', deleted_at__isnull=True, trip__isnull=False,
        trip__country__isnull=False, trip__region__isnull=False, trip__year__isnull=False,
        species_other='', site_other='').filter(Q(kind='collection', species__isnull=True) | Q(kind='species',species__isnull=False)
        ).filter(Q(image__gt='') | Q(video_url__gt='')   # the public list shows only trips that have media (photo or video)
        ).select_related('species','trip','owner','owner__profile','spotter__profile','trip__spotter__profile')
    # a summary trip is listed with the trips it sums up (DiveTrip.summary_trip): their species are its species too
    available = DiveTrip.objects.filter(Q(samples__in=published) | Q(sub_trips__samples__in=published)).exclude(code__in=LIBRARY_TRIP_CODES).distinct()
    rows, filters = _trip_list_context(request, available)
    rows = list(rows.select_related('country', 'region', 'site')
                .prefetch_related(Prefetch('samples',queryset=published,to_attr='public_samples')))
    lang = get_lang(request)
    for trip in rows:
        # A trip's title is typed in Hebrew only; in English it is shown as its place and
        # date ("Eilat · Coral Beach 8/2026") built from the localized site/region names.
        from .trip_page import trip_title
        trip.display_title = trip_title(trip, lang)
        trip.display_description = (trip.description_en or '') if lang == 'en' else (trip.description_he or '')
        trip.article_links = article_links(trip.articles.all(), lang)
        # The free-text reserve/site name is usually typed in Hebrew -- left out in English.
        hebrew = any('\u0590' <= ch <= '\u05ff' for ch in trip.reserve)
        trip.display_reserve = '' if lang == 'en' and hebrew else trip.reserve
        # The table row: one place string, a sortable date key and the two kinds of media.
        trip.display_place = ' · '.join(x for x in (
            loc(trip.country, lang) if trip.country_id else trip.country_name,
            loc(trip.region, lang) if trip.region_id else trip.region_name,
            loc(trip.site, lang) if trip.site_id else trip.display_reserve) if x)
        trip.date_key = (trip.year or 0) * 100 + (trip.month or 0)
        trip.date_text = (f'{trip.month}/{trip.year}' if trip.month else str(trip.year)) if trip.year else ''
        trip.video_cards = [x for x in trip.public_samples if x.kind == 'collection']
        trip.species_samples = [x for x in trip.public_samples if x.kind == 'species']
        if trip.sub_trips.exists():
            # a summary trip: also the species observed on the trips it sums up (each species once, the earliest)
            seen = {(x.species_id, x.undetermined_variant) for x in trip.species_samples}
            for x in published.filter(trip__summary_trip=trip, kind='species').order_by('trip__year', 'trip__month', 'created_at', 'pk'):
                if (x.species_id, x.undetermined_variant) not in seen:
                    seen.add((x.species_id, x.undetermined_variant)); trip.species_samples.append(x)
        trip.species_total = trip.display_species_count
    # A species picture opens that observation on its species page (not the bare photo or the YouTube video).
    page_urls = gallery_urls([x for trip in rows for x in trip.species_samples], lang)
    for trip in rows:
        for x in trip.species_samples:
            x.page_url = page_urls.get(x.pk, '')
    plannings = planning_rows(request, lang)
    return render(request, 'observations/trips.html', {'trips':rows, **filters,
        'trips_with_video': [t for t in rows if t.video_cards], 'plannings': plannings,
        'plan_new_url': plan_new_url(request), 'planning_list_url': with_lang(reverse('planning-list'), lang),
        # the state switch: the trips that took place (default) or the trips being planned (?view=planning)
        'planning_view': request.GET.get('view') == 'planning',
        'held_url': with_lang(reverse('dive-trips'), lang), 'planning_url': with_lang(reverse('dive-trips') + '?view=planning', lang)})


def planning_rows(request, lang):
    """The dive trips page's "תכנון מסעות צלילה" section: the open plannings (planned_trips.py), the soonest first, each
    with its place, dates, organizer, comments and links to its discussion in the forum; a series planning (a summary
    trip) carries the plannings of its trips (sub_rows)."""
    from .planned_trips import open_plannings, sub_plannings, date_range_text, planning_page_url
    from .forum import forum_counts, new_comment_url, trip_forum_url
    rows = open_plannings()
    for s in rows:
        s.sub_rows = sub_plannings(s)
    every = rows + [x for s in rows for x in s.sub_rows]
    counts = forum_counts(request.user, every)
    for s in every:
        trip = s.trip
        s.display_title = s.gallery_title(lang) or trip.title
        s.display_place = ' · '.join(x for x in (
            loc(trip.region, lang) if trip.region_id else (loc(trip.country, lang) if trip.country_id else trip.region_name),
            loc(s.site, lang) if s.site_id else (loc(trip.site, lang) if trip.site_id else '')) if x)
        s.date_text = date_range_text(trip)
        s.organizer = full_name_for(s.owner, lang) or s.owner.username
        s.forum_count = counts.get(s.pk, 0)
        s.forum_url = trip_forum_url(trip, lang)        # the trip's own discussion page, without the forum's picker
        s.forum_new_url = new_comment_url(s, lang)
        s.page_url = planning_page_url(trip, lang)
        s.edit_url = sample_edit_url(request, [s])
        s.note = (s.note_en or s.note_he) if lang == 'en' else (s.note_he or s.note_en)
        s.article_links = article_links(trip.articles.all(), lang)      # e.g. the series' schedule
    return rows

def sample_edit_url(request, samples):
    """Edit link for the first of these observations the visitor may edit (a manager: any;
    otherwise their own, not deleted -- edit()'s rule); after saving, back to this page."""
    user = request.user
    if not user.is_authenticated:
        return None
    manager = is_manager(user)
    for sample in samples:
        if manager or (sample.owner_id == user.id and not sample.deleted_at):
            return reverse('observation-edit', args=[sample.pk]) + '?' + urlencode({'next': request.get_full_path()})
    return None


def species_admin_url(user, species):
    """The admin page of this species, for staff who may change species (the species table is edited there)."""
    if user.is_authenticated and user.is_staff and user.has_perm('observations.change_species'):
        return reverse('admin:observations_species_change', args=[species.pk])
    return None


def taxon_admin_url(user, taxon):
    """The admin page of this order / family / genus row, for staff who may change it (names, texts, files are edited there)."""
    model = type(taxon)._meta.model_name
    if user.is_authenticated and user.is_staff and user.has_perm(f'observations.change_{model}'):
        return reverse(f'admin:observations_{model}_change', args=[taxon.pk])
    return None


def gallery_urls(samples, lang):
    """pk -> the public gallery page that shows each of these observations (the species page,
    anchored to the observation, or the genus/family/order page), for those that are actually
    shown there: published, not deleted, and -- for a taxon -- with gallery species under it, so a
    link never leads to a 404."""
    suffix = '?lang=en' if lang == 'en' else ''
    out = {}
    live = [x for x in samples if x.status == Sample.Status.PUBLISHED and not x.deleted_at]
    species_samples = [x for x in live if x.kind == Sample.Kind.SPECIES and x.species_id and x.trip_id and x.trip.year
                       and x.trip.country_id and x.trip.region_id and x.trip.region.sea_id and not x.species_other and not x.site_other]
    if species_samples:
        areas = {(a.species_id, a.country_id, a.sea_id, a.undetermined_variant): a for a in SpeciesArea.objects.filter(
            species_id__in={x.species_id for x in species_samples}).select_related('defining_sample')}
        for x in species_samples:
            area = areas.get((x.species_id, x.trip.country_id, x.trip.region.sea_id, x.undetermined_variant))
            d = area.defining_sample if area else None
            if d and d.status == Sample.Status.PUBLISHED and not d.deleted_at and (d.image or d.video_url):
                out[x.pk] = f'/species/{area.slug}/{suffix}#obs-{x.pk}'
    taxon_samples = [x for x in live if x.kind in (Sample.Kind.GENUS, Sample.Kind.FAMILY, Sample.Kind.ORDER)]
    if taxon_samples:
        areas = gallery_areas()
        genera = {a.taxon_genus.name for a in areas if a.taxon_genus}
        families = {a.taxon_family.name for a in areas if a.taxon_family}
        order_rows = {a.taxon_order.pk: a.taxon_order for a in areas if a.taxon_order}
        order_names = {r.name for r in order_rows.values()}
        base_rows = order_base_rows()
        for x in taxon_samples:
            if x.kind == Sample.Kind.GENUS and x.genus in genera:
                out[x.pk] = f'/genus/{x.genus}/{suffix}'
            elif x.kind == Sample.Kind.FAMILY and x.family in families:
                out[x.pk] = f'/family/{x.family}/{suffix}'
            elif x.kind == Sample.Kind.ORDER:
                row = base_rows.get(x.order) if x.order in order_names else None
                if row:
                    out[x.pk] = reverse('order-page', args=[row.pk]) + suffix
    return out


def species_page(request, slug):
    """Public, server-rendered, individually-URLed page for one species+area (a species
    observed in a given country+sea -- the same unit the gallery already keys a card on,
    since the same species observed in two different areas gets two different defining
    photos/pages there too). Only reachable once the area has a valid published defining
    sample, same rule the gallery feed itself uses to decide whether to show a card at all."""
    lang = get_lang(request)
    try:
        area = get_object_or_404(
            SpeciesArea.objects.select_related('species', 'country', 'sea', 'defining_sample'), slug=slug)
        thumbnail, image_url, video_id = taxon_media(area.defining_sample, lang)
        if not (image_url or video_id):
            raise Http404
        samples = list(area_samples(area).select_related('species', 'trip', 'trip__region', 'site', 'owner', 'owner__profile',
                                                                'spotter__profile', 'trip__spotter__profile').order_by('created_at', 'pk'))
        if not samples:
            raise Http404
    except Http404:
        response = historical_species_redirect(request, slug)
        if response is not None:
            return response
        raise
    order_obj, family_obj, genus_obj = TaxonResolver().resolve(area.species)
    # Every observation's video on the page is the one of the page language (the English version in the English view).
    for s in samples:
        s.show_language_video(lang)

    def taxon_label(obj):
        if not obj:
            return ''
        return (obj.name_en or obj.name) if lang == 'en' else (obj.name_he or obj.name)

    species = area.species
    # Two areas can share one bare catalog species (e.g. "Coryphellina sp.") while the
    # photographer has told them apart with an undetermined_variant letter (see
    # Sample.undetermined_variant / SpeciesArea.undetermined_variant) -- the page's title
    # and headings show that letter too, so the two pages are distinguishable.
    species_label = f'{species.scientific_name} {area.undetermined_variant}'.strip()
    # An observation's own heading only appears when it adds something to the page title
    # (cf./aff./life stage); a plain one would just repeat the h1.
    binomials = known_binomials()
    articles = list(area.species.articles.all())
    for s in samples:
        s.show_name = s.taxon_label != species.scientific_name
        s.name_main, s.name_author, s.name_stage = s.taxon_parts(lang)
        s.note = note_html(s, lang, articles, binomials)
    # The main observation is the area's defining sample (the one behind the hero photo/
    # video); the observations grid below lists only the other ones.
    main_sample = next((s for s in samples if s.pk == area.defining_sample_id), samples[0])
    # ?obs=N: the page's N-th observation takes the main place (hero photo / video, share links) -- a link to one
    # particular observation, e.g. a Facebook post about the second of several (with ?play its video starts by
    # itself). N counts as the page lists them: 1 = the main observation, 2.. = "more observations" in their order
    # (the same on the Mac and on the live site). A number beyond that is tried as an observation id. A number that
    # matches nothing, or an observation without a photo or video, is ignored.
    default_main = main_sample
    page_order = [default_main] + [s for s in samples if s is not default_main]
    for position, s in enumerate(page_order, 1):
        s.position = position
    chosen_obs = None
    obs_param = next((value for key, value in request.GET.items() if key.lower() == 'obs'), '').strip()
    if obs_param.isdigit():
        n = int(obs_param)
        picked = page_order[n - 1] if 1 <= n <= len(page_order) else next((s for s in samples if s.pk == n), None)
        if picked is not None and picked is not default_main and any(taxon_media(picked, lang)[1:]):
            main_sample, chosen_obs = picked, picked.position
            thumbnail, image_url, video_id = taxon_media(picked, lang)
    if is_manager(request.user):
        # The manager's local (Mac) copies: a player for each observation that has one, a red note where a video has none.
        from .local_videos import annotate
        annotate(samples)
    other_samples = [s for s in page_order if s is not main_sample]
    # The page heading names the main observation as identified: with its cf./aff. and life stage ("Phyllidia cf. alyta
    # juv."), as on its photo label; an extra observation shows its own heading only when it differs from the main one.
    title_name, title_stage = species_label, ''
    if main_sample.kind == Sample.Kind.SPECIES and main_sample.species_id == species.pk:
        title_name = f'{main_sample.name_main} {area.undetermined_variant}'.strip()
        title_stage = main_sample.name_stage
    for other in other_samples:
        other.show_name = other.taxon_label != main_sample.taxon_label
    # An editor (a manager, or the observation's owner) opens an extra observation's card at its edit page; the photo /
    # video then opens from a separate link. Everyone else keeps the card opening the photo or video on the page.
    for other in other_samples:
        other.edit_url = sample_edit_url(request, [other])
    # The observations forum (forum.py): an "add a comment" button per observation and, when there are any, a link to
    # the comments this visitor can read.
    from .forum import forum_counts, forum_url, new_comment_url
    comment_counts = forum_counts(request.user, samples)
    for s in samples:
        s.forum_count = comment_counts.get(s.pk, 0)
        s.forum_new_url = new_comment_url(s, lang)
        s.forum_url = forum_url(str(s.pk), lang)
    # The same species observed in other areas (gallery_data.same_species_areas -- the gallery's "species from
    # multiple areas" rule; never for an unmarked "sp."): a card per live area at the foot of the page.
    from .gallery_data import same_species_areas
    other_areas = []
    for other in same_species_areas(area).select_related(
            'species', 'country', 'sea', 'defining_sample').order_by('sea__name', 'country__name', 'undetermined_variant', 'pk'):
        if not any(taxon_media(other.defining_sample)[1:]):
            continue
        annotate_area_cards(other)   # observation count + photo / video marks, as on the gallery card
        if other.observation_count:
            other_areas.append(other)
    annotate_same_species(other_areas, lang)
    if other_areas and is_manager(request.user):
        from .local_videos import annotate_areas
        annotate_areas(other_areas)
    def pick(he, en):
        # The current language's text, falling back to the other language when it's blank.
        return (en or he) if lang == 'en' else (he or en)

    en = lang == 'en'
    info = {
        'identification': pick(species.identification_he, species.identification_en),
        'similar': pick(species.similar_species_he, species.similar_species_en),
        'habitat': pick(species.habitat, species.habitat_en),
        'food': pick(species.food, species.food_en),
        'native_range': pick(species.native_range_he, species.native_range_en),
        'route': pick(species.introduction_route_he, species.introduction_route_en),
        'status': pick(species.med_status_he, species.med_status_en),
        'first_place': pick(species.first_record_place_he, species.first_record_place_en),
        'last_place': pick(species.last_record_place_he, species.last_record_place_en),
    }
    # Short values for the quick-facts row under the name.
    def num(value):
        return str(int(value)) if value == value.to_integral_value() else str(value.normalize())
    unit = 'mm' if en else 'מ״מ'
    size_short = ''
    if species.size_from is not None and species.size_to is not None:
        size_short = f'\u2066{num(species.size_from)}–{num(species.size_to)}\u2069 {unit}'
    elif species.size_from is not None or species.size_to is not None:
        size_short = f'{num(species.size_from if species.size_from is not None else species.size_to)} {unit}'
    if species.size_max is not None and (species.size_to is None or species.size_max > species.size_to):
        size_short += (' · ' if size_short else '') + (f'max {num(species.size_max)} {unit}' if en else f'עד {num(species.size_max)} {unit}')
    m = 'm' if en else 'מ׳'
    if species.depth_min is not None and species.depth_max is not None:
        depth_short = f'\u2066{species.depth_min}–{species.depth_max}\u2069 {m}'   # LRI..PDI: keep '0–35' in order inside Hebrew text
    elif species.depth_max is not None:
        depth_short = (f'to {species.depth_max} {m}' if en else f'עד {species.depth_max} {m}')
    else:
        depth_short = f'{species.depth_min} {m}' if species.depth_min is not None else ''
    sources = parse_sources(species.sources)
    # A common name is shown only in its own language (no Hebrew name in the English view).
    common_name = species.name_en if lang == 'en' else species.name_he
    description = (species.description_en or species.description_he) if lang == 'en' else (species.description_he or species.description_en)
    place = seo_text.area_label(area, lang, seo_text.multi_sea_country_ids())
    meta_title = seo_text.species_title(species_label, common_name, place)
    meta_description = (description or seo_text.species_description(
        species_label, common_name, taxon_label(family_obj), taxon_label(order_obj), len(samples), place, lang,
        migrant=species.is_migrant and seo_text.is_mediterranean(area), migrant_year=species.first_observed_year))
    return render(request, 'observations/species_page.html', {
        'article_links': article_links(articles, lang, binomials, species=area.species, user=request.user),
        'note': note_html(area, lang, articles, binomials),
        'can_copy_image': is_manager(request.user),
        'meta_title': meta_title, 'meta_description': meta_description, 'place_label': place,
        'area': area, 'species': species, 'species_label': species_label, 'samples': samples,
        'title_name': title_name, 'title_stage': title_stage,
        'main_sample': main_sample, 'other_samples': other_samples, 'other_areas': other_areas,
        'info': info, 'size_short': size_short, 'depth_short': depth_short, 'sources': sources,
        'image_url': image_url, 'video_id': video_id, 'thumbnail': thumbnail,
        # ?play (e.g. a link shared on Facebook): the main video starts by itself. Browsers allow that only muted.
        'autoplay': any(key.lower() == 'play' for key in request.GET) and bool(video_id),   # ?play, ?play=1, ?Play=1
        'chosen_obs': chosen_obs,
        'taxon_order': order_obj, 'taxon_family': family_obj, 'taxon_genus': genus_obj,
        'gallery_url': gallery_up_url('genus', genus_obj.pk) if genus_obj else gallery_up_url('family', family_obj.pk) if family_obj
                       else gallery_up_url('order', area.species.order or ''),
        'taxon_order_label': taxon_label(order_obj), 'taxon_family_label': taxon_label(family_obj),
        'taxon_genus_label': taxon_label(genus_obj),
        'common_name': common_name, 'description': description, 'size_text': species.size_text(lang),
        'canonical_url': request.build_absolute_uri(request.path),
        'edit_url': sample_edit_url(request, [main_sample] + other_samples),
        'species_admin_url': species_admin_url(request.user, species),
    })


def _article_response(request, field_file, label, content_type='application/pdf', filename=None):
    """Streams an article PDF. The browser must re-check with the server each time (no-cache + ETag):
    a replaced file keeps the same address (.../article.pdf), so a plain max-age would keep showing the
    old PDF for up to the cache lifetime. An unchanged file costs only a 304."""
    try:
        stat = field_file.storage.get_modified_time(field_file.name), field_file.size
    except (OSError, NotImplementedError, ValueError):
        stat = None
    etag = '"%s"' % hashlib.md5(('%s|%s' % (field_file.name, stat)).encode('utf-8')).hexdigest()
    headers = {'ETag': etag, 'Cache-Control': 'public, no-cache'}
    if request.headers.get('If-None-Match') == etag:
        response = HttpResponseNotModified()
        for key, value in headers.items():
            response[key] = value
        return response
    response = FileResponse(field_file.open('rb'), content_type=content_type)
    for key, value in headers.items():
        response[key] = value
    response['Content-Disposition'] = 'inline; filename="%s"' % (filename or '%s.pdf' % label).replace('"', "'")
    return response


def parse_sources(text):
    """One entry per non-empty line of a "sources" text field: a link (labelled by its host)
    when the line is a URL, otherwise plain text -- shared by the species and genus pages."""
    from urllib.parse import urlparse
    sources = []
    for line in (text or '').splitlines():
        line = line.strip()
        if line:
            host = urlparse(line).netloc.removeprefix('www.') if line.startswith('http') else ''
            sources.append({'url': line if host else '', 'label': host or line})
    return sources


def genus_page(request, name):
    """Public, server-rendered page for one genus -- the genus-level analogue of
    species_page above, keyed directly by TaxonGenus.name (already unique, and a plain
    single Latin word, so no separate slug field is needed the way SpeciesArea has one).
    Shows every species observed in this genus (across all its areas), each linking to its
    own species page. Only reachable once the genus has a valid defining sample with media,
    the same rule species_page uses."""
    genus = get_object_or_404(
        TaxonGenus.objects.select_related('family', 'family__order', 'defining_sample'), name=name)
    resolver = TaxonResolver()
    areas = []
    for area in SpeciesArea.objects.select_related(
            'species', 'country', 'sea', 'defining_sample', 'defining_sample__trip', 'defining_sample__trip__region',
            'defining_sample__spotter__profile', 'defining_sample__trip__spotter__profile'
    ).order_by('species__scientific_name'):
        defining = area.defining_sample
        if not defining or defining.status != 'published' or defining.deleted_at or not (defining.image or defining.video_url):
            continue  # same gate species_page/catalog.js use -- an area only counts once it can actually show something
        _, _, genus_obj = resolver.resolve(area.species)
        if genus_obj and genus_obj.pk == genus.pk:
            annotate_area_cards(area)   # observation count (as the gallery card) + photo / video marks
            if area.observation_count:  # an area with no observations of its own left is not shown (gallery_data.area_is_live)
                areas.append(area)
    if not areas:
        raise Http404
    from .defining import display_sample
    lang = get_lang(request)
    thumbnail, image_url, video_id = taxon_hero_media(display_sample(genus), areas, lang)
    annotate_same_species(areas, lang)   # yellow count on a species also observed in other areas
    focus = genus_page_focus(request, areas)
    from .gallery_data import group_area_cards
    if focus:   # one card per species, with an "N areas" button (gallery_data.group_area_cards)
        focus['areas'], focus['others'] = group_area_cards(focus['areas'], lang), group_area_cards(focus['others'], lang)
    else:
        areas = group_area_cards(areas, lang)

    def taxon_label(obj):
        if not obj:
            return ''
        return (obj.name_en or obj.name) if lang == 'en' else (obj.name_he or obj.name)

    taxon_family = genus.family
    taxon_order = taxon_family.order if (taxon_family and taxon_family.order_id) else None
    common_name = genus.name_en if lang == 'en' else genus.name_he
    description = (genus.description_en or genus.description_he) if lang == 'en' else (genus.description_he or genus.description_en)
    if is_manager(request.user):
        from .local_videos import annotate_areas
        annotate_areas(areas)   # the manager's red ▶ on a card whose video has no local copy
    return render(request, 'observations/genus_page.html', {
        'genus': genus, 'areas': focus['areas'] if focus else areas,
        'filtered': bool(focus), 'filter_trip': focus['trip'] if focus else None,
        'other_areas': focus['others'] if focus else [],
        'image_url': image_url, 'video_id': video_id, 'thumbnail': thumbnail,
        'taxon_order': taxon_order, 'taxon_family': taxon_family,
        'gallery_url': gallery_up_url('genus', genus.pk),
        'order_trail': order_trail(
            (TaxonOrder.objects.filter(name=taxon_order.name, superfamily=taxon_family.superfamily).first() if taxon_order and taxon_family.superfamily else None) or taxon_order,
            lang),
        'taxon_order_label': taxon_label(taxon_order), 'taxon_family_label': taxon_label(taxon_family),
        'common_name': common_name, 'description': description,
        'article_links': article_links(genus.articles.all(), lang),
        'identification': (genus.identification_en or genus.identification_he) if lang == 'en' else (genus.identification_he or genus.identification_en),
        'identification_caption': (genus.identification_caption_en or genus.identification_caption) if lang == 'en' else (genus.identification_caption or genus.identification_caption_en),
        **genus_identification_context(genus, lang),
        'sources': parse_sources(genus.sources),
        'canonical_url': request.build_absolute_uri(request.path),
        'edit_url': taxon_edit_url(request, Sample.Kind.GENUS, genus),
        'taxon_admin_url': taxon_admin_url(request.user, genus),
    })


GENUS_FOCUS_LIMIT = 1000   # ids read from one query parameter, at most


def _id_list(value):
    """The positive integers in a comma-separated query value ('12,45,x' -> [12, 45]); junk is ignored."""
    out = []
    for part in (value or '').split(',')[:GENUS_FOCUS_LIMIT]:
        part = part.strip()
        if part.isdigit() and int(part) > 0:
            out.append(int(part))
    return out


def genus_page_focus(request, areas):
    """The gallery's filter, carried to the genus page. A genus card clicked in a filtered gallery view
    (a dive trip, region, site, photographer, year, area, search...) opens the genus page with
    ?areas=<SpeciesArea ids>&samples=<observation ids>[&trip=<trip id>] (dist/app.js, genusPageHref):
    the page then shows those species first, each card with the matching observation's photo and the
    matching observations' count -- as on the gallery's species cards -- and the genus's other
    species after them as small cards. None when there is no (still valid) filter, so the page
    shows every species as usual.
    Returns {'areas': [...], 'others': [...], 'trip': DiveTrip or None}."""
    wanted = set(_id_list(request.GET.get('areas')))
    if not wanted:
        return None
    chosen = [area for area in areas if area.pk in wanted]
    if not chosen:
        return None   # a stale link (the species moved away): the whole genus, as without a filter
    sample_ids = set(_id_list(request.GET.get('samples')))
    for area in chosen:
        if not sample_ids:
            break
        # the area's observations that match the filter; the whole area when none of them is in the list
        # (scopedSamples in app.js narrows the same way: only when that leaves something)
        scoped = list(area_samples(area).filter(pk__in=sample_ids).order_by('created_at', 'pk'))
        if not scoped:
            continue
        area.card_sample = scoped[0]
        area.observation_count = len(scoped)
        area.has_photo = any(s.image for s in scoped)
        area.has_video = any(s.video_url for s in scoped)
        if not (area.has_photo or area.has_video):
            area.has_photo = True
    trip_ids = _id_list(request.GET.get('trip'))
    trip = DiveTrip.objects.filter(pk=trip_ids[0]).first() if trip_ids else None
    return {'areas': chosen, 'others': [area for area in areas if area.pk not in wanted], 'trip': trip}


def genus_identification_context(genus, lang):
    """What the genus page's identification box shows in `lang`: the file of that language, else the other one."""
    code = genus.identification_code(lang)
    if not code:
        return {'identification_url': ''}
    return {'identification_url': genus.identification_open_url(code),
            'identification_preview_url': genus.identification_preview_url(code),
            'identification_is_image': genus.identification_is_image_in(code)}


def gallery_up_url(level, key):
    """The page's "back to the gallery": the gallery's taxonomic view one rank above this taxon (dist/app.js, ?up=),
    on top of the view the visitor left (?restore=1)."""
    from urllib.parse import quote
    return f'/?restore=1&up={quote(f"{level}:{key}", safe=":")}' if key else '/?restore=1'


def taxon_hero_media(defining_sample, areas, lang='he'):
    """(thumbnail, image_url, video_id) for a taxon page's hero: the taxon's own observation, else
    its defining sample (see defining.display_sample), when it has a photo/video, otherwise the first of its species' defining samples
    that does -- so a genus/family/order page never 404s just for lacking its own media. The video is the page language's."""
    media = taxon_media(defining_sample, lang)
    if media[1] or media[2]:
        return media
    for area in areas:
        media = taxon_media(area.defining_sample, lang)
        if media[1] or media[2]:
            return media
    return '', '', ''


def gallery_areas():
    """Every SpeciesArea the gallery shows (published defining sample with a photo or video),
    each with its resolved (order, family, genus) and observation count attached -- shared by
    the order and family pages (and the home page, the sitemap, the genus fallback).
    Kept for CATALOG_CACHE_SECONDS with the catalogue (observations/catalog_cache.py, emptied by any save): a crawler
    walking the family / order pages made every page rebuild it (28/12/2026, a 100% CPU minute). Each call gets its own
    copies (the local-memory cache stores a pickle), so callers may annotate them freely."""
    from .catalog_cache import cached_value
    return cached_value('seaslugs-gallery-areas', _build_gallery_areas)


def _build_gallery_areas():
    resolver = TaxonResolver()
    out = []
    for area in SpeciesArea.objects.select_related(
            'species', 'country', 'sea', 'defining_sample', 'defining_sample__trip', 'defining_sample__trip__region',
            'defining_sample__spotter__profile', 'defining_sample__trip__spotter__profile'
    ).order_by('species__scientific_name'):
        defining = area.defining_sample
        if not defining or defining.status != 'published' or defining.deleted_at or not (defining.image or defining.video_url):
            continue
        area.taxon_order, area.taxon_family, area.taxon_genus = resolver.resolve(area.species)
        annotate_area_cards(area)
        if area.observation_count:  # see gallery_data.area_is_live
            out.append(area)
    return out


def taxon_edit_url(request, kind, taxon):
    """Link to the edit page of the order/family/genus observation behind this taxon page, for
    a visitor who may edit it -- a manager (any observation) or the observation's own owner
    (not deleted), exactly edit()'s rule. The taxon's defining sample comes first, then the
    newest other observation of that kind and name; failing that, for a manager, a new observation of
    that kind and name. None otherwise. After saving, the edit page returns to this page."""
    user = request.user
    if not user.is_authenticated:
        return None
    field = {Sample.Kind.ORDER: 'order', Sample.Kind.FAMILY: 'family', Sample.Kind.GENUS: 'genus'}[kind]
    candidates = [taxon.defining_sample] if taxon.defining_sample_id else []
    candidates += list(Sample.objects.filter(kind=kind, deleted_at__isnull=True, **{field: taxon.name}).order_by('-created_at', '-pk'))
    manager = is_manager(user)
    for sample in candidates:
        if sample.kind == kind and getattr(sample, field) == taxon.name and (manager or (sample.owner_id == user.id and not sample.deleted_at)):
            return reverse('observation-edit', args=[sample.pk]) + '?' + urlencode({'next': request.get_full_path()})
    # No observation of this taxon yet: a manager gets a new one with its kind and name filled in
    # (its picture, until it has its own, is borrowed from an observation one level below).
    if manager:
        return reverse('observation-new') + '?' + urlencode({'kind': kind, 'name': taxon.name, 'next': request.get_full_path()})
    return None


def _taxon_page(request, rank, obj, areas, children, parent, parent_url, trail=()):
    lang = get_lang(request)
    pick = lambda he, en: (en or he) if lang == 'en' else (he or en)
    from .defining import display_sample
    thumbnail, image_url, video_id = taxon_hero_media(display_sample(obj), areas, lang)
    annotate_same_species(areas, lang)   # yellow count on a species also observed in other areas
    if is_manager(request.user):
        from .local_videos import annotate_areas
        annotate_areas(areas)   # the manager's red ▶ on a card whose video has no local copy
    from .gallery_data import group_area_cards
    areas = group_area_cards(areas, lang)   # one card per species, with an "N areas" button
    sub = getattr(obj, 'sub_order', '') or getattr(obj, 'sub_family', '')
    below_order = rank == 'order' and bool(obj.sub_order or obj.superfamily)     # a sub-order or a superfamily row
    return render(request, 'observations/taxon_page.html', {
        'rank': rank, 'taxon': obj, 'latin_name': ' — '.join(p for p in (obj.name, obj.sub_order, obj.superfamily) if p) if rank == 'order' else (f'{obj.name} — {sub}' if sub else obj.name),
        # Names only in the page's own language; otherwise the Latin name stands alone.
        'common_name': obj.name_en if lang == 'en' else obj.name_he,
        'description': pick(obj.description_he, obj.description_en),
        'article_links': article_links(obj.articles.all(), lang),
        'identification': pick(obj.identification_he, obj.identification_en),
        'sources': [line.strip() for line in obj.sources.splitlines() if line.strip()],
        'areas': areas, 'children': children,
        'parent_label': ((parent.name_en if lang == 'en' else parent.name_he) or parent.name) if parent else '',
        'parent_url': parent_url,
        'trail': list(trail),
        'gallery_url': gallery_up_url('family', obj.pk) if rank == 'family'
                       else gallery_up_url(obj.rank, {'order': obj.name, 'suborder': obj.sub_order, 'superfamily': obj.superfamily}.get(obj.rank, '')),
        # What this page is: order / suborder / superfamily (a row of the orders table) or family.
        'level': obj.rank if rank == 'order' else rank,
        'children_title': children_title(children) if children else '',
        'image_url': image_url, 'video_id': video_id, 'thumbnail': thumbnail,
        'canonical_url': request.build_absolute_uri(request.path),
        # An order observation belongs to the whole order (its name has no sub-order), so a sub-order's or
        # superfamily's page offers no "edit observation": saving it would change the whole order's page, not this one.
        'edit_url': None if below_order else taxon_edit_url(request, getattr(Sample.Kind, rank.upper()), obj),
        'taxon_admin_url': taxon_admin_url(request.user, obj),
        **_taxon_keys_context(rank, obj, lang),
    })


def _rows_with_pages(gallery):
    """pks of the orders-table rows that have a public page, from one gallery list (order_row_areas' rule,
    without rebuilding the gallery for every row)."""
    bases = order_base_rows()
    pks = set()
    for row in TaxonOrder.objects.all():
        mine = [a for a in gallery if a.taxon_order and a.taxon_order.name == row.name]
        if row.rank == TaxonOrder.Rank.SUPERFAMILY:
            mine = [a for a in mine if a.taxon_family and a.taxon_family.superfamily == row.superfamily]
        elif not (bases.get(row.name) is not None and bases[row.name].pk == row.pk):
            mine = [a for a in mine if a.taxon_order.pk == row.pk]
        if mine:
            pks.add(row.pk)
    return pks


def _taxon_keys_context(rank, obj, lang):
    """The key to families and the row of all orders on an order's own page, the key to genera on a family page,
    and the nudibranch tree on the Nudibranchia page (taxon_keys.py; data in observations/data/taxon_keys.json)."""
    from .taxon_keys import build_key, family_key_couplets, gallery_names, genus_key_couplets, order_tree, orders_panel
    is_base_order = rank == 'order' and not obj.sub_order and not obj.superfamily
    if not (is_base_order or rank == 'family'):
        return {}
    gallery = gallery_areas()
    families, genera = gallery_names(gallery)
    if rank == 'family':
        return {'taxon_key': build_key(genus_key_couplets(obj.name), 'genus', genera, lang, 'key')}
    context = {'taxon_key': build_key(family_key_couplets(obj.name), 'family', families, lang, 'key')}
    with_pages = _rows_with_pages(gallery)
    suffix = '?lang=en' if lang == 'en' else ''
    rows = {(r.name, r.sub_order, r.superfamily): r for r in TaxonOrder.objects.all()}
    row_url = lambda r: reverse('order-page', args=[r.pk]) + suffix if r.pk in with_pages else ''
    context['taxon_orders'] = orders_panel(lang, rows, row_url, obj.name)
    if obj.name == 'Nudibranchia':
        context['taxon_tree'] = order_tree(lang, rows, row_url, families)
    return context


def _child_list(areas, attr, url_name, lang):
    """[{label, latin, url, count, species}] for the distinct families/genera under a taxon, in
    taxonomic order, each with the number of species cards (observations) it holds and of distinct species."""
    seen = {}
    for area in areas:
        child = getattr(area, attr)
        if child is None:
            continue
        entry = seen.setdefault(child.pk, {'obj': child, 'count': 0, 'species': set()})
        entry['count'] += 1
        entry['species'].add(area.species_id)
    out = []
    for entry in sorted(seen.values(), key=lambda e: ((e['obj'].taxonomic_order or '~'), e['obj'].name)):
        obj = entry['obj']
        common = (obj.name_en if lang == 'en' else obj.name_he) or ''
        out.append({'kind': 'genus' if url_name == 'genus-page' else 'family', 'latin': obj.name, 'common': common, 'count': entry['count'],
                    'species': len(entry['species']), 'url': reverse(url_name, args=[obj.name])})
    return out


def _attach_defining_previews(rows):
    """item.defining_preview: for an order / family / genus observation with no photo or video of its own, the
    observation whose photo its taxon page shows instead (the row's defining sample) -- the list shows it small,
    labelled as such, so an empty library observation isn't a blank card."""
    from .defining import display_sample, own_kind_samples
    empty = [r for r in rows if r.kind in ('order', 'family', 'genus') and not r.image and not r.video_url]
    if not empty: return
    own = own_kind_samples(); bases = None; cache = {}
    for item in empty:
        key = (item.kind, {'order': item.order, 'family': item.family, 'genus': item.genus}[item.kind])
        if not key[1]: continue
        if key not in cache:
            if item.kind == 'genus': row = TaxonGenus.objects.filter(name=key[1]).select_related('defining_sample').first()
            elif item.kind == 'family':
                row = TaxonFamily.objects.filter(name=key[1]).order_by('sub_family', 'pk').select_related('defining_sample').first()
            else:
                bases = order_base_rows() if bases is None else bases; row = bases.get(key[1])
            shown = display_sample(row, own) if row else None
            cache[key] = shown if shown and shown.pk != item.pk and shown.image and not shown.deleted_at else None
        item.defining_preview = cache[key]


def order_base_rows():
    """{order name: the TaxonOrder row that stands for the whole order} -- the order's own row (no sub-order,
    no superfamily), else the first of its sub-order rows in taxonomic order. The order's public page is the
    page of this row, and it holds every species of the order, not just those of one sub-order."""
    out = {}
    for row in TaxonOrder.objects.filter(superfamily='').select_related('defining_sample'):
        current = out.get(row.name)
        if current is None or (row.sub_order == '' and current.sub_order != ''):
            out[row.name] = row
    return out


def row_label(row, lang):
    """The name a row of the orders table goes by in this language: its own common name, else its Latin one."""
    return (row.name_en if lang == 'en' else row.name_he) or row.own_name


def order_trail(row, lang, include_self=True):
    """The levels above a page that sits in the orders table (or under it), outermost first: the whole
    order, then the sub-order, then the superfamily -- as far as `row` has them. [{'kind': 'order' |
    'suborder' | 'superfamily', 'label', 'url'}]. `include_self` False leaves `row` itself out."""
    if row is None:
        return []
    rows = {(r.sub_order, r.superfamily): r for r in TaxonOrder.objects.filter(name=row.name)}
    base = order_base_rows().get(row.name)
    chain = []
    if base is not None and base.pk != row.pk:
        chain.append(base)
    sub_row = rows.get((row.sub_order, '')) if row.sub_order else None
    if sub_row is not None and sub_row.pk != row.pk and sub_row.pk not in {c.pk for c in chain}:
        chain.append(sub_row)
    if include_self:
        chain.append(row)
    return [{'kind': r.rank, 'label': row_label(r, lang), 'url': reverse('order-page', args=[r.pk])} for r in chain]


def row_children(row, areas, lang):
    """The next level down from a page of the orders table: its sub-orders / superfamilies (rows of the same
    table) and the families that sit directly under it. [{'kind', 'latin', 'common', 'count', 'url'}]."""
    rows = {(r.sub_order, r.superfamily): r for r in TaxonOrder.objects.filter(name=row.name)}
    seen = {}
    for area in areas:
        family, order = area.taxon_family, area.taxon_order
        sub = order.sub_order if order else ''
        superfamily = family.superfamily if family else ''
        child = None
        if row.rank == TaxonOrder.Rank.ORDER:
            child = rows.get((sub, '')) if sub else None
            if child is None and superfamily:
                child = rows.get((sub, superfamily))
        elif row.rank == TaxonOrder.Rank.SUBORDER and superfamily:
            child = rows.get((row.sub_order, superfamily))
        if child is None and family is not None:
            child = family
        if child is None:
            continue
        entry = seen.setdefault(child, {'obj': child, 'count': 0, 'species': set()})
        entry['count'] += 1
        entry['species'].add(area.species_id)
    out = []
    for entry in sorted(seen.values(), key=lambda e: (isinstance(e['obj'], TaxonFamily), e['obj'].taxonomic_order or '~', str(e['obj']))):
        obj = entry['obj']
        if isinstance(obj, TaxonFamily):
            kind, latin, url = 'family', obj.name, reverse('family-page', args=[obj.name])
        else:
            kind, latin, url = obj.rank, obj.own_name, reverse('order-page', args=[obj.pk])
        out.append({'kind': kind, 'latin': latin, 'count': entry['count'], 'species': len(entry['species']), 'url': url,
                    'common': (obj.name_en if lang == 'en' else obj.name_he) or ''})
    return out


CHILDREN_TITLES = {'family': 'משפחות', 'suborder': 'תתי-סדרות', 'superfamily': 'על-משפחות', 'genus': 'סוגים'}


def children_title(children):
    kinds = {c['kind'] for c in children}
    return CHILDREN_TITLES[next(iter(kinds))] if len(kinds) == 1 else 'קבוצות טקסונומיות'


# Ids of the informal Nudibranchia group rows that migration 0065 deleted; their old public pages
# live on in the page of the whole order.
RETIRED_NUDIBRANCHIA_GROUP_IDS = {14, 16, 17}


def order_row_areas(order):
    """The gallery species cards of a row of the orders table: the whole order's for the order's own row, a
    sub-order's own, a superfamily's through its families. Empty when the row has no public page."""
    base = order_base_rows().get(order.name)
    gallery = [a for a in gallery_areas() if a.taxon_order and a.taxon_order.name == order.name]
    if order.rank == TaxonOrder.Rank.SUPERFAMILY:
        return [a for a in gallery if a.taxon_family and a.taxon_family.superfamily == order.superfamily]
    if base is not None and base.pk == order.pk:
        return gallery
    return [a for a in gallery if a.taxon_order.pk == order.pk]


def order_page(request, pk):
    """Public page for one row of the orders table -- an order, a sub-order or a superfamily. The page of
    an order's own row (see order_base_rows) is the page of the whole order: every gallery species whose
    order has that name, whichever sub-order it sits in. A sub-order's page shows just its own species; a
    superfamily's the species of its families."""
    order = TaxonOrder.objects.select_related('defining_sample').filter(pk=pk).first()
    if order is None:
        base_nudibranchia = order_base_rows().get('Nudibranchia')
        if pk in RETIRED_NUDIBRANCHIA_GROUP_IDS and base_nudibranchia is not None:
            return redirect('order-page', pk=base_nudibranchia.pk, permanent=True)
        raise Http404
    areas = order_row_areas(order)
    if not areas:
        raise Http404
    lang = get_lang(request)
    children = row_children(order, areas, lang)
    return _taxon_page(request, 'order', order, areas, children, None, '', trail=order_trail(order, lang, include_self=False))


def family_page(request, name):
    """Public page for one family, keyed by name (the rare sub_family rows of one family are
    shown together): description, identification, its genera and every gallery species."""
    families = list(TaxonFamily.objects.select_related('order', 'defining_sample').filter(name=name))
    ids = {f.pk for f in families}
    areas = [a for a in gallery_areas() if a.taxon_family and a.taxon_family.pk in ids] if families else []
    if not areas:
        # a retired family's old address leads to the family that holds its genera now (species_redirects)
        from .species_redirects import historical_family_redirect
        response = historical_family_redirect(request, name)
        if response is not None:
            return response
        raise Http404
    family = next((f for f in families if not f.sub_family), families[0])
    children = _child_list(areas, 'taxon_genus', 'genus-page', get_lang(request))
    order = family.order or areas[0].taxon_order
    # Up from a family: its superfamily when that has a row in the orders table, else its sub-order / order.
    parent = order
    if order is not None and family.superfamily:
        parent = TaxonOrder.objects.filter(name=order.name, superfamily=family.superfamily).first() or order
    return _taxon_page(request, 'family', family, areas, children, order,
                       reverse('order-page', args=[order.pk]) if order else '', trail=order_trail(parent, get_lang(request)))


def genus_identification(request, name, lang='he'):
    """Streams a genus' identification file in `lang` (a PDF or an image -- see TaxonGenus.
    identification_file / identification_file_en), inline, with the content type its extension implies."""
    import mimetypes
    genus = get_object_or_404(TaxonGenus, name=name)
    file = genus.identification_file_in(lang) if lang in TaxonGenus.IDENTIFICATION_SUFFIX else None
    if not file:
        raise Http404
    content_type = mimetypes.guess_type(file.name)[0] or 'application/octet-stream'
    extension = file.name.rsplit('.', 1)[-1].lower()
    suffix = '' if lang == 'he' else '-' + lang
    return _article_response(request, file, genus.name, content_type, '%s-identification%s.%s' % (genus.name, suffix, extension))


def genus_identification_preview(request, name, lang):
    """The preview of a genus' identification file in `lang`: the chosen page of a PDF (made now if it was
    never made), the image itself for an image, a document icon when the PDF cannot be rendered."""
    from .article_thumbs import ensure_identification_thumbnail
    from .articles import DOCUMENT_ICON
    genus = get_object_or_404(TaxonGenus, name=name)
    if lang not in TaxonGenus.IDENTIFICATION_SUFFIX or not genus.identification_file_in(lang):
        raise Http404
    if genus.identification_is_image_in(lang):
        return genus_identification(request, name, lang)
    thumb = ensure_identification_thumbnail(genus, lang)
    if thumb is None:
        response = HttpResponse(DOCUMENT_ICON, content_type='image/svg+xml')
        response['Cache-Control'] = 'public, no-cache'
        return response
    return _article_response(request, thumb, genus.name, content_type='image/jpeg', filename=f'{genus.name}-identification-{lang}.jpg')

SORT_OPTIONS = {
    'newest': ('-created_at',),
    'oldest': ('created_at',),
    'trip_desc': ('-trip__year', '-trip__month', '-created_at'),
    'trip_asc': ('trip__year', 'trip__month', 'created_at'),
    'species': ('species__scientific_name', '-created_at'),
}

# (value, {lang: label}) -- ordered as they should appear in the sort dropdown.
SORT_LABELS = [
    ('newest', {'he': 'החדש ביותר', 'en': 'Newest first'}),
    ('oldest', {'he': 'הישן ביותר', 'en': 'Oldest first'}),
    ('trip_desc', {'he': 'תאריך מסע (חדש לישן)', 'en': 'Trip date (newest first)'}),
    ('trip_asc', {'he': 'תאריך מסע (ישן לחדש)', 'en': 'Trip date (oldest first)'}),
    ('species', {'he': 'שם המין (א-ת)', 'en': 'Species name (A–Z)'}),
]

# Sample.Status has no admin-editable bilingual reference table the way Sample.Kind
# does (SampleKind) -- just two fixed values, so a plain dict is enough.
STATUS_LABELS = {
    'pending': {'he': 'ממתינה לאישור', 'en': 'Pending approval'},
    'published': {'he': 'מפורסמת', 'en': 'Published'},
}


@login_required
def listing(request):
    from django.contrib.auth import get_user_model

    def as_int(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    manager = is_manager(request.user)
    visible = Sample.objects.all() if manager else Sample.objects.filter(deleted_at__isnull=True, owner=request.user)
    rows = visible.select_related('species', 'trip', 'trip__country', 'trip__region', 'site', 'owner', 'owner__profile',
                                  'spotter__profile', 'trip__spotter__profile')
    if request.GET.get('mine') and request.user.is_authenticated:
        rows = rows.filter(owner=request.user)
    get = request.GET
    if get.get('kind') in dict(Sample.Kind.choices):
        rows = rows.filter(kind=get['kind'])
    if get.get('status') in ('pending', 'published'):
        rows = rows.filter(status=get['status'])
    country_id = as_int(get.get('country'))
    if country_id is not None:
        rows = rows.filter(trip__country_id=country_id)
    region_id = as_int(get.get('region'))
    if region_id is not None:
        rows = rows.filter(trip__region_id=region_id)
    year = as_int(get.get('year'))
    if year is not None:
        rows = rows.filter(trip__year=year)
    # order/family/genus/photographer/owner are typed into free-text autocomplete fields
    # (some have hundreds of possible values, so a <select> isn't practical) -- icontains
    # keeps a partial or not-quite-exact typed value still useful as a search. A SPECIES-kind
    # sample carries its order/family/genus both through the linked Species row and in its own
    # order/family/genus fields (see Sample.sync_taxonomy); an ORDER/FAMILY/GENUS-kind sample
    # IS the taxon itself and has no linked Species, only those own fields -- so each search
    # matches both, or the sample defining the searched-for taxon would never show up in its
    # own search.
    if get.get('order'):
        rows = rows.filter(Q(species__order__icontains=get['order']) | Q(order__icontains=get['order']))
    if get.get('family'):
        rows = rows.filter(Q(species__family__icontains=get['family']) | Q(family__icontains=get['family']))
    if get.get('genus'):
        rows = rows.filter(Q(species__genus__icontains=get['genus']) |
                            # A handful of species have a blank genus column even though
                            # their scientific name clearly starts with one (e.g. "Cyerce
                            # basi" with genus='') -- see the same fallback in config.views'
                            # resolve_taxon_chain. Without it, a genus search would never
                            # find that species' own sample at all.
                            Q(species__genus='', species__scientific_name__istartswith=get['genus']) |
                            Q(genus__icontains=get['genus']))
    if get.get('photographer'):
        # The photographer of an observation is its owner (see Sample.photographer_name).
        # Match the typed text against owners' Hebrew name, English name or username.
        term = get['photographer'].strip().casefold()
        matching = [u.pk for u in get_user_model().objects.select_related('profile')
                    if term in full_name_for(u, 'he').casefold() or term in full_name_for(u, 'en').casefold()
                    or term in u.get_username().casefold()]
        rows = rows.filter(owner__in=matching)
    if manager and get.get('owner'):
        rows = rows.filter(owner__username__icontains=get['owner'])
    sort = get.get('sort') if get.get('sort') in SORT_OPTIONS else 'species'
    rows = rows.order_by(*SORT_OPTIONS[sort])

    def options(field, **extra):
        # .order_by() clears Sample's default Meta.ordering (-created_at) before the
        # values_list/distinct -- otherwise Django silently adds created_at to the
        # SELECT DISTINCT columns (needed to support the implicit ORDER BY), which
        # defeats distinct() and produces duplicate option values in the dropdowns.
        return sorted(v for v in visible.filter(**extra).exclude(**{field: ''}).order_by().values_list(field, flat=True).distinct() if v)

    def photographer_options(page_lang):
        credited = set(visible.order_by().values_list('owner', flat=True))
        users = get_user_model().objects.select_related('profile').filter(pk__in=credited)
        return sorted({name for name in (full_name_for(u, page_lang) for u in users) if name})

    present_statuses = set(visible.order_by().values_list('status', flat=True).distinct())

    lang = get_lang(request)
    # SampleKind is the admin-editable bilingual reference table for Sample.Kind, but it's
    # only populated once build_taxonomy_tables has run -- fall back to the static
    # KIND_EN_NAMES/TextChoices labels (never the raw code) so a fresh install still shows
    # sensible English text.
    kind_db_labels = {sk.code: sk for sk in SampleKind.objects.all()}
    def kind_label(code, he_label):
        sk = kind_db_labels.get(code)
        if lang == 'en':
            return (sk.name_en if sk and sk.name_en else '') or KIND_EN_NAMES.get(code) or he_label
        return (sk.name if sk and sk.name else '') or he_label
    kind_label_lookup = {code: kind_label(code, he_label) for code, he_label in Sample.Kind.choices}
    status_label_lookup = {code: labels[lang] for code, labels in STATUS_LABELS.items()}

    rows = list(rows.select_related('trip', 'trip__region'))
    by_pk = {r.pk: r for r in rows}
    for pk_, url_ in gallery_urls(rows, lang).items():
        by_pk[pk_].gallery_url = url_
    _attach_defining_previews(rows)

    context = {
        'observations': rows,
        'manager': manager,
        'sort': sort,
        'filters': get,
        'kind_label_lookup': kind_label_lookup,
        'status_label_lookup': status_label_lookup,
        'sort_options': [(v, labels[lang]) for v, labels in SORT_LABELS],
        # A filter whose data holds only zero or one distinct value is never useful --
        # narrowing it can't change the result set -- so each list below is only rendered
        # by the template when it has more than one option (see list.html's length checks).
        # Every record type is always offered (family/order records are new and may not
        # exist yet), unlike the other filters below that list only values present.
        'kind_choices': [(v, kind_label_lookup.get(v, label)) for v, label in Sample.Kind.choices],
        'status_choices': [(v, status_label_lookup.get(v, label)) for v, label in Sample.Status.choices if v in present_statuses],
        'countries': Country.objects.filter(dive_trips__samples__in=visible).distinct().order_by('name'),
        'regions': Region.objects.filter(dive_trips__samples__in=visible).distinct().order_by('name'),
        'years': sorted((v for v in visible.exclude(trip__year__isnull=True).order_by().values_list('trip__year', flat=True).distinct() if v), reverse=True),
        'orders': options('order'),
        'families': options('family'),
        'genera': options('genus'),
        'photographers': photographer_options(lang),
    }
    if manager:
        context['owners'] = list(get_user_model().objects.filter(observations__in=visible).distinct().order_by('username').values_list('username', flat=True))
    return render(request, 'observations/list.html', context)


def signup(request):
    form = SignupForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user=form.save()
        Profile.objects.create(user=user, first_name_en=form.cleaned_data['first_name_en'], last_name_en=form.cleaned_data['last_name_en'])
        if form.cleaned_data.get('is_photographer'):
            from .forms import set_photographer
            set_photographer(user, True)
        notify_new_user_registered(user)
        login(request,user)
        # Back to where the sign-up started (e.g. the forum's writing box -- forum.forum_new), else the profile.
        next_url = request.POST.get('next') or request.GET.get('next')
        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            return redirect(next_url)
        return redirect('profile')
    return render(request,'observations/form.html',{'form':form,'title':'הרשמה / Sign up'})


@login_required
def password_change(request):
    """The member chooses a new password (the old one first). Required after a manager set a temporary one
    (Profile.must_change_password, PasswordChangeRequiredMiddleware); the mark is cleared on success."""
    from django.contrib.auth import update_session_auth_hash
    from django.contrib.auth.forms import PasswordChangeForm
    lang = get_lang(request)
    item, _ = Profile.objects.get_or_create(user=request.user)
    next_url = request.POST.get('next') or request.GET.get('next') or reverse('profile')
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()) \
            or next_url.startswith(reverse('password-change')):
        next_url = reverse('profile')
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        Profile.objects.filter(pk=item.pk).update(must_change_password=False)
        messages.success(request, 'הסיסמה הוחלפה.')
        return redirect(next_url)
    return render(request, 'observations/password_change.html', {'form': form, 'next': next_url, 'required': item.must_change_password})


@login_required
def profile(request):
    lang = get_lang(request)
    item,_=Profile.objects.get_or_create(user=request.user)
    form=ProfileForm(request.POST or None,instance=item,lang=lang)
    if request.method=='POST' and form.is_valid():
        item=form.save()
        # the tick and the "Macro diver" group follow each other (models._sync_macro_diver)
        from .models import MACRO_DIVER_GROUP
        group=Group.objects.get_or_create(name=MACRO_DIVER_GROUP)[0]
        if item.macro_diver: request.user.groups.add(group)
        else: request.user.groups.remove(group)
        messages.success(request,'הפרופיל נשמר.')
        return redirect('profile')
    return render(request,'observations/form.html',{'form':form,'title':'הפרופיל שלי / My profile','password_change_url':reverse('password-change')})


@login_required
def partners(request):
    """Macro diving partners: members who chose to be listed, in the page's language (names, countries, regions)."""
    lang=get_lang(request)
    from .models import MACRO_DIVER_GROUP
    # listed: ticked "interested" and "show my profile", and in the "Macro diver" group (a manager removes someone there)
    rows=Profile.objects.filter(macro_diver=True,visible_to_members=True,user__is_active=True,user__groups__name=MACRO_DIVER_GROUP
                                ).select_related('user').prefetch_related('regions','countries')
    if _int(request.GET.get('region')): rows=rows.filter(regions__id=_int(request.GET['region']))
    if _int(request.GET.get('country')): rows=rows.filter(countries__id=_int(request.GET['country']))
    profiles=list(rows.distinct())
    for p in profiles:
        p.display_name=full_name_for(p.user,lang) or p.user.username
        p.display_bio=(p.bio_en or p.bio) if lang=='en' else (p.bio or p.bio_en)
        p.country_names=[loc(x,lang) for x in p.countries.all()]
        p.region_names=[loc(x,lang) for x in p.regions.all()]
    order=(lambda x:(x.name_en or x.name).lower()) if lang=='en' else (lambda x:x.name)
    return render(request,'observations/partners.html',{'profiles':profiles,
        'regions':sorted(Region.objects.all(),key=order),'countries':sorted(Country.objects.all(),key=order)})


@login_required
def species_search(request):
    from django.http import JsonResponse
    q = (request.GET.get('q') or '').strip()
    rows = Species.objects.all()
    if q:
        rows = rows.filter(
            Q(scientific_name__icontains=q) | Q(name_he__icontains=q) | Q(name_en__icontains=q) | Q(genus__icontains=q)
        )
    # An empty q still returns a page of species (rather than nothing) so the species
    # picker on the observation form behaves like an open dropdown you can browse by
    # clicking, not only a search box that stays empty until you type something.
    rows = rows.order_by('scientific_name')[:40]
    results = [{'id': str(item.pk), 'label': str(item) + (f' — {item.name_he}' if item.name_he else '')} for item in rows]
    return JsonResponse({'results': results})


@login_required
def species_area_status(request):
    """Whether the sample currently being edited is (or would be) the defining sample
    for the given species in the given trip's country+sea, and whether that species
    already appears in the gallery there through some other sample. Called live from the
    observation form whenever the species or trip field changes, since both together
    determine which SpeciesArea is relevant."""
    from django.http import JsonResponse
    from .models import split_undetermined_variant
    species_text = (request.GET.get('species') or '').strip()
    base_text, variant = split_undetermined_variant(species_text)
    species = Species.find_by_name(base_text)
    trip = DiveTrip.objects.filter(pk=request.GET.get('trip')).select_related('country','region__sea').first()
    if not species or not trip or not trip.country_id or not trip.sea:
        return JsonResponse({'matched': False})
    area = SpeciesArea.objects.filter(species=species, country_id=trip.country_id, sea=trip.sea, undetermined_variant=variant).first()
    sample_id = request.GET.get('sample') or None
    is_defining = bool(area and sample_id and str(area.defining_sample_id) == str(sample_id))
    appears = bool(area and area.defining_sample_id)
    next_info = None
    if is_defining:
        candidate = SpeciesArea.next_candidate(species.pk, trip.country_id, trip.sea, sample_id, variant)
        next_info = {'kind': 'with_media', 'id': candidate['sample'].pk} if candidate['kind'] == 'with_media' else {'kind': candidate['kind']}
    # Another active observation of this species on the same trip: the form asks what to do when the species of the
    # observation being edited is changed into it (see SampleForm.species_change).
    conflict = Sample.objects.filter(kind=Sample.Kind.SPECIES, species=species, trip=trip, deleted_at__isnull=True, undetermined_variant=variant)
    if sample_id: conflict = conflict.exclude(pk=sample_id)
    conflict = conflict.first()
    return JsonResponse({'matched': True, 'is_defining': is_defining, 'appears': appears, 'next': next_info,
                         'conflict': {'id': conflict.pk, 'label': conflict.taxon_label} if conflict else None})


@staff_member_required
def divetrip_locations(request):
    """Region->country/sea and Site->region mappings, for the DiveTrip admin's cascading
    dropdowns (divetrip_admin.js): narrows the "region" choices to the trip's own
    country/sea, and the "site" choices to the trip's own region. These tables are tiny, so
    the whole mapping is fetched once rather than re-queried per keystroke."""
    from django.http import JsonResponse
    return JsonResponse({
        'regions': list(Region.objects.values('id', 'country_id', 'sea_id')),
        'sites': list(Site.objects.values('id', 'region_id')),
    })


def trip_picker_data(lang='he'):
    """What the observation form's trip filters (country / region / site / year) need: every trip's
    place and year, and the names of the places that have a trip, so the browser can narrow the long
    trip list without a round trip. Also keeps the region->site mapping the site field already uses.
    In English the place names are the English ones where they exist."""
    from .forms import english_name
    trips = list(DiveTrip.objects.exclude(code__in=LIBRARY_TRIP_CODES).values('id', 'region_id', 'country_id', 'site_id', 'year'))
    used = lambda key: {t[key] for t in trips if t[key]}
    name = english_name if lang == 'en' else str
    by_name = lambda rows: sorted(rows, key=lambda row: row['name'].lower())
    return {
        'trips': trips,
        'sites': list(Site.objects.values('id', 'region_id')),
        'filters': {
            'countries': by_name([{'id': c.pk, 'name': name(c)} for c in Country.objects.filter(pk__in=used('country_id'))]),
            'regions': by_name([{'id': r.pk, 'name': name(r), 'country_id': r.country_id} for r in Region.objects.filter(pk__in=used('region_id'))]),
            'sites': by_name([{'id': x.pk, 'name': name(x), 'region_id': x.region_id} for x in Site.objects.filter(pk__in=used('site_id'))]),
            'years': sorted(used('year'), reverse=True),
        },
    }


def trip_picker_context(selected=None):
    """The observation form's trip picker for the admin import tools (_trip_picker.html): the trips with the form's
    labels (title, region · country, month/year) and Mac video folders, the selected one, the filter data and the
    "add a trip" link."""
    from .forms import TripChoiceField
    label = TripChoiceField(queryset=DiveTrip.objects.none()).label_from_instance
    trips = DiveTrip.objects.exclude(code__in=LIBRARY_TRIP_CODES).select_related('region', 'country')
    return {'picker_trips': [{'pk': t.pk, 'label': label(t), 'folder': t.local_video_folder} for t in trips],
            'picker_selected': str(selected or ''), 'locations': trip_picker_data(), 'trip_add_url': reverse('trip-add')}


@login_required
def edit(request,pk=None):
    if pk:
        item=get_object_or_404(Sample,pk=pk)
        # A manager (e.g. from the image manager's "which observations use this file" list,
        # which can point at a soft-deleted sample too) can open and edit any observation --
        # everyone else is limited to their own, not-deleted samples, exactly like remove().
        if not is_manager(request.user) and (item.owner_id!=request.user.id or item.deleted_at): raise Http404
    else:
        item=Sample(owner=request.user)
    initial={}
    if request.method!='POST' and _int(request.GET.get('spotter')): initial['spotter']=_int(request.GET['spotter'])   # back from "add a spotter"
    trip_param=request.GET.get('trip')
    if trip_param and request.method!='POST': initial['trip']=trip_param
    # Back from "add a new species": the species just added is already chosen.
    added=Species.objects.filter(pk=_int(request.GET.get('new_species'))).first() if request.method!='POST' and not pk else None
    if added: initial.update(genus=added.genus,species=added.species,family=added.family,order=added.order)
    # Opened from a taxon page that has no observation of its own yet: a new order/family/genus
    # observation with its kind and name filled in (managers -- they are the ones who edit taxon pages).
    kind_param=request.GET.get('kind')
    if not pk and request.method!='POST' and is_manager(request.user) and kind_param in ('order','family','genus'):
        initial['kind']=kind_param
        initial[kind_param]=request.GET.get('name','')[:150]
    # "Plan a dive trip" (the dive trips page's planning section): any member starts a dive-trip planning observation.
    if not pk and request.method!='POST' and kind_param==Sample.Kind.PLANNED:
        initial['kind']=Sample.Kind.PLANNED
    # Where to return to after saving -- normally the observations list URL the user
    # followed the "עריכה" link from, filters/sort/page and all, carried through the
    # POST as a hidden field (see form.html) since it isn't otherwise part of this URL.
    # Validated against open-redirect abuse since it's attacker-influenceable input.
    requested_next=request.POST.get('next') or request.GET.get('next')
    if requested_next and url_has_allowed_host_and_scheme(requested_next,allowed_hosts={request.get_host()},require_https=request.is_secure()):
        next_url=requested_next
    else:
        next_url=reverse('observations')
    old_image_name=item.image.name if item.pk and item.image else ''
    # what the observation was before, for the species-change log (species_change.log_form_change)
    from .species_change import _area_slug
    old_taxon=(item.taxon_label,_area_slug(item)) if item.pk and item.kind==Sample.Kind.SPECIES and item.species_id else ('','')
    form=SampleForm(request.POST or None,request.FILES or None,instance=item,initial=initial)
    manager=is_manager(request.user)
    if not manager:
        del form.fields['existing_image']      # re-using a gallery image is for managers only
    if manager and not item.species_other:
        # A manager adds the species to the catalog (link below the species field) instead of typing a free-text "other species".
        form.fields['species_other'].widget=forms.HiddenInput()
    if manager:
        # The photographer: the user the observation belongs to (photographers.py). A manager may add or move an
        # observation to any photographer -- a guest photographer (inactive user) too; a new one starts as the manager,
        # or the photographer in the address (?photographer=, kept when coming back from adding a trip / species /
        # photographer).
        from .photographers import photographer_users, photographer_label
        # not required: a post without it (an older open form, a script) keeps the observation's current photographer
        choices = photographer_users(also=[item.owner_id] if pk else [])
        field = forms.ModelChoiceField(choices, label='צלם', empty_label=None, required=False,
            help_text='התצפית נרשמת על שם הצלם. צלם בלי חשבון באתר מסומן "צלם אורח".')
        field.label_from_instance = photographer_label
        form.fields = {'photographer': field, **form.fields}
        chosen = choices.filter(pk=_int(request.GET.get('photographer'))).first() if not pk else None
        if not chosen and choices.filter(pk=item.owner_id).exists():
            chosen = item.owner
        if chosen:
            form.initial['photographer'] = chosen.pk
    if request.user.is_staff: form.enable_add_links()
    if is_manager(request.user): form.enable_taxon_files()
    else:
        # the observation note is shown publicly on the species page: managers write it
        for name in ('note_he', 'note_en'): form.fields.pop(name, None)
    lang=get_lang(request)
    form.localize(lang)        # labels, help texts and chosen values (sites, trips, photographers...) in the page's language
    valid=False
    if request.method=='POST':
        # Validation may add a dive site ("other...") and a one-dive trip ("create a trip from this observation") -- the
        # model's own checks need the trip -- so it runs in a transaction that is rolled back when the form is invalid.
        # Django's own messages ("this field is required") follow the page's language.
        from django.utils import translation
        with transaction.atomic(), translation.override(lang):
            valid=form.is_valid()
            if not valid: transaction.set_rollback(True)
            form.localize_errors()
    if valid:
        item=form.save(commit=False)
        if manager and form.cleaned_data.get('photographer'): item.owner=form.cleaned_data['photographer']
        if form.created_site or form.created_trip:
            from .forms import english_name
            from .trip_page import trip_title
            if form.created_site: messages.info(request,f'אתר הצלילה נוסף: {english_name(form.created_site) if lang=="en" else form.created_site.name}.')
            if form.created_trip: messages.info(request,f'נוצר מסע צלילה מהתצפית: {trip_title(form.created_trip,lang)} ({form.created_trip.code}).')
        restoring=bool(item.deleted_at and form.cleaned_data.get('restore'))
        if restoring: item.deleted_at=None; item.deleted_by=None       # a manager brings a deleted observation back
        change=form.species_change
        if change and change['conflict'] and change['choice'] in ('merge','remove'):
            # The species was changed into one already observed on this trip, and the editor chose what happens to the two.
            done=_resolve_species_collision(request,form,item,change,manager)
            if done is not None:
                if change['choice']=='merge':
                    from .species_change import log_form_change
                    target=Sample.objects.select_related('species','trip').get(pk=change['conflict'].pk)
                    log_form_change(target,old_taxon[0],old_taxon[1],'new',request.user)
                return redirect(done or next_url)
            return render(request,'observations/form.html',{'form':form,'title':'תצפית / Observation','observation_form':True,
                'trip_new_url':reverse('trip-new'),'trip_add_url':reverse('trip-add'),'species_add_url':reverse('species-new') if manager else '','next':next_url,
                'photographer_add_url':reverse('photographer-new') if manager else '','spotter_add_url':reverse('spotter-new') if manager else '',
                'species_options':species_name_options(),'taxonomy':taxonomy_for_form(),'locations':trip_picker_data(lang)})
        def canonical_image_write(source_sample, target_sample=None):
            # Store under the same stable, meaningful name the bulk folder importer and
            # the image manager use (see Sample.canonical_image_name) -- target_sample's
            # own fields decide the name (its own trip/species/kind/title), while
            # source_sample is only where the just-uploaded bytes come from; they differ
            # when a new submission is being folded into an EXISTING observation below.
            from .media_transfer import save_images
            raw=source_sample.image.read();name=(target_sample or source_sample).canonical_image_name()
            save_images({name:raw})
            return name
        # A brand-new SPECIES-kind observation (pk is None -- never one being edited) for a
        # species already observed on this same trip is folded into that existing observation
        # instead of creating a duplicate: whichever of image/video the new submission actually
        # supplies replaces that observation's, rather than piling up a second row for the same
        # species+trip. Sample.clean()'s own species+trip duplicate check (models.py) is what
        # would otherwise reject this outright -- catching it here first turns that rejection
        # into an update. Editing an EXISTING observation into a collision is deliberately not
        # redirected this way -- it still hits that hard validation error, since silently
        # overwriting a different observation than the one being edited would be surprising.
        existing = Sample.objects.filter(
            kind=Sample.Kind.SPECIES, species_id=item.species_id, trip_id=item.trip_id, deleted_at__isnull=True,
            undetermined_variant=item.undetermined_variant,
        ).first() if (item.pk is None and item.kind==Sample.Kind.SPECIES and item.species_id and item.trip_id) else None
        if existing:
            if getattr(item,'_gallery_choice',False) and item.gallery_source_id:
                existing.gallery_source = item.gallery_source; existing.image = item.image.name   # the chosen gallery image itself, not a copy
            elif item.image: existing.image = canonical_image_write(item, existing)
            if item.video_url: existing.video_url = item.video_url
            if item.spotter_id: existing.spotter = item.spotter
            existing.save_reviewed()
            from .owner_notify import observation_saved
            observation_saved(request, existing, False, ['תמונה / סרטון'])
            messages.success(request,'תצפית של מין זה כבר קיימת במסע זה — התמונה/הסרטון עודכנו בתצפית הקיימת במקום יצירת כפילות.')
            return redirect(f'{next_url}#obs-{existing.pk}')
        if 'image' in form.changed_data and item.image:
            item.image = canonical_image_write(item)
        elif change and change['keep'] and item.image and not item.gallery_source_id:
            item.image = canonical_image_write(item)       # the photo is kept, under the new species' file name
        # A brand-new observation (never one being edited) is the message worth the reader's
        # eye first among the run-of-the-mill notices this page and others show (profile
        # saved, trip added, etc.) -- extra_tags carries that distinction through to
        # base.html, which renders it with its own highlighted style.
        is_new_observation = item.pk is None
        # An order / family / genus observation edited by a manager is the manager's own curated media
        # for that taxon page: it is approved (published) by the save itself. Without this the save put it
        # back to "pending", and a pending sample is ignored by the taxon page and the gallery.
        # An observation a manager saves is approved by that save -- of any kind (a collection, an order /
        # family / genus observation, a species), whenever it is complete; an incomplete one (no trip year,
        # an "other" value) still waits as pending until it is completed. Others' observations: species ones
        # publish themselves when complete, the rest wait for a manager's approval.
        approve_now = manager and item.is_complete()
        item.save_reviewed(actor=request.user if approve_now else None, approve=approve_now)
        from .owner_notify import observation_saved
        observation_saved(request, item, is_new_observation, [] if is_new_observation else
                          [str(form.fields[n].label or n) for n in form.changed_data if n in form.fields])
        from .photographers import mark_photographer
        mark_photographer(item.owner)        # whoever has an observation is a photographer (photographers.py)
        if old_image_name and old_image_name!=item.image.name:
            from .media_transfer import delete_image_if_unused
            delete_image_if_unused(old_image_name)        # the file this observation used to have, if nothing else uses it
        form.save_taxon_files(item)
        messages.success(request,'התצפית פורסמה.' if item.status=='published' else 'התצפית נשמרה וממתינה להשלמת נתונים ולאישור מנהל.',
            extra_tags='new-observation' if is_new_observation else '')
        if restoring: messages.success(request,'התצפית שוחזרה והוחזרה לאתר.')
        if change:
            from .species_change import log_form_change
            log_form_change(item,old_taxon[0],old_taxon[1],'new' if 'image' in form.changed_data else 'kept' if change['keep'] else '',request.user)
            messages.info(request,f'המין בתצפית שונה ל־{item.taxon_label}. התצפית עודכנה במקומה: המין הקודם כבר אינו מציג אותה, והתמונה נשמרה בשם של המין החדש.')
        if change: return redirect(_url_after_species_change(item, f'{next_url}#obs-{item.pk}'))    # next_url is the old species' page
        return redirect(f'{next_url}#obs-{item.pk}')
    return render(request,'observations/form.html',{'form':form,'title':'תצפית / Observation','observation_form':True,
        'trip_new_url':reverse('trip-new'),'trip_add_url':reverse('trip-add'),'species_add_url':reverse('species-new') if manager else '','next':next_url,
        'photographer_add_url':reverse('photographer-new') if manager else '','spotter_add_url':reverse('spotter-new') if manager else '',
        'species_options':species_name_options(),
        'taxonomy':taxonomy_for_form(),
        'locations':trip_picker_data(lang)})


@login_required
def image_search(request):
    """Published observations that have an image, for the picker on the observation form (JSON). `q` matches the
    species / taxon name, title or trip (every word must match); `trip` limits it to one trip. 48 per page."""
    if not is_manager(request.user):
        raise Http404
    q = (request.GET.get('q') or '').strip()
    offset = max(_int(request.GET.get('offset')) or 0, 0)
    rows = Sample.objects.filter(status=Sample.Status.PUBLISHED, deleted_at__isnull=True).exclude(image='').select_related('species', 'trip')
    if _int(request.GET.get('trip')):
        rows = rows.filter(trip_id=_int(request.GET.get('trip')))
    for term in q.split()[:5]:
        rows = rows.filter(Q(species__scientific_name__icontains=term) | Q(species_other__icontains=term) | Q(genus__icontains=term)
            | Q(family__icontains=term) | Q(order__icontains=term) | Q(title__icontains=term)
            | Q(trip__title__icontains=term) | Q(trip__code__icontains=term))
    page = list(rows.order_by('-created_at', '-pk')[offset:offset + 49])
    from .trip_page import trip_title
    lang = get_lang(request)
    return JsonResponse({'results': [{'id': x.pk, 'url': reverse('observation-photo', args=[x.pk]), 'label': x.taxon_label,
                                      'trip': trip_title(x.trip, lang) if x.trip_id else ''} for x in page[:48]],
                         'next': offset + 48 if len(page) > 48 else None})


def _validate_localized(form, lang):
    """is_valid() with Django's own messages in the page's language, then the form's own messages translated too."""
    from django.utils import translation
    from .forms import localize_errors
    with translation.override(lang):
        valid = form.is_valid()
        localize_errors(form)
    return valid


@login_required
def site_new(request):
    """Add a dive site that is not in the list. Opened from the trip form's "+" in a small window (popup=1): on
    success it tells the opener which site was created and closes itself; otherwise it returns to `next`."""
    popup = bool(request.GET.get('popup') or request.POST.get('popup'))
    next_url = request.POST.get('next') or request.GET.get('next') or reverse('trip-add')
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        next_url = reverse('trip-add')
    from .forms import english_name, localize_fields
    lang = get_lang(request)
    form = SiteQuickForm(request.POST or None, initial={'region': _int(request.GET.get('region'))})
    localize_fields(form, lang)
    if request.method == 'POST' and _validate_localized(form, lang):
        site = form.save()
        name = english_name(site) if lang == 'en' else site.name
        if popup:
            return render(request, 'observations/site_added.html', {'site': {'id': site.pk, 'name': name, 'region_id': site.region_id}, 'next': next_url})
        messages.success(request, f'אתר הצלילה נוסף: {name}.')
        return redirect(next_url)
    return render(request, 'observations/site_add.html', {'form': form, 'popup': popup, 'next': next_url})


@login_required
def photographer_new(request):
    """A manager sets up a guest photographer -- someone without an account whose photos are added under their name
    (photographers.py) -- then returns to the observation form with them already chosen."""
    if not is_manager(request.user):
        raise Http404
    next_url = request.POST.get('next') or request.GET.get('next') or reverse('observation-new')
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        next_url = reverse('observation-new')
    from .forms import localize_fields
    from .models import full_name_for
    lang = get_lang(request)
    form = GuestPhotographerForm(request.POST or None)
    localize_fields(form, lang)
    if request.method == 'POST' and _validate_localized(form, lang):
        user = form.save()
        messages.success(request, f'הצלם נוסף: {full_name_for(user, lang)}. אפשר להוסיף תצפיות על שמו.')
        from urllib.parse import urlsplit, urlunsplit, parse_qsl
        parts = urlsplit(next_url)
        query = [(k, v) for k, v in parse_qsl(parts.query) if k != 'photographer'] + [('photographer', user.pk)]
        return redirect(urlunsplit(parts._replace(query=urlencode(query))))
    return render(request, 'observations/photographer_add.html', {'form': form, 'next': next_url})


@login_required
def spotter_new(request):
    """A manager sets up a spotter -- the person who finds the animals, usually without an account (spotters.py) --
    then returns to the observation form with him already chosen."""
    if not is_manager(request.user):
        raise Http404
    next_url = request.POST.get('next') or request.GET.get('next') or reverse('observation-new')
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        next_url = reverse('observation-new')
    from .forms import SpotterForm, localize_fields
    from .spotters import spotter_label
    lang = get_lang(request)
    form = SpotterForm(request.POST or None)
    localize_fields(form, lang)
    if request.method == 'POST' and _validate_localized(form, lang):
        user = form.save()
        messages.success(request, f'הספוטר נוסף: {spotter_label(user, lang)}.')
        from urllib.parse import urlsplit, urlunsplit, parse_qsl
        parts = urlsplit(next_url)
        query = [(k, v) for k, v in parse_qsl(parts.query) if k != 'spotter'] + [('spotter', user.pk)]
        return redirect(urlunsplit(parts._replace(query=urlencode(query))))
    return render(request, 'observations/spotter_add.html', {'form': form, 'next': next_url})


@login_required
def species_new(request):
    """A manager adds a species that is not in the catalog (genus, species, author, family...), then
    returns to the observation form with it already chosen."""
    if not is_manager(request.user):
        raise Http404
    next_url = request.POST.get('next') or request.GET.get('next') or reverse('observation-new')
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        next_url = reverse('observation-new')
    from .forms import localize_fields
    lang = get_lang(request)
    form = SpeciesQuickForm(request.POST or None)
    localize_fields(form, lang)
    if request.method == 'POST' and _validate_localized(form, lang):
        species = form.save()
        messages.success(request, f'המין נוסף לרשימה: {species.full_name}.')
        return redirect(next_url + ('&' if '?' in next_url else '?') + urlencode({'new_species': species.pk}))
    return render(request, 'observations/species_add.html', {'form': form, 'next': next_url, 'taxonomy': taxonomy_for_form()})


@login_required
def home_text_edit(request):
    """Manager-only screen for the wording of the home page's text sections (and the Google title and
    description), in both languages. A section left empty, or equal to the default, uses the default."""
    if not is_manager(request.user):
        raise Http404
    from .home_defaults import DEFAULTS, SECTION_LABELS
    from .home_content import overrides
    from .home_text import HOME_TEXT
    from .models import HomeText
    items = [(key, label, DEFAULTS[key], 'text') for key, label in SECTION_LABELS.items()]
    items += [('meta_title', 'כותרת הדף בגוגל (title)', {l: HOME_TEXT[l]['title'] for l in ('he', 'en')}, 'line'),
              ('meta_description', 'תיאור הדף בגוגל (description)', {l: HOME_TEXT[l]['description'] for l in ('he', 'en')}, 'text')]
    if request.method == 'POST':
        errors = []
        for key, label, defaults, kind in items:
            for lang in ('he', 'en'):
                value = request.POST.get(f'{key}__{lang}', '').replace('\r\n', '\n').strip()
                if len(value) > 6000:
                    errors.append(f'{label} ({lang}): הטקסט ארוך מדי.')
                    continue
                if not value or value == defaults[lang].strip():
                    HomeText.objects.filter(key=key, lang=lang).delete()
                else:
                    HomeText.objects.update_or_create(key=key, lang=lang, defaults={'content': value})
        for error in errors:
            messages.error(request, error)
        if not errors:
            messages.success(request, 'הטקסטים נשמרו. אפשר לראות אותם בדף הבית.')
        return redirect('home-text-edit')
    edited = overrides()
    rows = []
    for key, label, defaults, kind in items:
        rows.append({'key': key, 'label': label, 'kind': kind, 'fields': [
            {'lang': lang, 'name': f'{key}__{lang}', 'value': edited.get((key, lang)) or defaults[lang],
             'default': defaults[lang], 'is_default': not edited.get((key, lang))}
            for lang in ('he', 'en')]})
    return render(request, 'observations/home_text_edit.html', {'rows': rows})


@login_required
def trip_new(request):
    next_url=request.POST.get('next') or request.GET.get('next') or reverse('observation-new')
    form=DiveTripForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        trip=form.save()
        messages.success(request,'מסע הצלילה נוסף.')
        sep='&' if '?' in next_url else '?'
        return redirect(f'{next_url}{sep}trip={trip.pk}')
    return render(request,'observations/form.html',{'form':form,'title':'מסע צלילה חדש / New dive trip','trip_form':True,'next':next_url,
        'locations':{'regions':list(Region.objects.values('id','country_id'))}})


def _int(value):
    try: return int(value)
    except (TypeError, ValueError): return None


def _trip_filters(params):
    """region / site / year picked on the trips page (GET), as objects; a site implies its region."""
    site = Site.objects.select_related('region').filter(pk=_int(params.get('site'))).first()
    region = site.region if site else Region.objects.select_related('country', 'sea').filter(pk=_int(params.get('region'))).first()
    return region, site, _int(params.get('year'))


def _trip_list_context(request, available, management=False):
    """Shared, validated location filters and allow-listed sorting for both trip pages."""
    from datetime import date
    region, site, year = _trip_filters(request.GET)
    country = Country.objects.filter(pk=_int(request.GET.get('country'))).first()
    if country and region and region.country_id != country.pk:
        region = site = None
    if not country and region:
        country = region.country
    rows = available
    if country: rows = rows.filter(country=country)
    if region: rows = rows.filter(region=region)
    if site: rows = rows.filter(site=site)
    if year: rows = rows.filter(year=year)
    sorts = {
        'code': ('code',), 'title': ('title',),
        'place': ('country__name', 'region__name', 'site__name', 'region_name'),
        'date': ('year', 'month', 'start_day'),
    }
    if management: sorts['count'] = ('sample_count',)
    sort = request.GET.get('sort', '-date')
    key = sort.lstrip('-')
    if key not in sorts or sort not in (key, '-' + key):
        sort, key = '-date', 'date'
    rows = rows.order_by(*[('-' if sort.startswith('-') else '') + f for f in sorts[key]], 'title', 'pk')
    query = {k: v for k, v in (('country', country.pk if country and request.GET.get('country') else ''),
        ('region', region.pk if region else ''), ('site', site.pk if site else ''), ('year', year or '')) if v}
    if request.GET.get('lang') in ('en', 'he'): query['lang'] = request.GET['lang']
    if management and request.GET.get('state') in TRIP_STATES: query['state'] = request.GET['state']
    headers = []
    for field, label in [('code', 'סימון'), ('title', 'שם המסע'), ('place', 'מקום'), ('date', 'תאריך'), ('count', 'תצפיות')]:
        if field not in sorts: continue
        active = key == field
        target = field if active and sort.startswith('-') else '-' + field if active else field
        headers.append({'label': label, 'url': '?' + urlencode({**query, 'sort': target}),
            'aria': ('descending' if sort.startswith('-') else 'ascending') if active else 'none',
            'arrow': (' ↓' if sort.startswith('-') else ' ↑') if active else ''})
    years = {y for y in available.exclude(year__isnull=True).values_list('year', flat=True)}
    if management: years.add(date.today().year)
    # Management can create a trip in a location which has no trips yet.
    countries = Country.objects.all() if management else Country.objects.filter(dive_trips__in=available).distinct()
    regions = Region.objects.all() if management else Region.objects.filter(dive_trips__in=available).distinct()
    sites = Site.objects.all() if management else Site.objects.filter(dive_trips__in=available).distinct()
    return rows, {'countries': countries.order_by('name'), 'regions': regions.select_related('country').order_by('name'),
        'sites': sites.select_related('region').order_by('name'), 'years': sorted(years, reverse=True),
        # the place and year of every listed trip: the year select offers only the years of the trips the
        # chosen place leaves (management also keeps this year, for a new trip)
        'trip_places': list(available.values('country_id', 'region_id', 'site_id', 'year')),
        'always_years': [date.today().year] if management else [],
        'country': country, 'region': region, 'site': site, 'year': year, 'sort': sort,
        'sort_headers': headers, 'reset_url': reverse('trips-manage' if management else 'dive-trips') +
            ('?' + urlencode({'lang': query['lang']}) if 'lang' in query else ''),
        'add_url': reverse('trip-add') + ('?' + urlencode(query) if query else '')}


TRIP_STATES = {'held': 'מסעות שהתקיימו', 'planned': 'מסעות בתכנון'}


def group_series(trips):
    """A series of trips (DiveTrip.summary_trip) as one entry: each trip whose summary trip is in the list follows it,
    by date, marked `in_series` (shown indented); the others keep their order."""
    listed = {t.pk for t in trips}
    children = {}
    for t in trips:
        if t.summary_trip_id in listed:
            children.setdefault(t.summary_trip_id, []).append(t)
    out = []
    for t in trips:
        if t.summary_trip_id in listed:
            continue
        out.append(t)
        for child in sorted(children.get(t.pk, []), key=lambda c: (c.year or 0, c.month or 0, c.start_day or 0, c.title)):
            child.in_series = True
            out.append(child)
    return out


def series_count(trips):
    """How many entries the list shows: a series (its summary trip and the trips under it) counts once."""
    pairs = [(t.pk, t.summary_trip_id) if hasattr(t, 'pk') else t for t in trips]
    pks = {pk for pk, _ in pairs}
    return sum(1 for _, summary in pairs if summary not in pks)


def future_trips_q(today=None):
    """Trips that have not started yet (being planned): their known start date (DiveTrip.start_date) is after today."""
    from datetime import date
    today = today or date.today()
    return (Q(year__gt=today.year) | Q(year=today.year, month__gt=today.month)
            | Q(year=today.year, month=today.month, start_day__gt=today.day))


@login_required
def trips_manage(request):
    """Every dive trip with filters (region/site, year) and an add button that carries the filters
    into the add form, which suggests the trip's name and code from them."""
    from django.db.models import Count
    # observations of the trip -- a dive-trip planning is not one (it has no media; planned_trips.py)
    rows = DiveTrip.objects.exclude(code__in=LIBRARY_TRIP_CODES).select_related('country', 'region', 'site').annotate(
        sample_count=Count('samples', filter=Q(samples__deleted_at__isnull=True) & ~Q(samples__kind=Sample.Kind.PLANNED), distinct=True))
    # the state switch: trips that took place (the default) / trips being planned (not started yet) / all
    state = request.GET.get('state') if request.GET.get('state') in TRIP_STATES else 'held'
    future = future_trips_q()
    # a series counts as one trip
    counts = {'held': series_count(rows.exclude(future).values_list('pk', 'summary_trip_id')),
              'planned': series_count(rows.filter(future).values_list('pk', 'summary_trip_id'))}
    rows = rows.exclude(future) if state == 'held' else rows.filter(future)
    rows, filters = _trip_list_context(request, rows, management=True)
    rows = group_series(list(rows))
    lang = get_lang(request)
    from .trip_page import trip_title
    for trip in rows: trip.display_title = trip_title(trip, lang)     # a trip's title is Hebrew only: in English its place and date
    base = {k: v for k, v in request.GET.items() if k in ('country', 'region', 'site', 'year', 'sort', 'lang') and v}
    states = [{'key': key, 'label': label, 'count': counts[key], 'active': key == state,
               'url': '?' + urlencode({**base, 'state': key})} for key, label in TRIP_STATES.items()]
    return render(request, 'observations/trips_manage.html', {
        'trips': rows, **filters, 'manager': is_manager(request.user), 'trip_management': True,
        'trip_state': state, 'trip_states': states, 'trip_count': series_count(rows)})


@login_required
def trip_add(request):
    """Quick dive-trip form. Opened from the trips page with the page's filters as the starting point;
    year and month default to now; name and code are suggested and can be overwritten."""
    from datetime import date
    next_url = request.POST.get('next') or request.GET.get('next') or reverse('trips-manage')
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = reverse('trips-manage')
    # Coming from the observation form: go back to it with the new trip already selected.
    select_trip = bool(request.POST.get('select_trip') or request.GET.get('select_trip'))
    from .forms import localize_fields
    lang = get_lang(request)
    if request.method == 'POST':
        form = TripQuickForm(request.POST, user=request.user)
        localize_fields(form, lang)
        if _validate_localized(form, lang):
            trip = form.save()
            from .trip_page import trip_title
            messages.success(request, f'המסע נוסף: {trip_title(trip, lang)} ({trip.code}).')
            if select_trip:
                next_url += ('&' if '?' in next_url else '?') + urlencode({'trip': trip.pk})
            return redirect(next_url)
    else:
        region, site, year = _trip_filters(request.GET)
        today = date.today()
        # the photographer chosen on the observation form (?photographer=) names the trip, else the manager / member
        from .photographers import photographer_users
        chosen = photographer_users().filter(pk=_int(request.GET.get('photographer'))).first() if is_manager(request.user) else None
        form = TripQuickForm(user=request.user, initial={'region': region, 'site': site, 'year': year or today.year,
            'month': today.month, 'photographer': chosen or request.user})
        localize_fields(form, lang)
    return render(request, 'observations/trip_add.html', {'form': form, 'next': next_url, 'select_trip': select_trip,
        'site_regions': {s.pk: s.region_id for s in Site.objects.all()}})


@login_required
def trip_suggest(request):
    """The suggested name and code for the add form's current choices (JSON), so they follow the
    form as it changes -- the same rules the server applies on save."""
    from .trip_naming import suggest_title, suggest_code
    region, site, year = _trip_filters(request.GET)
    month, day = _int(request.GET.get('month')), _int(request.GET.get('day'))
    if not (region and year and month and 1 <= month <= 12):
        return JsonResponse({'title': '', 'code': ''})
    user = get_user_model().objects.filter(pk=_int(request.GET.get('photographer'))).first() if is_manager(request.user) else None
    user = user or request.user
    if day is not None and not 1 <= day <= 31: day = None
    return JsonResponse({'title': suggest_title(user, region, site, year, month, day), 'code': suggest_code(user, region, year, month, day)})


def _url_after_species_change(sample, fallback):
    """Where to go after an observation's species changed: the page the editor came from (`next`) is usually the OLD
    species' page, which no longer exists when this was its last observation (a 404). So go to the new species' own
    page when it is public, else to the observation in the observations list. `fallback` is only used for a sample
    that is not a catalogued species observation."""
    if sample.kind == Sample.Kind.SPECIES and sample.species_id and sample.trip_id and sample.trip.country_id and sample.trip.sea_id:
        area = SpeciesArea.objects.select_related('defining_sample').filter(
            species_id=sample.species_id, country_id=sample.trip.country_id, sea_id=sample.trip.sea_id,
            undetermined_variant=sample.undetermined_variant).first()
        if area and area.slug and area.defining_sample_id and area_samples(area).exists():
            image_url, video_id = taxon_media(area.defining_sample)[1:3]
            if image_url or video_id: return f'{reverse("species-page", args=[area.slug])}#obs-{sample.pk}'
        return f'{reverse("observations")}#obs-{sample.pk}'
    return fallback


def _resolve_species_collision(request,form,item,change,manager):
    """An observation whose species was changed into one that is already on the same trip (the editor chose `merge` or
    `remove` in the form). merge: the existing observation takes this one's photo / video, and this one is removed;
    remove: this one is removed, with its media, and the existing one stays as it is. All or nothing: the database work
    is one transaction (this observation is removed and the other updated, or nothing changes), and files are touched
    last, the old ones only after it succeeded. Returns the URL to go to ('' for the form's next page), or None after
    adding errors to the form."""
    from .media_transfer import delete_image_if_unused, save_images
    target=change['conflict']; choice=change['choice']
    original=Sample.objects.select_related('trip').get(pk=item.pk)
    original_identity=original.gallery_identity() if original.status==Sample.Status.PUBLISHED else None
    old_files=set()
    if original.gallery_references.filter(deleted_at__isnull=True).exists():
        others=', '.join(str(x) for x in original.gallery_references.filter(deleted_at__isnull=True)[:5])
        form.add_error(None,f'התמונה של תצפית זו מוצגת גם בתצפיות אחרות כתמונה קיימת בגלריה ({others}). יש להסיר אותה מהן קודם.')
        return None
    if original.image and not original.gallery_source_id: old_files.add(original.image.name)
    raw=gallery=None
    if choice=='merge':
        if 'image' in form.changed_data and item.image: item.image.seek(0); raw=item.image.read()
        elif getattr(item,'_gallery_choice',False) and item.gallery_source_id: gallery=item.gallery_source
        elif original.gallery_source_id: gallery=original.gallery_source
        elif original.image:
            with original.image.open('rb') as handle: raw=handle.read()
        if not (raw or gallery or item.video_url):
            form.add_error(None,'אין מדיה להעביר לתצפית הקיימת: העלו תמונה או הזינו קישור סרטון.')
            return None
    previous_target_image=target.image.name if target.image and not target.gallery_source_id else ''
    try:
        with transaction.atomic():
            original.soft_delete(request.user)          # frees its video and gives its area to another observation
            original.image=''; original.image_hash=''; original.video_url=''; original.gallery_source=None
            original.save(update_fields=['image','image_hash','video_url','gallery_source','updated_at'])
            new_name=''
            if choice=='merge':
                if raw:
                    new_name=target.canonical_image_name()
                    target.image=new_name; target.gallery_source=None
                elif gallery:
                    target.gallery_source=gallery; target.image=gallery.image.name
                if item.video_url: target.video_url=item.video_url
                target.save_reviewed()
                if raw: save_images({new_name:raw})     # last, so a failure above leaves every file as it was
    except ValidationError as exc:
        for message in exc.messages: form.add_error(None,message)
        return None
    from .species_redirects import record_move
    record_move(original_identity, Sample.objects.select_related('trip').get(pk=target.pk))   # its emptied card leads to the other one
    for name in old_files:
        if name!=(target.image.name if choice=='merge' else None): delete_image_if_unused(name)
    if previous_target_image and choice=='merge' and previous_target_image!=target.image.name: delete_image_if_unused(previous_target_image)
    if choice=='merge':
        messages.success(request,f'המדיה של התצפית הקיימת של {target.taxon_label} במסע זה הוחלפה, והתצפית הקודמת הוסרה (כולל המדיה שלה).')
        return _url_after_species_change(target, f'{reverse("observations")}#obs-{target.pk}')
    messages.success(request,'התצפית הוסרה (כולל המדיה שלה). התצפית הקיימת של המין החדש לא שונתה.')
    return _url_after_species_change(target, '')


@login_required
@require_POST
def remove(request,pk):
    item=get_object_or_404(Sample,pk=pk,owner=request.user,deleted_at__isnull=True)
    item.soft_delete(request.user)
    messages.success(request,'התצפית הוסרה מהאתר. מנהל יכול לשחזר אותה.')
    return redirect('observations')


@login_required
@require_POST
def make_main_observation(request, pk):
    """A manager's "make this the main observation" button on a species page: the observation becomes the area's
    defining sample (hero photo, gallery card) and is remembered as the manager's choice (SpeciesArea.chosen_sample),
    so later automatic picks keep it. Only an observation shown on that page, with a photo or a video."""
    if not is_manager(request.user):
        raise Http404
    item = get_object_or_404(Sample.objects.select_related('trip', 'trip__region'), pk=pk, deleted_at__isnull=True,
                             kind=Sample.Kind.SPECIES)
    if not (item.trip_id and item.trip.country_id and item.trip.sea):
        raise Http404
    area = get_object_or_404(SpeciesArea, species_id=item.species_id, country_id=item.trip.country_id, sea=item.trip.sea,
                             undetermined_variant=item.undetermined_variant)
    if not area_samples(area).filter(pk=item.pk).exists() or not (item.image or item.video_url):
        raise Http404
    area.chosen_sample = item
    area.defining_sample = item
    area.save(update_fields=['chosen_sample', 'defining_sample'])
    url = reverse('species-page', args=[area.slug])
    return redirect(url + ('?lang=en' if get_lang(request) == 'en' else ''))


@login_required
@require_POST
def observation_action(request, pk):
    """Three destructive-ish actions available from the observation edit form, all scoped
    to the owner's own non-deleted sample: releasing it from the species it currently
    defines in the gallery (with the vacated spot handed to next_candidate's pick, exactly
    like the live preview on the form promised), and deleting its image or video link --
    which is only ever blocked while this sample is the one defining its species, since
    that would silently drop the species from the gallery instead of going through the
    explicit release action above."""
    item = get_object_or_404(Sample, pk=pk, owner=request.user, deleted_at__isnull=True)
    action = request.POST.get('action')
    area = None
    if item.kind == Sample.Kind.SPECIES and item.species_id and item.trip_id and item.trip.country_id and item.trip.sea_id:
        area = SpeciesArea.objects.filter(species_id=item.species_id, country_id=item.trip.country_id, sea=item.trip.sea,
                                           undetermined_variant=item.undetermined_variant).first()
    is_defining = bool(area and area.defining_sample_id == item.pk)

    if action == 'release_species':
        if not is_defining:
            messages.error(request, 'התצפית אינה מגדירה את המין כרגע.')
        else:
            candidate = SpeciesArea.next_candidate(item.species_id, item.trip.country_id, item.trip.sea, item.pk, item.undetermined_variant)
            area.defining_sample = candidate['sample'] if candidate['kind'] == 'with_media' else None
            if area.chosen_sample_id == item.pk:
                area.chosen_sample = None   # released: no longer the manager's chosen main observation
            area.save(update_fields=['defining_sample', 'chosen_sample'])
            messages.success(request, 'המין שנבחר מופיע בגלריה.' if area.defining_sample_id else 'המין שנבחר אינו מופיע בגלריה.')
    elif action == 'delete_image':
        if is_defining:
            messages.error(request, 'לא ניתן למחוק את התמונה כאשר התצפית מגדירה את המין. יש להסיר קודם את התצפית מהמין.')
        elif not item.image:
            messages.error(request, 'לתצפית זו אין תמונה.')
        elif item.gallery_source_id:
            # a gallery image: stop showing it -- the file belongs to its owner and stays
            item.gallery_source = None; item.image = ''; item.image_hash = ''
            item.save(update_fields=['gallery_source', 'image', 'image_hash', 'updated_at'])
            messages.success(request, 'התצפית כבר לא מציגה את התמונה הקיימת בגלריה.')
        elif item.gallery_references.filter(deleted_at__isnull=True).exists():
            others = ', '.join(str(x) for x in item.gallery_references.filter(deleted_at__isnull=True)[:5])
            messages.error(request, f'התמונה מוצגת גם בתצפיות אחרות כתמונה קיימת בגלריה ({others}). יש להסיר אותה מהן קודם.')
        else:
            from .media_transfer import delete_image_if_unused
            old_name = item.image.name
            item.image = ''
            item.image_hash = ''
            item.save(update_fields=['image', 'image_hash', 'updated_at'])
            delete_image_if_unused(old_name)
            messages.success(request, 'התמונה נמחקה.')
    elif action == 'delete_video':
        if is_defining:
            messages.error(request, 'לא ניתן למחוק את קישור הסרטון כאשר התצפית מגדירה את המין. יש להסיר קודם את התצפית מהמין.')
        elif not item.video_url:
            messages.error(request, 'לתצפית זו אין קישור סרטון.')
        else:
            item.video_url = ''
            item.save(update_fields=['video_url', 'updated_at'])
            messages.success(request, 'קישור הסרטון נמחק.')
    else:
        messages.error(request, 'פעולה לא מוכרת.')
    return redirect('observation-edit', pk=item.pk)


def site_image(request,key):
    item=get_object_or_404(SiteImage,key=key)
    if not item.image: raise Http404
    response=FileResponse(item.image.open('rb'),content_type='image/jpeg')
    response['Cache-Control']='public, max-age=600'
    return response


def local_video(request, pk):
    """The observation's local (Mac) copy of its YouTube video -- managers only (local_videos.py). 404 when the copy
    is not recorded or not on this machine (e.g. the live site)."""
    from .local_videos import local_video_path, file_response
    if not is_manager(request.user): raise Http404
    item = get_object_or_404(Sample.objects.select_related('trip'), pk=pk)
    path = local_video_path(item) if item.video_url else None
    if path is None or not path.is_file(): raise Http404
    return file_response(request, path)


def photo(request,pk):
    """An observation's photo (photos.py): ?size=thumb a cached small copy for the gallery's cards; a public photo at
    its current version (?v=) cached by the browser for a year, other public requests checked on every load (ETag);
    a photo that is not public never cached."""
    from django.http import HttpResponseNotModified
    from .photos import VERSION_LENGTH, thumbnail_path
    item=get_object_or_404(Sample,pk=pk)
    public=not item.deleted_at and item.status=='published'
    if not (public or is_manager(request.user) or (not item.deleted_at and item.owner_id==getattr(request.user,'id',None))): raise Http404
    if not item.image: raise Http404
    thumb=request.GET.get('size')=='thumb'
    etag=f'"{item.image_hash}{"-t" if thumb else ""}"' if item.image_hash else None
    # Only an address that carries the photo's current version (?v=, photos.photo_url) may be kept unasked: any other
    # (the edit form's preview, the observations list, the species page's thumbnails) is checked with the server on
    # every load -- an unchanged photo answers 304 at once, a replaced one shows at once. It used to be kept for 5
    # minutes, so a just-replaced photo looked unchanged and was uploaded again and again.
    current=bool(item.image_hash) and request.GET.get('v')==item.image_hash[:VERSION_LENGTH]
    if public and etag and request.headers.get('If-None-Match')==etag:
        response=HttpResponseNotModified(); response['ETag']=etag
        response['Cache-Control']='public, max-age=31536000, immutable' if current else 'no-cache'
        return response
    # A photo whose file is not in this environment's storage (not transferred yet, /admin/images/) is "not found",
    # not a server error.
    try:
        path=thumbnail_path(item) if thumb else None
        handle=path.open('rb') if path else item.image.open('rb')
    except OSError: raise Http404
    response=FileResponse(handle,content_type='image/jpeg')
    if not public:
        response['Cache-Control']='private, no-store'
    else:
        response['Cache-Control']='public, max-age=31536000, immutable' if current else 'no-cache'
        if etag: response['ETag']=etag
    return response
