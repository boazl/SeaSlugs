"""Serve the same curated gallery locally and on the static host."""
from django.conf import settings
from django.http import FileResponse, Http404
from observations.photos import photo_url

FILES = {
    'index.html': 'text/html; charset=utf-8',
    'styles.css': 'text/css; charset=utf-8',
    'site-header.css': 'text/css; charset=utf-8',
    'app.js': 'text/javascript; charset=utf-8',
    'youtube-fallback.js': 'text/javascript; charset=utf-8',
    'catalog.js': 'text/javascript; charset=utf-8',
    'intro-photo.jpg': 'image/jpeg',
}

def _build_catalog_base():
    """The visitor-independent part of /catalog.js: species, collections, areas, regions, sites, trips, taxa.
    Built once and kept for settings.CATALOG_CACHE_SECONDS by observations/catalog_cache.py, so a crawler
    that loads the gallery again and again does not rebuild it on every request."""
    from observations.models import Sample, SpeciesArea, TaxonOrder, TaxonFamily, TaxonGenus, youtube_id

    def media_stats(s):
        return {'rating_image': s.audience_image_rating, 'rating_video': s.audience_video_rating,
                'views_image': s.image_views, 'views_video': s.video_views}

    # The spotters credited in the catalogue, by username (the /?spotter= address): name in each language (spotters.py).
    from observations.spotters import spotter_label
    spotters_out = {}

    def spotter_out(s):
        user = s.credited_spotter
        if user is None:
            return None
        spotters_out.setdefault(user.get_username(), {'label': spotter_label(user), 'label_en': spotter_label(user, 'en')})
        return user.get_username()

    def sample_out(s, region):
        return {
            'sample_id': s.pk, 'trip_id': s.trip_id,
            'region': str(region.pk), 'site': str(s.site_id) if s.site_id else None,
            # 'photographer' is the observation owner's Hebrew full name -- language-invariant, so it is the
            # filter/identity value (see photographerCount and the photographer checkbox
            # filter in app.js). 'photographer_he'/'photographer_en' are only for display,
            # so a registered user's credit shows in the page's own language (see
            # sampleSubtitle/collectionSubtitle/buildSpeciesCard in app.js).
            'photographer': s.photographer_name,
            # the owner's user id: the photographer-tracking rule (app.js photoCredit) compares it with the
            # signed-in visitor's (data['viewer'])
            'owner': s.owner_id,
            'photographer_he': s.photographer_display_name('he'),
            'photographer_en': s.photographer_display_name('en'),
            'spotter': spotter_out(s),
            'year': s.trip.year, 'month': s.trip.month,
            'video_id': youtube_id(s.video_url) if s.video_url else None,
            # the English version of the video (Sample.video_url_en), played in the English view
            'video_id_en': youtube_id(s.video_url_en) if s.video_url and s.video_url_en else None,
            'image_url': photo_url(s) if s.image else None,
            'thumbnail': photo_url(s, thumb=True) if s.image else s.thumbnail,
            # The audience ratings and views of its photo / video (observations/ratings.py) -- never shown in
            # the gallery, only sorted by (app.js MEDIA_SORTS).
            **media_stats(s),
        }

    # Taxon lookups, keyed by the exact Species.genus/family/order text values, used to
    # resolve each species to its curated TaxonGenus -> TaxonFamily -> TaxonOrder chain.
    # Going through genus (the finest text field) picks up any suborder/subfamily-specific
    # row the family/order was manually reassigned to in admin, not just the auto-built
    # blank-sub_order/sub_family "base" row -- see build_taxonomy_tables.py. A species with
    # no genus match falls back to a family/order match against the base row only, since a
    # bare family/order text value can't identify a specific suborder/subfamily row on its own.
    taxon_genus_by_name = {g.name: g for g in TaxonGenus.objects.select_related('family', 'family__order', 'defining_sample')}
    taxon_family_by_name = {f.name: f for f in TaxonFamily.objects.filter(sub_family='').select_related('order', 'defining_sample')}
    taxon_order_by_name = {o.name: o for o in TaxonOrder.objects.filter(sub_order='', superfamily='').select_related('defining_sample')}

    def resolve_taxon_chain(species):
        # A handful of species have a blank genus column even though their scientific name
        # clearly starts with one (e.g. "Coryphellina iurmanovi" with genus=''). Fall back to
        # that leading word for RESOLUTION only -- it's never written back to Species.genus.
        genus_text = species.genus or (species.scientific_name.split()[0] if species.scientific_name else '')
        genus_obj = taxon_genus_by_name.get(genus_text) if genus_text else None
        family_obj = genus_obj.family if (genus_obj and genus_obj.family_id) else (
            taxon_family_by_name.get(species.family) if species.family else None)
        order_obj = family_obj.order if (family_obj and family_obj.order_id) else (
            taxon_order_by_name.get(species.order) if species.order else None)
        return order_obj, family_obj, genus_obj

    def display_sub_order(order_obj):
        return order_obj.display_sub_order if order_obj else ''

    def taxon_rank(value):
        return (1, '') if not value else (0, value)

    def species_sort_key(order_obj, family_obj, genus_obj, species):
        return (
            taxon_rank(order_obj.taxonomic_order if order_obj else ''),
            order_obj.name if order_obj else '', order_obj.sub_order if order_obj else '',
            taxon_rank(family_obj.taxonomic_order if family_obj else ''),
            family_obj.name if family_obj else '', family_obj.sub_family if family_obj else '',
            taxon_rank(genus_obj.taxonomic_order if genus_obj else ''),
            genus_obj.name if genus_obj else '',
            taxon_rank(species.phylogenetic_order),
            species.scientific_name,
        )

    taxa_orders, taxa_families, taxa_genera = {}, {}, {}
    # a taxon card shows its own order/family/genus observation, else its defining sample
    from observations.defining import display_sample, own_kind_samples
    own_kind = own_kind_samples()

    def taxon_media(defining_sample):
        if not defining_sample or defining_sample.status != 'published' or defining_sample.deleted_at:
            return None, None, None
        if not (defining_sample.image or defining_sample.video_url):
            return None, None, None
        thumbnail = photo_url(defining_sample, thumb=True) if defining_sample.image else defining_sample.thumbnail
        image_url = photo_url(defining_sample) if defining_sample.image else None
        video_id = youtube_id(defining_sample.video_url) if defining_sample.video_url else None
        return thumbnail, image_url, video_id

    def taxon_label_pair(obj, sub_value):
        # The scientific (Latin) name is always the primary/leading part of the label --
        # the Hebrew or English common name (when set) is added afterwards in parens, the
        # same way species cards show the scientific name first and the common name below.
        suffix = f' ({sub_value})' if sub_value else ''
        latin = obj.name + suffix
        label = latin + (f' ({obj.name_he})' if obj.name_he else '')
        label_en = latin + (f' ({obj.name_en})' if obj.name_en else '')
        return label, label_en

    def register_taxon(dest, obj, sub_value):
        key = str(obj.pk)
        if key not in dest:
            thumbnail, image_url, video_id = taxon_media(display_sample(obj, own_kind))
            label, label_en = taxon_label_pair(obj, sub_value)
            dest[key] = {'label': label, 'label_en': label_en, 'thumbnail': thumbnail, 'image_url': image_url, 'video_id': video_id,
                         # obj.name -- the plain taxon name (never the sub_value-qualified
                         # label above) -- lets app.js link a family/genus panel straight to
                         # its public page (/family/<name>/, /genus/<name>/); order panels
                         # link by id (/order/<pk>/), since one order name has several rows.
                         'name': obj.name,
                         # the row's own id: sub-order / superfamily cards link to /order/<pk>/ with it
                         'pk': obj.pk}
            if sub_value is not None:
                dest[key]['sub_value'] = sub_value
        return key

    areas = SpeciesArea.objects.select_related('species', 'country', 'sea', 'defining_sample')
    species_out, area_labels, region_out, site_out, trip_out = [], {}, {}, {}, {}
    trip_objects = {}  # trip_id -> its (already select_related) DiveTrip instance, for the species_count merge below
    sortable = []
    for area in areas:
        defining = area.defining_sample
        if not defining or defining.status != 'published' or defining.deleted_at or not (defining.image or defining.video_url):
            continue  # a species shows in the gallery only through a valid defining sample
        # One area per SEA (not per country+sea): the Red Sea is one filter button however many
        # countries' coasts it was observed from.
        area_key = f'sea-{area.sea_id}'
        # 'code': the sea's short code in shareable gallery links (/?area=med -- Sea.url_code, app.js).
        area_labels[area_key] = {'label': area.sea.name, 'label_en': area.sea.name_en or area.sea.name, 'code': area.sea.gallery_code}
        samples_qs = Sample.objects.filter(
            kind='species', species_id=area.species_id, status='published', deleted_at__isnull=True,
            trip__country_id=area.country_id, trip__region__sea_id=area.sea_id, trip__year__isnull=False,
            species_other='', site_other='', undetermined_variant=area.undetermined_variant,
        ).select_related('trip', 'trip__region', 'site', 'owner', 'owner__profile', 'spotter__profile', 'trip__spotter__profile').order_by('created_at', 'pk')
        samples = []
        for s in samples_qs:
            region = s.trip.region
            region_out[str(region.pk)] = {'label': region.name, 'label_en': region.name_en or region.name, 'area': area_key}
            if s.site_id:
                site_out[str(s.site_id)] = {'label': s.site.name, 'label_en': s.site.name_en or s.site.name, 'region': str(region.pk)}
            trip_out[str(s.trip_id)] = {'label': s.trip.title, 'area': area_key}
            trip_objects[s.trip_id] = s.trip
            samples.append(sample_out(s, region))
        if not samples:
            continue  # area exists but its samples are no longer published/complete
        primary = next((x for x in samples if x['sample_id'] == area.defining_sample_id), samples[0])
        order_obj, family_obj, genus_obj = resolve_taxon_chain(area.species)
        entry = {
            'area_id': area.pk, 'species_id': area.species_id, 'area': area_key,
            'slug': area.slug,
            # Two areas can share one bare catalog species (e.g. "Coryphellina sp.") while
            # the photographer has told them apart with an undetermined_variant letter
            # (see Sample.undetermined_variant / SpeciesArea.undetermined_variant) --
            # the card title carries that letter too, so the two cards aren't identical.
            # ... and the defining observation's cf./aff. and life stage, as on its photo label (SpeciesArea.display_name)
            'title': area.display_name,
            'name_he': area.species.name_he, 'name_en': area.species.name_en,
            'epithet': area.species.species,
            # the area's undetermined_variant letter: with the species it decides which cards are one species
            # (app.js sameSpeciesKey, gallery_data.same_species_areas)
            'variant': area.undetermined_variant,
            'author': (area.species.author or '').strip(),
            # an undescribed "sp." species: the publication that numbered it, shown as "(Source: ...)" (app.js authorText)
            'source': area.species.source_display if area.species.is_undescribed else '',
            # Species.is_migrant, straight through -- drives the "migrant species" area
            # filter button in app.js (a species-level flag, not species+area-specific,
            # so it's the same for every area entry of the same species).
            'is_migrant': area.species.is_migrant,
            # Species.first/last_observed_year (first and latest documented record in the
            # Mediterranean) -- shown on the cards, and sortable, under the migrant filter.
            'first_observed_year': area.species.first_observed_year,
            'last_observed_year': area.species.last_observed_year,
            # The genus/family filter+search values are the CURATED names (via genus_obj/
            # family_obj, already resolved above), not the species' raw genus/family text --
            # both fields are blank on many species whose genus is still resolvable (via
            # TaxonGenus, or via the scientific-name fallback in resolve_taxon_chain), which
            # used to make the family filter miss real families entirely (e.g. Myrrhinidae for
            # every observed Phyllodesmium species with family='') and would have hidden those
            # species outright had the family filter been used to select them. Falls back to
            # the raw text only when nothing resolved it, same as the order field above.
            'genus': genus_obj.name if genus_obj else area.species.genus,
            'family': family_obj.name if family_obj else area.species.family,
            # The order filter/search value is the CURATED order name (via order_obj,
            # already resolved above), not the species' raw order text -- Species.order
            # sometimes still carries a legacy synonym (e.g. "Doridida" for Nudibranchia) or
            # a "Not assigned" placeholder, which used to leak into the gallery's order
            # filter as bogus, disconnected options. Falls back to the raw text only when it
            # isn't one of those placeholder values and nothing resolved it, so a species
            # without a matching TaxonOrder row yet doesn't just disappear from the filter.
            'order': order_obj.name if order_obj else (area.species.order if area.species.order not in ('', 'Not assigned') else ''),
            # The family's curated superfamily (blank when not yet classified), for the
            # superfamily filter -- sits between suborder and family in the taxonomic
            # hierarchy the gallery filters by.
            'superfamily': family_obj.superfamily if family_obj else '',
            # Resolved via the TaxonGenus -> TaxonFamily -> TaxonOrder chain above: the
            # suborder this species' order was curated into (blank when none), and the
            # ids used both to filter by suborder and to detect group transitions for the
            # taxonomic-sort panel headings in app.js.
            'sub_order': display_sub_order(order_obj),
            'taxon_order_id': str(order_obj.pk) if order_obj else None,
            'taxon_family_id': str(family_obj.pk) if family_obj else None,
            'taxon_genus_id': str(genus_obj.pk) if genus_obj else None,
            'thumbnail': primary['thumbnail'], 'image_url': primary['image_url'], 'video_id': primary['video_id'],
            # the observation whose picture the card shows by default (its photographer is credited under it)
            'defining_sample_id': primary['sample_id'],
            # Where/when the card's own photo was taken (the defining sample's, not
            # necessarily the whole species-in-area's) -- shown on the card instead of
            # the coarser country+sea area label, e.g. "Anilao, 2017" rather than
            # "Philippines · Indo Pacific".
            'region': primary['region'], 'year': primary['year'],
            'samples': samples,
        }
        if order_obj:
            register_taxon(taxa_orders, order_obj, display_sub_order(order_obj))
        if family_obj:
            register_taxon(taxa_families, family_obj, family_obj.sub_family)
        if genus_obj:
            register_taxon(taxa_genera, genus_obj, None)
        sortable.append((species_sort_key(order_obj, family_obj, genus_obj, area.species), entry))

    sortable.sort(key=lambda pair: pair[0])
    species_out = [entry for _, entry in sortable]

    collection_rows = Sample.objects.filter(
        status='published', deleted_at__isnull=True, kind='collection', species__isnull=True,
        trip__isnull=False, trip__country__isnull=False, trip__region__isnull=False, trip__year__isnull=False,
        species_other='', site_other='',
    ).select_related('trip', 'trip__region', 'trip__country', 'owner', 'owner__profile', 'spotter__profile', 'trip__spotter__profile').order_by('gallery_order', 'pk')
    collections_out = []
    for item in collection_rows:
        region = item.trip.region
        area_key = f'sea-{region.sea_id}'
        region_out[str(region.pk)] = {'label': region.name, 'label_en': region.name_en or region.name, 'area': area_key}
        trip_out[str(item.trip_id)] = {'label': item.trip.title, 'area': area_key}
        trip_objects[item.trip_id] = item.trip
        collections_out.append({
            'sample_id': item.pk, 'trip_id': item.trip_id, 'trip_code': item.trip.code,   # its page: /trip/<code>/
            'title': item.title, 'title_en': item.title_en,
            'photographer': item.photographer_name,
            'owner': item.owner_id,
            'photographer_he': item.photographer_display_name('he'),
            'photographer_en': item.photographer_display_name('en'),
            'spotter': spotter_out(item),
            'area': area_key,
            'region': str(region.pk), 'year': item.trip.year, 'month': item.trip.month,
            'country': item.trip.country.name, 'country_en': item.trip.country.name_en or item.trip.country.name,
            'video_id': youtube_id(item.video_url) if item.video_url else None,
            'video_id_en': youtube_id(item.video_url_en) if item.video_url and item.video_url_en else None,
            'image_url': photo_url(item) if item.image else None,
            'thumbnail': photo_url(item, thumb=True) if item.image else item.thumbnail,
            'species_count': item.trip.display_species_count,
            **media_stats(item),
        })

    # One species_count per distinct trip (not per sample/collection row) -- reused
    # from display_species_count so the trip filter dropdown never disagrees with the
    # count already shown on collection cards (see collections_out above), rather than
    # recomputing the same rule a third time here.
    for trip_id, trip in trip_objects.items():
        trip_out[str(trip_id)]['species_count'] = trip.display_species_count
    # A summary trip (DiveTrip.summary_trip) holds the species of the trips it sums up: the gallery's trip filter
    # (app.js tripFamily) matches their observations too.
    from observations.models import DiveTrip
    for summary_id, sub_id in DiveTrip.objects.filter(summary_trip_id__in=[int(k) for k in trip_out]).values_list('summary_trip_id', 'pk'):
        trip_out[str(summary_id)].setdefault('sub_trips', []).append(str(sub_id))

    # order name -> pk of the TaxonOrder row whose page holds the whole order (observations.views.order_base_rows):
    # the gallery's order cards link there.
    from observations.views import order_base_rows
    order_pages = {name: row.pk for name, row in order_base_rows().items()}
    # The order cards take their curated photo from the base row, which no species may resolve to (all the
    # species of Nudibranchia sit on its sub-order rows), so make sure that row is in the taxa list too.
    for row in order_base_rows().values():
        register_taxon(taxa_orders, row, display_sub_order(row))
    # superfamily name -> the entry of its row in the orders table (label, curated photo, page id), for the
    # gallery's superfamily cards -- the same entry a sub-order card gets from its row.
    taxa_superfamilies = {}
    for sf in TaxonOrder.objects.filter(rank=TaxonOrder.Rank.SUPERFAMILY).select_related('defining_sample'):
        register_taxon(taxa_superfamilies, sf, None)
        entry = taxa_superfamilies.pop(str(sf.pk))
        entry.update(label=sf.superfamily + (f' ({sf.name_he})' if sf.name_he else ''),
                     label_en=sf.superfamily + (f' ({sf.name_en})' if sf.name_en else ''), name=sf.superfamily)
        taxa_superfamilies[sf.superfamily] = entry
    taxa = {'orders': taxa_orders, 'families': taxa_families, 'genera': taxa_genera,
            'superfamilies': taxa_superfamilies, 'order_pages': order_pages}
    return {'species': species_out, 'collections': collections_out, 'areas': area_labels, 'regions': region_out,
            'sites': site_out, 'trips': trip_out, 'spotters': spotters_out, 'taxa': taxa}


