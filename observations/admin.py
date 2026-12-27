from django import forms
from django.contrib import admin, messages
from django.shortcuts import redirect
from django.utils.html import escape as html_escape
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.urls import reverse
from .forms import SampleForm, SampleChangelistForm, taxonomy_for_form, species_name_options
from .reference_links import link_kind
from .models import Article, ArticleBlock, ArticleReference, SpeciesPublicationName, Country, Sea, Region, Site, Species, Profile, Sample, DiveTrip, SiteImage, SpeciesArea, TaxonOrder, TaxonFamily, TaxonGenus, SampleKind, IdentificationQualifier, LifeStage

for model in [Country,Sea,Site,Profile,SiteImage,SampleKind]: admin.site.register(model)


@admin.register(Region)
class RegionAdmin(admin.ModelAdmin):
    # trip_code is the region's letter(s) in a dive trip's code (e.g. the I in I26Aug).
    list_display = ['name', 'name_en', 'country', 'sea', 'trip_code']
    list_editable = ['trip_code']
    search_fields = ['name', 'name_en']


class ProfileInline(admin.StackedInline):
    model = Profile
    can_delete = False
    verbose_name_plural = 'פרופיל'
    fields = ['must_change_password','first_name_en','last_name_en','phone','macro_diver','visible_to_members','countries','regions','bio','bio_en','trip_code']
    filter_horizontal = ['countries','regions']


admin.site.unregister(User)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    inlines = [ProfileInline]

class DatalistTextInput(forms.TextInput):
    """A plain single-line text input paired with an HTML5 <datalist> of suggested
    values -- a dropdown-with-autocomplete UX for a free-text field, without constraining
    it to a fixed choice list (existing values outside the list still save/display fine).
    Species.order/family are plain TextFields, not ForeignKeys to TaxonOrder/TaxonFamily
    (those curated tables are matched against this text elsewhere, e.g. build_taxonomy_
    tables) -- turning them into a *real* ForeignKey-backed autocomplete like TaxonFamily.
    order/TaxonGenus.family use would need a schema migration and touches everywhere this
    text is read (templates, the catalog.js builder, management commands, tests), so this
    keeps the storage and every other code path unchanged."""
    def __init__(self, datalist_options=(), attrs=None):
        super().__init__(attrs)
        self.datalist_options = list(datalist_options)
    def render(self, name, value, attrs=None, renderer=None):
        attrs = dict(attrs or {})
        list_id = f"{attrs.get('id', name)}__datalist"
        attrs['list'] = list_id
        input_html = super().render(name, value, attrs, renderer)
        options_html = ''.join(f'<option value="{html_escape(opt)}">' for opt in self.datalist_options)
        # mark_safe: SafeString + str is a plain str, which the admin's change form would escape
        return mark_safe(input_html + f'<datalist id="{list_id}">{options_html}</datalist>')


class SpeciesAdminForm(forms.ModelForm):
    """genus + species are what a species IS (the scientific name is derived from them), so
    the admin insists on both -- the model itself stays lenient for importers that only know
    a full name (see Species.sync_scientific_name)."""
    class Meta:
        model = Species
        fields = '__all__'
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['genus'].required = True
        self.fields['species'].required = True
        self.fields['genus'].widget = forms.TextInput()
        self.fields['species'].widget = forms.TextInput()
        self.fields['species'].help_text = 'אפשר לכלול סימון זהות פתוחה, למשל "cf. strigata" או "sp. 7".'


class SaveAndViewMixin:
    """A "save and view the page on the site" button next to Save, for each public page of the row
    (submit_line.html): it saves like Save and then opens that page instead of the table."""
    def site_pages(self, obj):
        """[(label, url)] -- the label starts with "צפייה ב..." (the button reads "שמירה וצפייה ב...")."""
        return []

    def render_change_form(self, request, context, add=False, change=False, form_url='', obj=None):
        context['site_pages'] = self.site_pages(obj) if obj is not None and obj.pk else []
        return super().render_change_form(request, context, add=add, change=change, form_url=form_url, obj=obj)

    def response_change(self, request, obj):
        choice = request.POST.get('_save_and_view')
        if choice is not None:
            pages = self.site_pages(obj)
            try: label, url = pages[int(choice)]
            except (ValueError, IndexError):
                # the page no longer exists after this save (e.g. nothing left to show): back to the form
                self.message_user(request, 'השינויים נשמרו, אבל הדף כבר לא קיים באתר.', messages.WARNING)
                return redirect(request.path)
            self.message_user(request, f'"{obj}" נשמר.', messages.SUCCESS)
            return redirect(url)
        return super().response_change(request, obj)


def species_site_pages(species):
    """[(button label, url)] for every public gallery page of the species -- areas whose defining
    sample is a published, publicly showable one (the same rule the gallery itself uses)."""
    from .gallery_data import area_is_live
    areas = [a for a in species.areas.select_related('country', 'sea', 'defining_sample').order_by('country__name', 'sea__name', 'undetermined_variant', 'pk')
             if a.slug and area_is_live(a)]
    pages = []
    for area in areas:
        label = 'צפייה בדף המין' if len(areas) == 1 else f'צפייה בדף המין — {area.country} · {area.sea}' + (f' ({area.undetermined_variant})' if area.undetermined_variant else '')
        pages.append((label, reverse('species-page', args=[area.slug])))
    return pages


class SpeciesAreaNoteInline(admin.TabularInline):
    """The species' areas (one public page each) on the species form, so the page note of an area -- e.g. an
    uncertain identification at one site -- is written right here. The areas themselves come from the
    published observations, so none is added or removed here."""
    model = SpeciesArea
    verbose_name = 'הערה לעמוד המין באזור'
    verbose_name_plural = 'הערות לעמודי המין באזורים (מוצגות בעמוד של אותו אזור בלבד)'
    fields = ['area_page', 'note_he', 'note_en']
    readonly_fields = ['area_page']
    extra = 0
    can_delete = False
    formfield_overrides = {models.TextField: {'widget': forms.Textarea(attrs={'rows': 3, 'cols': 48})}}
    def has_add_permission(self, request, obj=None):
        return False
    @admin.display(description='אזור')
    def area_page(self, obj):
        label = ' · '.join(x for x in (obj.undetermined_variant, str(obj.country), str(obj.sea)) if x)
        if not obj.slug:
            return label
        return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', reverse('species-page', args=[obj.slug]), label)