def gallery_file(request, filename='index.html'):
    if filename == 'index.html' and request.path != '/':
        # /index.html is the same page as / -- one address per page. The static assets keep their own paths.
        from django.http import HttpResponsePermanentRedirect
        query = request.META.get('QUERY_STRING', '')
        return HttpResponsePermanentRedirect('/' + (f'?{query}' if query else ''))
    if filename == 'index.html' and request.GET.get('lang') not in ('he', 'en'):
        # No language in the address: a visitor whose remembered language (cookie) or, on a first visit, browser
        # language is English goes to the English home page, every other parameter kept (i18n.get_lang).
        from observations.i18n import get_lang
        if get_lang(request) == 'en':
            from django.http import HttpResponseRedirect
            params = request.GET.copy()
            params['lang'] = 'en'
            response = HttpResponseRedirect('/?' + params.urlencode())
            response['Cache-Control'] = 'private, no-store'
            response['Vary'] = 'Cookie, Accept-Language'
            return response
    if filename == 'index.html':
        from django.template import engines
        from django.http import HttpResponse
        from observations.models import SiteImage
        has_site_image = SiteImage.objects.filter(key='intro_photo').exclude(image='').exists()
        from observations.home_text import home_text_all, home_lang
        lang = home_lang(request)
        HOME_TEXT = home_text_all()
        from observations.home_content import home_sections
        sections, sections_both = home_sections(lang, request, has_site_image)
        from observations.articles import home_articles_html
        for code, html in ((code, home_articles_html(code)) for code in ('he', 'en')):
            sections_both[code] = {**sections_both[code], 'articles': str(html)}
        sections = sections_both[lang]
        template = engines['django'].from_string((settings.BASE_DIR / 'dist' / filename).read_text())
        # A manager's gallery marks videos with no local (Mac) copy in red (observations/local_videos.py, app.js).
        from observations.views import is_manager
        local_videos = drive_videos = None
        if is_manager(request.user):
            from observations.local_videos import gallery_statuses, gallery_drive_ids
            local_videos = gallery_statuses()
            # and filters (alphabetical sort only) by photo / video / Google Drive copy (app.js mediaMatches)
            drive_videos = gallery_drive_ids()
        response = HttpResponse(template.render({
            'has_site_image': has_site_image, 'lang': lang, 'home': HOME_TEXT[lang], 'home_text': HOME_TEXT,
            'sections': sections, 'sections_both': sections_both, 'local_videos': local_videos,
            'drive_videos': drive_videos,
            # A manager gets a button that copies a link to the gallery view on screen (app.js #copyLink).
            'is_manager': is_manager(request.user),
        }, request))
        response['Cache-Control'] = 'private, no-store'
        return response

    if filename == 'catalog.js':
        import json
        from django.http import HttpResponse
        from observations.catalog_cache import catalog_base_text
        # The shared part comes from the short-lived cache (observations/catalog_cache.py); the signed-in visitor
        # (None for an anonymous one) and his own stars are per request: the cards credit and frame pictures by
        # observations/photo_credit.py's rule (app.js photoCredit). catalog.js is no-store.
        from observations.photo_credit import viewer_data
        from observations.ratings import my_rating_map
        def dump(value):
            return json.dumps(value, ensure_ascii=False).replace('<', '\u003c')
        # the same text as json.dumps({**base, 'viewer': ..., 'my_ratings': ...}): the cached base without its
        # closing brace, then the per-visitor keys (observations/catalog_cache.catalog_base_text)
        text = (catalog_base_text(_build_catalog_base)
                + ', "viewer": ' + dump(viewer_data(request.user))
                # the visitor's own stars (a member's, or a guest's by his rating cookie), for the "my rating" sorts
                + ', "my_ratings": ' + dump(my_rating_map(request)) + '}')
        response = HttpResponse('window.SEASLUGS = ' + text + ';', content_type='text/javascript; charset=utf-8')
        response['Cache-Control'] = 'no-store'
        return response

    if filename not in FILES:
        raise Http404
    return FileResponse((settings.BASE_DIR / 'dist' / filename).open('rb'), content_type=FILES[filename])