class SpeciesPublicationNameInline(admin.TabularInline):
    """The name under which the species appears in a publication of the library (e.g. its 3rd-edition name in
    Gosliner, Valdés & Behrens) and the pages; saving links the publication to the species (guide_citations.py)."""
    model = SpeciesPublicationName
    extra = 0
    autocomplete_fields = ['article']
    fields = ['article', 'name', 'pages']


@admin.register(Species)
class SpeciesAdmin(SaveAndViewMixin, admin.ModelAdmin):
    form = SpeciesAdminForm
    autocomplete_fields = ['articles']
    inlines = [SpeciesAreaNoteInline, SpeciesPublicationNameInline]
    readonly_fields = ['scientific_name', 'full_name_display']
    def save_related(self, request, form, formsets, change):
        # after the form has set the picked articles: add the publications the species' sources point to -- its
        # name source and the publications that have a name for it (guide_citations.py)
        super().save_related(request, form, formsets, change)
        from .guide_citations import link_species
        link_species(form.instance)
    def site_pages(self, obj):
        # one per public gallery page of this species (a species observed in several areas has a page for each)
        return species_site_pages(obj)
    @admin.display(description='שם מלא כולל מחבר (נגזר)')
    def full_name_display(self, obj):
        return obj.full_name if obj and obj.pk else '—'
    @admin.display(description='קישור עזר', ordering='reference_link')
    def reference_link_view(self, obj):
        # Admin-only reference: opens a page showing what the species looks like.
        if not obj.reference_link:
            return '—'
        label = {'photo': '🖼 תמונות', 'worms': 'WoRMS'}.get(link_kind(obj.reference_link), 'קישור')
        return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', obj.reference_link, label)
    list_display = ['phylogenetic_order','scientific_name','reference_link_view','is_migrant','name_he','name_en','first_observed_year','last_observed_year','genus','species','author','family','order']
    # Migrant status is checked far more often than any other field is edited here, so it's
    # editable straight from the changelist (a checkbox + one "Save" for the whole page) --
    # no need to open a species' full change form just to flag it as migrant.
    list_editable = ['is_migrant','name_he','name_en','first_observed_year','last_observed_year','author','family','order']
    search_fields = ['scientific_name','genus','species','author','family','name_he']
    actions = ['fill_site_source']
    @admin.action(description='מקור השם מהתצפית הראשונה באתר (למיני sp. מסומנים שסימנתי בעצמי, כשהמקור ריק)')
    def fill_site_source(self, request, queryset):
        # The owner's own marks ("sp. A", or a number he gave): the source of the name is the site observation that
        # defines the species -- photographer, region, year (Species.site_source). Never overwrites a source.
        done, skipped = [], []
        for species in queryset:
            source = species.site_source() if species.is_marked_sp and not species.name_source.strip() else ''
            if source:
                species.name_source = source
                species.save(update_fields=['name_source'])
                done.append(species.scientific_name)
            else:
                skipped.append(species.scientific_name)
        if done:
            self.message_user(request, f'נקבע מקור ל-{len(done)} מינים: ' + ', '.join(done))
        if skipped:
            self.message_user(request, 'דולגו (לא sp. מסומן, כבר יש מקור, או אין תצפית מפורסמת): ' + ', '.join(skipped), level='warning')
    list_filter = ['order','family','genus','is_migrant']
    fieldsets = [
        ('זיהוי מדעי', {'fields':['phylogenetic_order','genus','species','author','original_genus','name_source','scientific_name','full_name_display','formatted_author','reference_author','full_species_name_with_order']}),
        ('סיווג טקסונומי', {'fields':['order','superfamily','family','accepted_genus','accepted_species']}),
        ('שמות ותפוצה', {'fields':['name_he','name_en','common_name','transliteration','language','distribution']}),
        ('תוכן לעמוד המין', {'fields':['description_he','description_en','identification_he','identification_en','similar_species_he','similar_species_en','size_from','size_to','size_max','link','reference_link','articles']}),
        ('בית גידול ותזונה', {'fields':['habitat','habitat_en','food','food_en','depth_min','depth_max','native_range_he','native_range_en']}),
        ('מין מהגר — הים התיכון', {'fields':['is_migrant','first_observed_year','first_record_place_he','first_record_place_en','last_observed_year','last_record_place_he','last_record_place_en','med_status_he','med_status_en','introduction_route_he','introduction_route_en']}),
        ('מקורות', {'fields':['sources']}),
    ]
    def _order_options(self):
        canonical = TaxonOrder.objects.exclude(name='').values_list('name', flat=True)
        existing = Species.objects.exclude(order='').values_list('order', flat=True)
        return sorted(set(canonical) | set(existing))
    def _family_options(self):
        canonical = TaxonFamily.objects.exclude(name='').values_list('name', flat=True)
        existing = Species.objects.exclude(family='').values_list('family', flat=True)
        return sorted(set(canonical) | set(existing))
    # Compact inputs for the changelist only (the full change form keeps its normal width):
    # the Hebrew/English names were taking far more of the row than they need, and the two
    # observed-year columns only ever hold four digits.
    changelist_input_widths = {'name_he': '9em', 'name_en': '9em', 'first_observed_year': '5em', 'last_observed_year': '5em'}
    def get_changelist_form(self, request, **kwargs):
        # Through Meta.widgets (not by editing base_fields): the changelist formset builds a
        # subclass of this form and regenerates its model fields, which would drop such edits.
        widgets = {name: (forms.NumberInput(attrs={'min': 1900, 'style': f'width:{width}'}) if name.endswith('_year')
                          else forms.TextInput(attrs={'style': f'width:{width}'}))
                   for name, width in self.changelist_input_widths.items()}
        return super().get_changelist_form(request, widgets=widgets, **kwargs)
    def formfield_for_dbfield(self, db_field, request, **kwargs):
        # author/family/order are plain TextFields, which Django would otherwise render as
        # a multi-line Textarea -- a single-line TextInput fits the changelist row (and the
        # change-form field) far better than that. family/order additionally get a
        # datalist of known values (see DatalistTextInput) so picking an existing
        # order/family doesn't mean retyping it from memory.
        if db_field.name == 'author':
            kwargs['widget'] = forms.TextInput
        elif db_field.name == 'order':
            kwargs['widget'] = DatalistTextInput(datalist_options=self._order_options())
        elif db_field.name == 'family':
            kwargs['widget'] = DatalistTextInput(datalist_options=self._family_options())
        return super().formfield_for_dbfield(db_field, request, **kwargs)

@admin.register(IdentificationQualifier)
class IdentificationQualifierAdmin(admin.ModelAdmin):
    # The values offered by a sample's "סימון זהות לא ודאית" field -- add new ones here.
    list_display = ['code', 'name', 'name_en']
    search_fields = ['code', 'name', 'name_en']


@admin.register(LifeStage)
class LifeStageAdmin(admin.ModelAdmin):
    # The values offered by a sample's "שלב חיים" field -- add new ones here.
    list_display = ['code', 'name', 'name_en']
    search_fields = ['code', 'name', 'name_en']


def gallery_taxon_ids(request):
    """The ids of the genera and families that have a species in the public gallery, read from
    the gallery's own catalog so the admin can never disagree with what visitors see.
    Cached for a minute (building the catalog is the slow part)."""
    ids = cache.get('gallery_taxon_ids')
    if ids is None:
        import json
        from config.views import gallery_file
        text = gallery_file(request, 'catalog.js').content.decode('utf-8')
        species = json.loads(text[text.index('{'):].rstrip().rstrip(';'))['species']
        ids = ({int(s['taxon_genus_id']) for s in species if s['taxon_genus_id']},
               {int(s['taxon_family_id']) for s in species if s['taxon_family_id']})
        cache.set('gallery_taxon_ids', ids, 60)
    return ids


class TaxonSplitListFilter(admin.SimpleListFilter):
    """Base of the two taxonomy filters on the genus and family changelists (see the subclasses).
    Beside each option: how many of the listed rows (genera or families) have species in the
    gallery -- what matters here -- and, small, how many the reference table holds in all."""
    template = 'admin/taxon_order_filter.html'
    prefix = ''                # path from the listed model to its TaxonFamily: 'family__' for genera
    gallery_index = 0          # which of gallery_taxon_ids()'s sets holds the listed model's ids

    def __init__(self, request, params, model, model_admin):
        self.gallery_ids = gallery_taxon_ids(request)[self.gallery_index]
        self.depths = {}
        super().__init__(request, params, model, model_admin)

    def condition(self, value):
        raise NotImplementedError

    def queryset(self, request, queryset):
        value = self.value()
        return queryset.filter(self.condition(value)) if value else None

    def get_facet_counts(self, pk_attname, filtered_qs):
        counts = {}
        for i, (value, _) in enumerate(self.lookup_choices):
            matching = models.Q(pk__in=filtered_qs.filter(self.condition(value)))
            counts[f'{i}__c'] = models.Count(pk_attname, filter=matching)
            counts[f'{i}__g'] = models.Count(pk_attname, filter=matching & models.Q(pk__in=self.gallery_ids))
        return counts

    def choices(self, changelist):
        counts = self.get_facet_queryset(changelist) if changelist.add_facets else None
        yield {'selected': self.value() is None, 'query_string': changelist.get_query_string(remove=[self.parameter_name]),
               'display': 'הכול'}
        for i, (value, label) in enumerate(self.lookup_choices):
            display = format_html('<span class="depth{}">{}</span>', self.depths.get(value, 0), label)
            if counts is not None:
                display = format_html('{} <span class="gal-count">{}</span> <span class="db-count">({})</span>',
                                      display, counts[f'{i}__g'], counts[f'{i}__c'])
            yield {'selected': self.value() == str(value), 'query_string': changelist.get_query_string({self.parameter_name: value}),
                   'display': display}


class TaxonOrderNameFilter(TaxonSplitListFilter):
    """The order, by name -- one option per order (TaxonOrder has several rows per name, one per
    sub-order group, which the second filter breaks down)."""
    title = 'סדרה (בגלריה, ובקטן: במאגר)'
    parameter_name = 'order_name'

    def lookups(self, request, model_admin):
        names = []
        for name in TaxonOrder.objects.values_list('name', flat=True):    # in the table's taxonomic order
            if name not in names:
                names.append(name)
        return [(name, name) for name in names]

    def condition(self, value):
        return models.Q(**{f'{self.prefix}order__name': value})


class TaxonGroupFilter(TaxonSplitListFilter):
    """Sub-orders and superfamilies, indented under the sub-order they belong to; narrowed to
    the chosen order when the order filter is set. Sub-orders are the ones the gallery shows
    (TaxonOrder.display_sub_order). Families of an order that has sub-orders but sit in none
    are listed under "Others", as in the gallery."""
    title = 'תת־סדרה / על־משפחה'
    parameter_name = 'group'

    def lookups(self, request, model_admin):
        only_order = request.GET.get('order_name')
        orders = {o.pk: o for o in TaxonOrder.objects.filter(superfamily='')}       # in the table's taxonomic order; the superfamily rows are not groups of families' own
        families = {}     # (order name, sub-order) -> superfamilies
        for order_id, superfamily in TaxonFamily.objects.exclude(superfamily='').values_list('order_id', 'superfamily'):
            if order_id in orders and '\\' not in superfamily:    # a few rows hold the import artifact "\N"
                o = orders[order_id]
                families.setdefault((o.name, o.display_sub_order), set()).add(superfamily)
        rows = []         # (order name, sub-order), in the table's order
        for o in orders.values():
            if (o.name, o.display_sub_order) not in rows and (not only_order or o.name == only_order):
                rows.append((o.name, o.display_sub_order))
        choices = []
        for name in dict.fromkeys(n for n, _ in rows):
            subs = [sub for n, sub in rows if n == name]
            subs = [sub for sub in subs if sub] + [sub for sub in subs if not sub]     # families with no sub-order: "Others", last
            has_subs = any(subs)
            for sub in subs:
                depth = 0
                if has_subs:
                    value = f'sub:{sub}' if sub else f'none:{name}'
                    if sub or families.get((name, sub)):
                        choices.append((value, sub or 'Others'))
                        self.depths[value] = 0
                    depth = 1
                for superfamily in sorted(families.get((name, sub), ())):
                    choices.append((f'sf:{superfamily}', superfamily))
                    self.depths[f'sf:{superfamily}'] = depth
        return choices

    def condition(self, value):
        kind, _, name = value.partition(':')
        if kind == 'sub':
            pks = [o.pk for o in TaxonOrder.objects.filter(superfamily='') if o.display_sub_order == name]
            return models.Q(**{f'{self.prefix}order__in': pks})
        if kind == 'none':
            pks = [o.pk for o in TaxonOrder.objects.filter(name=name, superfamily='') if not o.display_sub_order]
            return models.Q(**{f'{self.prefix}order__in': pks})
        return models.Q(**{f'{self.prefix}superfamily': name})


class TaxonFamilyOrderNameFilter(TaxonOrderNameFilter):
    gallery_index = 1


class TaxonFamilyGroupFilter(TaxonGroupFilter):
    gallery_index = 1