def health(request):
    from django.http import JsonResponse
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ok"})


# A personal opt-out of the site's Google Analytics tag (see base.html, dist/index.html,
# species_page.html and genus_page.html, which all skip the gtag.js snippet when this
# cookie is "1") -- for Boaz's own browser, so his own visits never reach GA4 even if his
# IP address changes. Deliberately unauthenticated (like a standard analytics opt-out link)
# and not linked from anywhere in the public navigation -- reaching either URL at all is
# the only "permission" this needs, the same way Google's own analytics opt-out works.
_EXCLUDE_ANALYTICS_COOKIE = 'exclude_analytics'
_EXCLUDE_ANALYTICS_MAX_AGE = 60 * 60 * 24 * 366  # a little over a year


def analytics_exclude(request):
    from django.http import HttpResponse
    response = HttpResponse('מעקב Google Analytics באתר בוטל עבור הדפדפן הזה.')
    response.set_cookie(
        _EXCLUDE_ANALYTICS_COOKIE, '1', max_age=_EXCLUDE_ANALYTICS_MAX_AGE, path='/',
        secure=settings.PRODUCTION, httponly=True, samesite='Lax',
    )
    return response


def analytics_include(request):
    from django.http import HttpResponse
    response = HttpResponse('מעקב Google Analytics באתר הופעל מחדש עבור הדפדפן הזה.')
    response.delete_cookie(_EXCLUDE_ANALYTICS_COOKIE, path='/', samesite='Lax')
    return response