class TaxonGenusOrderNameFilter(TaxonOrderNameFilter):
    prefix = 'family__'


class TaxonGenusGroupFilter(TaxonGroupFilter):
    prefix = 'family__'


class DefiningSampleChoicesMixin:
    """The defining-sample select offers only the observations that may define this row, one level
    below it (see observations/defining.py) -- on a new row, none until it is saved."""
    class Media:
        js = ['observations/js/select_search.js']
    def get_form(self, request, obj=None, **kwargs):
        self._defining_row = obj
        return super().get_form(request, obj, **kwargs)
    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'defining_sample':
            from .defining import choices
            row = getattr(self, '_defining_row', None)
            kwargs['queryset'] = choices(row) if row is not None else Sample.objects.none()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class TaxonSitePageMixin(SaveAndViewMixin):
    """The row's public page (one with at least one gallery species; the page 404s otherwise)."""
    def site_page(self, obj):
        """(button label, url) or None."""
        raise NotImplementedError

    def site_pages(self, obj):
        page = self.site_page(obj)
        return [page] if page else []


@admin.register(TaxonOrder)
class TaxonOrderAdmin(DefiningSampleChoicesMixin, TaxonSitePageMixin, admin.ModelAdmin):
    """Orders, sub-orders and superfamilies in one table; the "rank" column says which each row is."""
    list_display = ['taxonomic_order', 'name', 'sub_order', 'superfamily', 'rank', 'name_he', 'name_en', 'defining_sample']
    list_filter = ['rank']
    search_fields = ['name', 'name_he', 'name_en', 'sub_order', 'superfamily']
    readonly_fields = ['rank']
    autocomplete_fields = ['articles']
    def site_page(self, obj):
        from .views import order_row_areas
        label = {'order': 'צפייה בדף הסדרה', 'suborder': 'צפייה בדף התת-סדרה', 'superfamily': 'צפייה בדף העל-משפחה'}[obj.rank]
        return (label, reverse('order-page', args=[obj.pk])) if order_row_areas(obj) else None


@admin.register(TaxonFamily)
class TaxonFamilyAdmin(DefiningSampleChoicesMixin, TaxonSitePageMixin, admin.ModelAdmin):
    show_facets = admin.ShowFacets.ALWAYS     # the order filter's counts are the point of it
    list_display = ['taxonomic_order', 'name', 'name_he', 'name_en', 'sub_family', 'superfamily', 'order', 'defining_sample']
    list_filter = [TaxonFamilyOrderNameFilter, TaxonFamilyGroupFilter]
    search_fields = ['name', 'name_he', 'name_en', 'sub_family', 'superfamily']
    autocomplete_fields = ['order', 'articles']
    def site_page(self, obj):
        from .views import gallery_areas
        return ('צפייה בדף המשפחה', reverse('family-page', args=[obj.name])) if any(a.taxon_family and a.taxon_family.name == obj.name for a in gallery_areas()) else None


@admin.register(TaxonGenus)
class TaxonGenusAdmin(DefiningSampleChoicesMixin, TaxonSitePageMixin, admin.ModelAdmin):
    show_facets = admin.ShowFacets.ALWAYS     # the order filter's counts are the point of it
    list_display = ['taxonomic_order', 'name', 'name_he', 'name_en', 'family', 'defining_sample']
    list_filter = [TaxonGenusOrderNameFilter, TaxonGenusGroupFilter]
    search_fields = ['name', 'name_he', 'name_en']
    autocomplete_fields = ['family', 'articles']
    def site_page(self, obj):
        from .views import gallery_areas
        return ('צפייה בדף הסוג', reverse('genus-page', args=[obj.name])) if any(a.taxon_genus and a.taxon_genus.pk == obj.pk for a in gallery_areas()) else None
    fieldsets = [
        ('זיהוי וסיווג', {'fields': ['name', 'name_he', 'name_en', 'family', 'taxonomic_order', 'defining_sample']}),
        ('תיאור וזיהוי', {'fields': ['description_he', 'description_en', 'identification_he', 'identification_en']}),
        ('קובץ זיהוי (תרשים, תמונות או מפתח)', {'fields': ['identification_file', 'identification_page', 'identification_file_en', 'identification_page_en', 'identification_caption', 'identification_caption_en', 'identification_source']}),
        ('מקורות ומאמרים', {'fields': ['sources', 'link', 'articles']}),
    ]
    actions = ['refresh_defining_samples']
    @admin.action(description='תיקון הדגימה המגדירה בכל הסדרות, המשפחות והסוגים לפי הכללים (מתעלם מהבחירה)')
    def refresh_defining_samples(self, request, queryset):
        from io import StringIO
        from django.core.management import call_command
        output = StringIO()
        call_command('assign_genus_defining_samples', '--apply', stdout=output)
        messages.success(request, output.getvalue().strip())


class SummaryTripSelect(forms.Select):
    """The trips that may sum up a trip, each option carrying its country, region and year for the filters of
    summary_trip_picker.js."""
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        trip = getattr(value, 'instance', None)
        if trip is not None:
            country = trip.country or (trip.region.country if trip.region_id else None)
            if country: option['attrs'].update({'data-country': country.pk, 'data-country-label': str(country)})
            if trip.region_id: option['attrs'].update({'data-region': trip.region_id, 'data-region-label': str(trip.region)})
            if trip.year: option['attrs']['data-year'] = trip.year
        return option


class SummaryTripChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, trip):
        when = f'{trip.month}/{trip.year}' if trip.month and trip.year else (str(trip.year) if trip.year else '')
        place = str(trip.region) if trip.region_id else trip.region_name
        details = ' · '.join(x for x in (place, when) if x)
        return f'{trip.title} ({details}) [{trip.code}]' if details else f'{trip.title} [{trip.code}]'


class DiveTripAdminForm(forms.ModelForm):
    """The summary trip is chosen among the trips that have no summary trip of their own (DiveTrip.summary_trip: one
    level only); a trip that sums up others cannot have one."""
    class Meta:
        model = DiveTrip
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import LIBRARY_TRIP_CODES
        choices = (DiveTrip.objects.filter(summary_trip__isnull=True).exclude(code__in=LIBRARY_TRIP_CODES)
                   .select_related('country', 'region', 'region__country').order_by('-year', '-month', 'title'))
        if self.instance.pk:
            choices = choices.exclude(pk=self.instance.pk)
        field = self.fields['summary_trip']
        self.fields['summary_trip'] = SummaryTripChoiceField(
            choices, required=False, label=field.label, help_text=field.help_text, widget=SummaryTripSelect)
        if self.instance.pk and self.instance.sub_trips.exists():
            self.fields['summary_trip'].disabled = True
            self.fields['summary_trip'].help_text = 'זהו מסע מסכם של מסעות אחרים, ולכן אין לו מסע מסכם משלו.'
        if 'spotter' in self.fields:
            from .spotters import setup_spotter_field
            setup_spotter_field(self, '---------')


@admin.register(DiveTrip)
class DiveTripAdmin(admin.ModelAdmin):
    form = DiveTripAdminForm
    list_display = ['code','title','kind','year','month','country','region','site','summary_trip','spotter','species_count','local_video_folder']
    list_filter = ['kind','year','country','region','site',('summary_trip', admin.EmptyFieldListFilter)]
    search_fields = ['code','title','region_name','reserve','site__name']
    readonly_fields = ['source_metadata', 'summed_up_trips']
    autocomplete_fields = ['articles']

    @admin.display(description='המסעות שהמסע הזה מסכם')
    def summed_up_trips(self, obj):
        trips = list(obj.sub_trips.order_by('year', 'month', 'start_day', 'title')) if obj and obj.pk else []
        if not trips:
            return '—'
        return mark_safe('<br>'.join(format_html('<a href="{}">{}</a>', reverse('admin:observations_divetrip_change', args=[t.pk]),
                                                 f'{t.title} [{t.code}]') for t in trips))

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        # a trip joined a summary trip that is being planned: its own planning discussion opens (planned_trips.py)
        if obj.summary_trip_id:
            from .planned_trips import sync_sub_plannings
            sync_sub_plannings(obj.summary_trip)

    # Narrows the "region" options to the selected country and the "site" options to the
    # selected region, fetched from views.divetrip_locations. See divetrip_admin.js. (A trip's
    # sea is its region's sea -- there is no sea field on the trip.) summary_trip_picker.js filters the summary trip
    # list by country, region and year.
    class Media:
        js = ['observations/js/divetrip_admin.js', 'observations/js/summary_trip_picker.js']


class ArticleBlockFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        kept = [f for f in self.forms if f.cleaned_data and not f.cleaned_data.get('DELETE')]
        article = self.instance
        if not kept and not (article.pdf_he or article.pdf_en) and not ((article.citation or '').strip() or article.link):
            raise forms.ValidationError('למאמר צריך תוכן: קטעים שנכתבים כאן, קובץ PDF בעברית או באנגלית, '
                                        'או — לרשומה ביבליוגרפית בלבד (ספר, מאמר שאינו באתר) — ביבליוגרפיה או קישור.')
        for f in kept:
            if f.cleaned_data.get('kind') == ArticleBlock.Kind.FIGURE and not f.cleaned_data.get('sample'):
                raise forms.ValidationError('באיור יש לבחור תצפית שתמונתה תוצג.')


class ArticleBlockInline(admin.StackedInline):
    """The sections of an article written on the site, each in Hebrew and English side by side."""
    model = ArticleBlock
    formset = ArticleBlockFormSet
    extra = 0
    fields = [('position', 'kind', 'sample', 'side_by_side'), ('title_he', 'title_en'), ('text_he', 'text_en')]
    autocomplete_fields = ['sample']
    formfield_overrides = {models.TextField: {'widget': forms.Textarea(attrs={'rows': 5, 'cols': 60})}}
    def get_formset(self, request, obj=None, **kwargs):
        formset = super().get_formset(request, obj, **kwargs)
        widgets = formset.form.base_fields
        if 'text_en' in widgets: widgets['text_en'].widget.attrs['dir'] = 'ltr'
        if 'title_en' in widgets: widgets['title_en'].widget.attrs['dir'] = 'ltr'
        return formset


class ArticleReferenceInline(admin.TabularInline):
    model = ArticleReference
    extra = 0
    fields = ['position', 'text', 'url']
    formfield_overrides = {models.TextField: {'widget': forms.Textarea(attrs={'rows': 2, 'cols': 80, 'dir': 'ltr'})}}


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    """The article library: each article is uploaded here once and then picked from the "מאמרים" field of
    the species, orders, families, genera and dive trips it concerns (shown on all their pages)."""
    list_display = ['__str__', 'kind', 'short_ref', 'source', 'published_on', 'show_on_home', 'used_on']
    list_filter = ['kind', 'show_on_home']
    search_fields = ['title_he', 'title_en', 'source', 'slug', 'citation', 'short_ref']
    prepopulated_fields = {'slug': ['title_en']}
    fieldsets = [
        (None, {'fields': ['title_he', 'title_en', 'slug', 'source', 'link']}),
        ('ביבליוגרפיה', {'fields': ['kind', 'citation', 'short_ref'],
                         'description': 'רשומה ביבליוגרפית בלבד (ספר, או מאמר שאינו שמור באתר) אפשרית בלי PDF ובלי קטעים: '
                                        'מספיקים ביבליוגרפיה או קישור.'}),
        ('מאמר שנכתב באתר', {'fields': [('subtitle_he', 'subtitle_en'), ('byline_he', 'byline_en'), ('editorial_he', 'editorial_en')],
                             'description': 'למאמר שנכתב כאן: הקטעים והמקורות בתחתית הדף. העמוד /articles/&lt;כתובת&gt;/ מציג אותו בשפת האתר, '
                                            'עם כפתור הדפסה / שמירה כ־PDF.'}),
        ('קבצים', {'fields': ['pdf_he', 'pdf_en'], 'description': 'למאמר PDF: קובץ אחד לפחות. בעמוד בשפה שאין לה PDF מוצג ה־PDF בשפה השנייה, עם ציון השפה. '
                                                        'למאמר שנכתב באתר ה־PDF אינו חובה.'}),
        ('פרסום', {'fields': ['published_on', 'show_on_home']}),
    ]
    inlines = [ArticleBlockInline, ArticleReferenceInline]
    formfield_overrides = {models.TextField: {'widget': forms.Textarea(attrs={'rows': 2, 'cols': 50})}}
    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('species', 'orders', 'families', 'genera', 'trips')
    @admin.display(description='מוצג אצל')
    def used_on(self, obj):
        names = [s.scientific_name for s in obj.species.all()] + [str(x) for x in obj.genera.all()] \
            + [str(x) for x in obj.families.all()] + [str(x) for x in obj.orders.all()] + [str(x) for x in obj.trips.all()]
        return ', '.join(names) or '—'
    def view_on_site(self, obj):
        return reverse('article-page', args=[obj.slug]) if obj.is_written else reverse('article-list') + '#' + obj.slug
    def delete_view(self, request, object_id, extra_context=None):
        extra_context = {**(extra_context or {}), 'title': 'מחיקת מאמר: המאמר, קובצי ה־PDF והתצוגה המקדימה שלו יימחקו, והוא יוסר מכל העמודים שבחרו בו'}
        return super().delete_view(request, object_id, extra_context)