# Paths a search engine has no business crawling: the admin and owner tools, the analytics
# opt-out switches, and the signed-in community forms (login, sign-up, profile, the
# observation forms and their autocomplete endpoints, and the members-only listing itself,
# whose "$" keeps /observations/trips/ and the public /observations/<pk>/photo/ images --
# the og:image of every species page -- crawlable).
ROBOTS_DISALLOW = (
    '/admin/', '/analytics/', '/observations/$', '/observations/new/', '/observations/trips/new/',
    '/observations/species-search/', '/observations/species-area-status/',
    '/observations/login/', '/observations/logout/', '/observations/signup/',
    '/observations/profile/', '/observations/partners/',
    '/observations/trips/manage/', '/observations/trips/add/', '/observations/trips/suggest/',
    '/observations/home-text/', '/observations/image-search/', '/observations/sites/new/', '/observations/species/new/',
    '/forum/new/', '/webhooks/',
    # per-observation rating / view-count endpoints the gallery's script calls: no content, and a rendering crawler
    # (OAI-SearchBot) fired dozens of them per page in parallel
    '/observations/*/rating/', '/observations/*/viewed/',
)


def robots_txt(request):
    """/robots.txt -- points crawlers at /sitemap.xml on the real domain (the Site row, as
    the sitemap itself does) and keeps them out of the private and admin paths above."""
    from django.contrib.sites.models import Site
    from django.http import HttpResponse
    lines = ['User-agent: *'] + [f'Disallow: {path}' for path in ROBOTS_DISALLOW]
    lines += ['', f'Sitemap: https://{Site.objects.get_current().domain}/sitemap.xml', '']
    response = HttpResponse('\n'.join(lines), content_type='text/plain; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=86400'
    return response