@admin.register(SpeciesArea)
class SpeciesAreaAdmin(admin.ModelAdmin):
    class Media:
        js = ['observations/js/select_search.js']
    list_display = ['species','undetermined_variant','country','sea','defining_sample','slug']
    list_filter = ['country','sea']
    search_fields = ['species__scientific_name','undetermined_variant','slug']
    autocomplete_fields = []
    actions = ['rebuild_all']
    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name in ('defining_sample', 'chosen_sample') and getattr(self, '_obj', None):
            # Only samples that would actually qualify to show the species in the gallery --
            # published, not deleted, matching this row's species+country+sea+variant.
            kwargs['queryset'] = Sample.objects.filter(kind='species', species_id=self._obj.species_id, status='published',
                trip__country_id=self._obj.country_id, trip__region__sea_id=self._obj.sea_id, deleted_at__isnull=True,
                undetermined_variant=self._obj.undetermined_variant).select_related('species','trip').order_by('species__scientific_name', '-created_at', '-pk')
        return super().formfield_for_foreignkey(db_field, request, **kwargs)
    def get_form(self, request, obj=None, **kwargs):
        self._obj = obj
        return super().get_form(request, obj, **kwargs)
    @admin.action(description='בנייה מחדש של כל הטבלה מהדגימות המפורסמות הקיימות (שומר את התצפית הראשית שנבחרה; מוחק ובונה מחדש את כל הרשומות)')
    def rebuild_all(self, request, queryset):
        from .table_transfer import create_backup
        backup = create_backup()
        count = SpeciesArea.rebuild()
        messages.success(request, f'הטבלה נבנתה מחדש: {count} רשומות. נוצר גיבוי: {backup.name}')


def reason_number_map():
    mapping = cache.get('sample_reason_number_map')
    if mapping is None:
        reasons = set()
        for obj in Sample.objects.all(): reasons.update(obj.publication_reasons())
        mapping = {text: i+1 for i, text in enumerate(sorted(reasons))}
        cache.set('sample_reason_number_map', mapping, 30)
    return mapping

class DropdownAllValuesFilter(admin.AllValuesFieldListFilter):
    """Filter by a text column's existing values as a compact <select> (instead of one link
    per value -- a column like genus has hundreds of them)."""
    template = 'admin/dropdown_filter.html'


# The Samples list finds a dive trip by who, where and when: photographer, country, place and year lists above the trip
# list. {address parameter: lookup from DiveTrip}. No parameter may start with "trip": Django drops a parameter from a
# link by its beginning, so letting go of the trip would let go of it too.
TRIP_FACETS = {'photographer': 'samples__owner', 'country': 'country', 'region': 'region', 'year': 'year'}


def facet_trips(request, exclude=''):
    """The trips matching the chosen facets, all but `exclude`; a value that is not a number is ignored."""
    chosen = {lookup: request.GET[name] for name, lookup in TRIP_FACETS.items()
              if name != exclude and str(request.GET.get(name, '')).isdecimal()}
    trips = DiveTrip.objects.all()
    for lookup, value in chosen.items():
        trips = trips.filter(**{lookup: value})
    return trips


class TripFacetFilter(admin.SimpleListFilter):
    """One of the lists above. Each offers only the values among the trips that match the other ones, so no choice
    leads to an empty list; choosing in it lets go of the trip chosen before."""
    template = 'admin/dropdown_filter.html'
    sample_lookup = ''
    def values(self, request):
        return set(facet_trips(request, exclude=self.parameter_name).order_by()
                   .values_list(TRIP_FACETS[self.parameter_name], flat=True)) - {None}
    def lookups(self, request, model_admin):
        return sorted(((o.pk, str(o)) for o in self.model.objects.filter(pk__in=self.values(request))), key=lambda x: x[1])
    def queryset(self, request, queryset):
        value = str(self.value() or '')
        return queryset.filter(**{self.sample_lookup: value}) if value.isdecimal() else queryset
    def choices(self, changelist):
        for choice, value in zip(super().choices(changelist), [None] + [v for v, _ in self.lookup_choices]):
            new = {self.parameter_name: value} if value is not None else {}
            choice['query_string'] = changelist.get_query_string(new, [self.parameter_name, 'trip'] if value is None else ['trip'])
            yield choice


class TripPhotographerFilter(TripFacetFilter):
    title = 'צלם'
    parameter_name = 'photographer'
    sample_lookup = 'owner_id'
    def lookups(self, request, model_admin):
        from .models import full_name_for
        users = User.objects.select_related('profile').filter(pk__in=self.values(request))
        return sorted(((u.pk, full_name_for(u, 'he') or u.username) for u in users), key=lambda x: x[1])


class TripCountryFilter(TripFacetFilter):
    title = 'מדינה'
    parameter_name = 'country'
    sample_lookup = 'trip__country_id'
    model = Country


class TripRegionFilter(TripFacetFilter):
    title = 'מקום'
    parameter_name = 'region'
    sample_lookup = 'trip__region_id'
    model = Region


class TripYearFilter(TripFacetFilter):
    title = 'שנה'
    parameter_name = 'year'
    sample_lookup = 'trip__year'
    def lookups(self, request, model_admin):
        return [(y, str(y)) for y in sorted(self.values(request), reverse=True)]


class TripCodeListFilter(admin.SimpleListFilter):
    """The trips matching the photographer / country / place / year lists, newest first. The list cuts a long name, so
    each starts with what tells it apart: code, date and place (the full text is its tooltip)."""
    title = 'מסע צלילה'
    parameter_name = 'trip'
    template = 'admin/dropdown_filter.html'
    def lookups(self, request, model_admin):
        trips = facet_trips(request)
        current = str(request.GET.get('trip', ''))
        if current.isdecimal(): trips = trips | DiveTrip.objects.filter(pk=current)
        pks = set(trips.order_by().values_list('pk', flat=True))
        rows = DiveTrip.objects.filter(pk__in=pks).select_related('region').order_by(
            models.F('year').desc(nulls_last=True), models.F('month').desc(nulls_last=True), 'title')
        def label(t):
            when = f'{t.month}/{t.year}' if t.month and t.year else str(t.year or '')
            return ' · '.join(x for x in (t.code, when, str(t.region) if t.region_id else t.region_name, t.title) if x)
        return [(t.pk, label(t)) for t in rows]
    def queryset(self, request, queryset):
        return queryset.filter(trip_id=self.value()) if str(self.value() or '').isdecimal() else queryset

class PublicationReasonListFilter(admin.SimpleListFilter):
    title = 'סיבת אי־פרסום'
    parameter_name = 'reason'
    template = 'admin/dropdown_filter.html'
    def lookups(self, request, model_admin):
        mapping = reason_number_map()
        return [(str(num), f'{num} — {text}') for text, num in sorted(mapping.items(), key=lambda kv: kv[1])]
    def queryset(self, request, queryset):
        value = self.value()
        if not value: return queryset
        by_number = {num: text for text, num in reason_number_map().items()}
        text = by_number.get(int(value))
        if not text: return queryset.none()
        return queryset.filter(pk__in=[obj.pk for obj in queryset if text in obj.publication_reasons()])

class SampleStatusFilter(admin.ChoicesFieldListFilter):
    """The status filter of the Samples list. A deleted observation is not waiting for anyone's approval,
    so "pending" lists only the live ones (the deleted are still found under "all" and the deleted-at filter)."""
    def queryset(self, request, queryset):
        queryset = super().queryset(request, queryset)
        if self.lookup_val in (Sample.Status.PENDING, [Sample.Status.PENDING]):
            queryset = queryset.filter(deleted_at__isnull=True)
        return queryset


class AdminSampleBaseForm(SampleForm):
    """The observation form plus the admin-only Mac video file name (local_videos.py) -- not on the members' form."""
    class Meta(SampleForm.Meta):
        fields = SampleForm.Meta.fields + ['local_video_file', 'drive_video_id']


@admin.register(Sample)
class SampleAdmin(admin.ModelAdmin):
    form = AdminSampleBaseForm
    list_display=['id','title','kind','order','family','genus','species','identification_qualifier','life_stage','trip_code','owner','spotter','status','publication_warning','deleted_at']
    # Like the Species list, the identification columns are editable straight from the list.
    list_editable=['order','family','genus','species','identification_qualifier','life_stage']
    # Long lists of values (genera, publication reasons...) are compact dropdowns, not one link
    # per value, so the filter panel stays narrow (see templates/admin/observations/sample/change_list.html).
    list_filter=[TripPhotographerFilter,TripCountryFilter,TripRegionFilter,TripYearFilter,TripCodeListFilter,('status',SampleStatusFilter),'kind',('order',DropdownAllValuesFilter),('family',DropdownAllValuesFilter),('genus',DropdownAllValuesFilter),PublicationReasonListFilter,'deleted_at']
    list_per_page=100
    def get_changelist_form(self,request,**kwargs):
        # order/family/genus/species are plain inputs bound to ONE shared <datalist> each (rendered
        # once by the list template) rather than a datalist per row -- 100 rows x hundreds of
        # genera would make the page heavy.
        class Form(SampleChangelistForm):
            class Meta(SampleChangelistForm.Meta):
                widgets={'order':forms.TextInput(attrs={'list':'sample-order-options','size':14,'autocomplete':'off'}),
                         'family':forms.TextInput(attrs={'list':'sample-family-options','size':16,'autocomplete':'off'}),
                         'genus':forms.TextInput(attrs={'list':'sample-genus-options','size':14,'autocomplete':'off'})}
        return Form
    def changelist_view(self,request,extra_context=None):
        extra_context=dict(extra_context or {})
        extra_context['sample_datalists']={
            'order':sorted(set(TaxonOrder.objects.exclude(name='').values_list('name',flat=True))|set(Sample.objects.exclude(order='').values_list('order',flat=True))),
            'family':sorted(set(TaxonFamily.objects.exclude(name='').values_list('name',flat=True))|set(Sample.objects.exclude(family='').values_list('family',flat=True))),
            'genus':sorted(set(TaxonGenus.objects.exclude(name='').values_list('name',flat=True))),
            'species':sorted(set(Species.objects.exclude(species='').values_list('species',flat=True))),
        }
        return super().changelist_view(request,extra_context)
    def get_form(self,request,obj=None,change=False,**kwargs):
        form=super().get_form(request,obj,change=change,**kwargs)
        class AdminSampleForm(form):
            def __init__(self,*args,**kw):
                super().__init__(*args,**kw)
                self.enable_add_links()
        return AdminSampleForm
    def render_change_form(self,request,context,*args,**kwargs):
        # The same cascading order -> family -> genus -> species fields as the observation form
        # (templates/observations/_taxonomy_cascade.html, included by this model's change_form).
        context['taxonomy']=taxonomy_for_form()
        context['species_options']=species_name_options()
        return super().render_change_form(request,context,*args,**kwargs)
    search_fields=['title','species__scientific_name','species_other','order','family','genus','owner__username','source_id','trip__title']
    readonly_fields=['publication_warning','source_metadata','source_id','status','created_at','updated_at','deleted_at','deleted_by','approved_at','approved_by',
                     # ratings and views (ratings.py): shown, never edited by hand
                     'photographer_image_rating','photographer_video_rating','audience_image_rating','audience_video_rating','image_views','video_views']
    actions=['approve','found_by_photographer','spotter_of_trip','soft_remove','restore']
    def has_delete_permission(self,request,obj=None): return False
    @admin.display(description='מסע צלילה',ordering='trip__code')
    def trip_code(self,obj): return obj.trip.code if obj.trip_id else '—'
    @admin.display(description='סיבת אי־פרסום')
    def publication_warning(self,obj):
        if not obj or not obj.pk: return '—'
        reasons = obj.publication_reasons()
        if not reasons: return '—'
        mapping = reason_number_map()
        numbers = ', '.join(str(mapping.get(r, '?')) for r in reasons)
        tooltip = ' | '.join(reasons)
        return format_html('<span style="color:#ba2121;font-weight:600" title="{}">{}</span>', tooltip, numbers)
    def save_model(self,request,obj,form,change):
        # A freshly uploaded image here is still an uncommitted in-memory file (clean_image's
        # own throwaway UUID name) -- write it under the canonical name (see
        # Sample.canonical_image_name) explicitly, exactly like every other way of attaching
        # an image already does (the public form, the bulk folder importer, the image
        # manager's transfer upload; admin was the one path that didn't). This can't be done
        # by just renaming obj.image.name and letting save() below write it normally: Django's
        # own upload_to machinery re-joins that prefix onto whatever name an uncommitted file
        # has at save time, which would double it, since canonical_image_name() already
        # returns a path that includes the observations/ prefix.
        if 'image' in form.changed_data and obj.image:
            from .media_transfer import save_images
            raw=obj.image.read();name=obj.canonical_image_name()
            save_images({name:raw});obj.image=name
        if obj.kind in (Sample.Kind.ORDER, Sample.Kind.FAMILY, Sample.Kind.GENUS):
            # An order / family / genus observation saved by a manager is the manager's own curated media
            # for that taxon page, so the save itself approves it (as on the public edit page) instead of
            # putting it back to "pending", which the taxon page, the gallery and the transfer all treat as unpublished.
            try:
                obj.save_reviewed(actor=getattr(request,'user',None),approve=True)
                return
            except ValidationError: pass        # incomplete data (an "other" value): saved as pending below
        obj.save_reviewed()
    @admin.action(description='אישור פרסום לאחר השלמת הנתונים',permissions=['change'])
    def approve(self,request,queryset):
        # A soft-deleted sample keeps whatever status it had when it was deleted (deletion
        # never touches that field), so it can still show "מפורסמת" here even though it's
        # excluded from the site -- easy to mistake for "already fine". Approving it is a
        # no-op on purpose (it should come back through "שחזור לבדיקה מחדש" first, which
        # re-validates it), but doing that silently just looks like the button didn't work.
        skipped = queryset.filter(deleted_at__isnull=False).count()
        for item in queryset.filter(deleted_at__isnull=True):
            try: item.save_reviewed(actor=request.user,approve=True)
            except ValidationError as exc: self.message_user(request,f'{item}: {exc}',messages.ERROR)
        if skipped:
            self.message_user(request,f'{skipped} תצפיות מחוקות דולגו ונשארו מחוקות — יש לשחזר אותן קודם ("שחזור לבדיקה מחדש").',messages.WARNING)
    # The spotter of many observations at once (spotters.py): on a trip with a spotter, those the photographer found on
    # his own name the photographer himself, and then no spotter is credited.
    def _set_spotter(self,request,queryset,pick):
        changed=0
        for item in queryset.filter(deleted_at__isnull=True):
            spotter_id=pick(item)
            if item.spotter_id==spotter_id: continue
            item.spotter_id=spotter_id;item.save(update_fields=['spotter','updated_at']);changed+=1
        self.message_user(request,f'עודכנו {changed} תצפיות.')
    @admin.action(description='נמצא על ידי הצלם עצמו (בלי ספוטר)',permissions=['change'])
    def found_by_photographer(self,request,queryset): self._set_spotter(request,queryset,lambda item:item.owner_id)
    @admin.action(description='ספוטר לפי מסע הצלילה (ביטול ספוטר שצוין בתצפית)',permissions=['change'])
    def spotter_of_trip(self,request,queryset): self._set_spotter(request,queryset,lambda item:None)
    @admin.action(description='סימון כמחוקה',permissions=['change'])
    def soft_remove(self,request,queryset):
        for item in queryset: item.soft_delete(request.user)
    @admin.action(description='שחזור לבדיקה מחדש',permissions=['change'])
    def restore(self,request,queryset):
        for item in queryset:
            deleted_at,deleted_by=item.deleted_at,item.deleted_by
            item.deleted_at=None;item.deleted_by=None
            try: item.save_reviewed()
            except ValidationError as exc:
                # Nothing was saved: it stays deleted. Typically its media was removed with it (a deleted observation
                # loses its photo / video), so it is restored from its edit page, where a photo or link is added.
                item.deleted_at,item.deleted_by=deleted_at,deleted_by
                self.message_user(request,format_html('{} לא שוחזרה: {} לשחזור יש להוסיף מדיה ב<a href="{}">עריכת התצפית</a> ולסמן שם "שחזור".',
                    item,' '.join(exc.messages),reverse('observation-edit',args=[item.pk])),messages.ERROR)


# --- the /news/ page: manager-written posts and the activity log (see activity.py) ---------------------------------
from .models import ActivityEvent, NewsPost  # noqa: E402


@admin.register(NewsPost)
class NewsPostAdmin(admin.ModelAdmin):
    list_display = ('title_he', 'kind', 'published_on', 'trip_start', 'pinned', 'is_published')
    list_filter = ('kind', 'is_published', 'pinned')
    list_editable = ('pinned', 'is_published')
    search_fields = ('title_he', 'title_en', 'body_he', 'body_en')
    fieldsets = ((None, {'fields': ('kind', 'published_on', 'pinned', 'is_published')}),
                 ('עברית', {'fields': ('title_he', 'body_he')}),
                 ('English', {'fields': ('title_en', 'body_en')}),
                 ('מסע צלילה מתוכנן', {'fields': ('trip_start', 'trip_end')}))
    def view_on_site(self, obj): return reverse('news')


@admin.register(ActivityEvent)
class ActivityEventAdmin(admin.ModelAdmin):
    """Read-only view of the log; a line can be deleted (e.g. a mistaken entry) to hide it from the news page."""
    list_display = ('created_at', 'kind', 'name', 'old_name', 'user', 'country', 'sea', 'public', 'count')
    list_filter = ('kind', 'public', 'sea')
    search_fields = ('name', 'old_name', 'user__username')
    date_hierarchy = 'created_at'
    list_select_related = ('user', 'country', 'sea')
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False


# --- the observations forum (/forum/, forum.py) ----------------------------------------------------------------------
from .models import ForumMessage  # noqa: E402


@admin.register(ForumMessage)
class ForumMessageAdmin(admin.ModelAdmin):
    """The forum's messages. Messages are written in the forum and their text is never edited (the table transfer relies
    on that). A manager may change only the writer (e.g. a message posted on someone's behalf) and the deletion mark:
    setting deleted_at hides a message, as the forum's own delete button does. Both are changed on each site separately
    -- the transfer does not rewrite an existing message. The admin's delete removes the row for good (here only)."""
    list_display = ('created_at', 'user', 'observation', 'subject', 'manager_only', 'deleted_at')
    list_filter = ('manager_only', ('deleted_at', admin.EmptyFieldListFilter))
    search_fields = ('subject', 'text', 'user__username', 'user__first_name', 'user__last_name')
    date_hierarchy = 'created_at'
    list_select_related = ('user', 'observation', 'observation__species')
    raw_id_fields = ('deleted_by',)
    readonly_fields = ('transfer_id', 'observation', 'created_at', 'manager_only', 'subject', 'text')
    def has_add_permission(self, request): return False
    def view_on_site(self, obj):
        return reverse('forum') + f'?obs={obj.observation_id}#m-{obj.pk}'
