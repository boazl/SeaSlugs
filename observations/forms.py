import re
from io import BytesIO
from uuid import uuid4
from PIL import Image, ImageOps, UnidentifiedImageError
from django import forms
from django.db.models import Q
from django.urls import reverse
from django.utils.html import format_html
from django.core.files.base import ContentFile
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.core.validators import FileExtensionValidator
from .models import IDENTIFICATION_FILE_EXTENSIONS, Sample, Profile, Species, Country, Region, Site, DiveTrip, TaxonOrder, TaxonFamily, TaxonGenus, IdentificationQualifier, LifeStage, split_undetermined_variant, LIBRARY_TRIP_CODES, PHONE_VALIDATOR


# "I am a photographer": the checkbox on the sign-up and profile forms that puts the user in the photographer group
# (observations/photographers.py) -- photographers are the ones observations are credited to.
PHOTOGRAPHER_LABEL = 'אני צלם/ת'
PHOTOGRAPHER_HELP = 'צלמים מופיעים ברשימת הצלמים של האתר, ותצפיות נרשמות על שמם.'
NAME_HELP = 'השם מופיע כקרדיט לצלם: בעברית בעמודים בעברית ובאנגלית בעמודים באנגלית.'


def set_photographer(user, on):
    """Puts the user in the photographer group or takes him out of it (the "I am a photographer" box)."""
    from django.contrib.auth.models import Group
    from .photographers import PHOTOGRAPHER_GROUP
    group = Group.objects.get_or_create(name=PHOTOGRAPHER_GROUP)[0]
    if on: user.groups.add(group)
    else: user.groups.remove(group)


class SignupForm(UserCreationForm):
    # The name in both languages from the start: the Hebrew one is the user's own first/last name, the English one
    # goes to the profile (first_name_en/last_name_en) -- each language's pages credit the photographer by its own.
    first_name = forms.CharField(label='שם פרטי בעברית', max_length=150, required=False)
    last_name = forms.CharField(label='שם משפחה בעברית', max_length=150, required=False)
    first_name_en = forms.CharField(label='שם פרטי באנגלית', max_length=150, required=False)
    last_name_en = forms.CharField(label='שם משפחה באנגלית', max_length=150, required=False, help_text=NAME_HELP)
    email = forms.EmailField(label='דואר אלקטרוני', required=True)
    is_photographer = forms.BooleanField(label=PHOTOGRAPHER_LABEL, required=False, help_text=PHOTOGRAPHER_HELP)
    field_order = ['username', 'first_name', 'last_name', 'first_name_en', 'last_name_en', 'email',
                   'password1', 'password2', 'is_photographer']
    class Meta:
        model = User
        fields = ('username','first_name','last_name','email','password1','password2')


class ProfileForm(forms.ModelForm):
    # The Hebrew name lives on the linked User model itself (first_name/last_name),
    # not on Profile -- these two fields piggyback on this form so it's edited in one
    # place, and are synced onto the user in save() below rather than being real
    # Profile model fields. first_name_en/last_name_en (in Meta.fields) are the only
    # names that actually live on Profile.
    first_name = forms.CharField(label='שם פרטי', max_length=150, required=False)
    last_name = forms.CharField(label='שם משפחה', max_length=150, required=False)
    # Keep the Hebrew name fields next to their English counterparts rather than at
    # the end of the form -- Django would otherwise place explicitly declared fields
    # (first_name/last_name) after every Meta.fields model field.
    is_photographer = forms.BooleanField(label=PHOTOGRAPHER_LABEL, required=False, help_text=PHOTOGRAPHER_HELP)
    field_order = ['first_name','last_name','first_name_en','last_name_en','phone','is_photographer','forum_email','macro_diver','visible_to_members','countries','regions','bio','bio_en']
    def __init__(self, *args, lang='he', **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['first_name'].initial = self.instance.user.first_name
        self.fields['last_name'].initial = self.instance.user.last_name
        from .photographers import PHOTOGRAPHER_GROUP
        user = self.instance.user
        self.fields['is_photographer'].initial = user.groups.filter(name=PHOTOGRAPHER_GROUP).exists()
        if Sample.objects.filter(owner=user, deleted_at__isnull=True).exists():
            # someone with observations on the site is a photographer: the box stays ticked
            self.fields['is_photographer'].initial = True
            self.fields['is_photographer'].disabled = True
            self.fields['is_photographer'].help_text = 'יש לך תצפיות באתר, ולכן את/ה רשום/ה כצלם/ת.'
        if lang == 'en':
            # Field labels/help_text are translated in the template (form.html runs
            # them through the `t` filter); the countries/regions checkboxes are the
            # one part of this form whose individual choice text (Country/Region
            # names) is baked in Python instead, so it needs its own override here.
            self.fields['countries'].label_from_instance = lambda obj: obj.name_en or obj.name
            self.fields['regions'].label_from_instance = lambda obj: obj.name_en or obj.name
    def save(self, commit=True):
        profile = super().save(commit=commit)
        if commit:
            profile.user.first_name = self.cleaned_data['first_name']
            profile.user.last_name = self.cleaned_data['last_name']
            profile.user.save(update_fields=['first_name', 'last_name'])
            set_photographer(profile.user, self.cleaned_data.get('is_photographer'))
        return profile

    class Meta:
        model = Profile
        fields = ['first_name_en','last_name_en','phone','forum_email','macro_diver','visible_to_members','countries','regions','bio','bio_en']
        widgets = {'countries':forms.CheckboxSelectMultiple, 'regions':forms.CheckboxSelectMultiple, 'bio_en':forms.Textarea(attrs={'dir':'ltr'})}


class TripChoiceField(forms.ModelChoiceField):
    lang = 'he'
    def label_from_instance(self, obj):
        if self.lang == 'en':
            # a trip's title is Hebrew only: in English its place and date (trip_page.trip_title), with English names
            from .trip_page import trip_title
            where = ' · '.join(x for x in [english_name(obj.region) if obj.region_id else obj.region_name,
                                           english_name(obj.country) if obj.country_id else obj.country_name] if x)
            title = trip_title(obj, 'en')
            return f'{title} ({where})' if where else title
        where = ' · '.join(x for x in [str(obj.region) if obj.region_id else obj.region_name, str(obj.country) if obj.country_id else obj.country_name] if x)
        when = f'{obj.month}/{obj.year}' if obj.month and obj.year else (str(obj.year) if obj.year else '')
        bits = ' · '.join(x for x in [where, when] if x)
        return f'{obj.title} ({bits})' if bits else obj.title


class SampleImageInput(forms.ClearableFileInput):
    """Adds a visual thumbnail next to the already-uploaded image on the observation form --
    Django's default widget only shows a text link to the file, no picture. The link and
    the thumbnail both go through the observation-photo view rather than the raw storage
    URL (widget.value.url), since production never serves MEDIA_ROOT directly and only that
    access-controlled view is guaranteed to actually show the image."""
    template_name = 'observations/widgets/sample_image_input.html'



class TaxonFileInput(forms.ClearableFileInput):
    """File input for a genus/family/order file (article PDF, identification file) edited from
    the observation form: shows the current file as a link to its public streaming view
    (production never serves MEDIA_ROOT directly), with a thumbnail for an image, plus the
    usual "clear" checkbox."""
    template_name = 'observations/widgets/taxon_file_input.html'
    link_url = ''
    preview_url = ''      # a preview picture of the current file (an image itself, or one page of a PDF)
    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context['widget']['link_url'] = self.link_url
        context['widget']['preview_url'] = self.preview_url
        return context


class PreviewPageField(forms.IntegerField):
    """The PDF page shown as an identification file's preview. Left empty it is not a change: the field
    stays on the page (hidden) for every kind of sample, and an empty box must not count as an edit."""
    def has_changed(self, initial, data):
        return data not in (None, '') and super().has_changed(initial, data)


TAXON_FILE_MAX_BYTES = 20 * 1024 * 1024      # identification diagram / key (PDF or image)


def _size_validator(limit):
    def validate(value):
        if getattr(value, 'size', 0) > limit:
            raise forms.ValidationError(f'הקובץ גדול מדי (עד {limit // (1024 * 1024)}MB).')
    return validate


validate_taxon_file_size = _size_validator(TAXON_FILE_MAX_BYTES)


def english_name(obj):
    """A Country / Region / Site / reference row's English name, or its Hebrew one when it has none."""
    return (getattr(obj, 'name_en', '') or '').strip() or obj.name


def localize_fields(form, lang):
    """A form in the page's language. In English: every label, help text, placeholder and choice through the site's
    translation table (form_translations.py), and the chosen values by their English names where they have one
    (otherwise the Hebrew name stays): regions, dive sites, countries, photographers (the profile's English name).
    The observation form and the add pages it links to (trip, dive site, species, guest photographer) use it."""
    form.lang = lang
    if lang != 'en':
        return
    from .templatetags.seaslugs_i18n import t
    from .models import full_name_for
    for name, field in form.fields.items():
        if field.label: field.label = t(field.label, lang)
        if field.help_text: field.help_text = t(str(field.help_text), lang)
        placeholder = field.widget.attrs.get('placeholder')
        if placeholder: field.widget.attrs['placeholder'] = t(placeholder, lang)
        if isinstance(field, forms.ModelChoiceField):
            if field.empty_label: field.empty_label = t(field.empty_label, lang)
            model = field.queryset.model
            if hasattr(field, 'lang'):
                field.lang = lang                      # TripChoiceField / RegionChoiceField name their rows themselves
            elif name == 'spotter':
                from .spotters import spotter_label
                field.label_from_instance = lambda user: spotter_label(user, 'en')
            elif model is User:
                field.label_from_instance = lambda user: full_name_for(user, 'en') + ('' if user.is_active else ' (guest photographer)')
            elif model in (Region, Site, Country):
                field.label_from_instance = english_name
        elif isinstance(field, forms.ChoiceField):
            field.choices = [(value, t(label, lang)) for value, label in field.choices]


def localize_errors(form):
    """The form's own error messages in the page's language (Django's built-in ones already are when the view
    validates with the page's language active -- translation.override)."""
    if getattr(form, 'lang', 'he') != 'en' or not form._errors:
        return
    from .templatetags.seaslugs_i18n import t
    for errors in form._errors.values():
        errors.data[:] = [str(t(message, 'en')) for message in errors]


class ReferenceSelect(forms.Select):
    """A <select> whose values come from an admin-editable reference table, with an "add a value"
    link to that table's admin page when `add_url` is set (managers only)."""
    add_url = None
    lang = 'he'
    def render(self, name, value, attrs=None, renderer=None):
        from .templatetags.seaslugs_i18n import t
        html = super().render(name, value, attrs, renderer)
        if self.add_url:
            html += format_html(' <a href="{}" target="_blank" rel="noopener">{}</a>', self.add_url, t('+ הוספת ערך חדש לרשימה', self.lang))
        return html


def reference_choices(model, lang='he'):
    if lang == 'en':
        return [('', 'None')] + [(row.code, f'{row.code} — {english_name(row)}' if row.name else row.code) for row in model.objects.all()]
    return [('', 'ללא')] + [(row.code, str(row)) for row in model.objects.all()]


def reference_field(model, label, help_text=''):
    """Choice field over a CodedReference table; the model's `code` is what the sample stores."""
    return forms.ChoiceField(label=label, required=False, widget=ReferenceSelect, help_text=help_text,
                             choices=lambda: reference_choices(model))


def taxonomy_for_form():
    """The order -> family -> genus chain (from the taxonomy tables) and each catalogued
    species' author, for the cascading taxonomy fields (observation form and Samples admin,
    see observations/_taxonomy_cascade.html). Species themselves are listed separately (see
    species_name_options); a species' genus is the first word of its name."""
    families = TaxonFamily.objects.select_related('order')
    return {
        'orders': sorted({o.name for o in TaxonOrder.objects.all()}),
        'families': sorted({(f.name, f.order.name if f.order_id else '') for f in families}),
        'genera': sorted({(g.name, g.family.name if g.family_id else '', g.family.order.name if g.family_id and g.family.order_id else '')
                          for g in TaxonGenus.objects.select_related('family__order')}),
        'authors': {s.scientific_name: s.author.strip() for s in Species.objects.exclude(author='').only('scientific_name', 'author')},
    }


def species_name_options():
    return [str(item) for item in Species.objects.order_by('scientific_name')]


def resolve_species(genus, text):
    """Find the catalogued species for the genus + species (epithet) fields.

    `text` is the epithet only ("strigata", "cf. strigata", "sp. 7", "sp. A" -- a trailing
    letter after "sp." is the photographer's own undetermined-variant marker, split off here);
    a full "Genus epithet" name typed (or posted by older clients) in it is accepted too.
    Returns (species_or_None, variant)."""
    genus, text = (genus or '').strip(), (text or '').strip()
    if not text: return None, ''
    candidates = [f'{genus} {text}', text] if genus else [text]
    for candidate in candidates:
        base, variant = split_undetermined_variant(candidate)
        match = Species.find_by_name(base)
        if match: return match, variant
    return None, ''


def species_epithet_with_variant(sample):
    """What the species field shows when editing: the epithet only (the genus has its own
    field), plus the photographer's undetermined-variant letter if the sample has one."""
    return f'{sample.species.species} {sample.undetermined_variant}'.strip() if sample.species_id else ''


class TaxonTextField(forms.CharField):
    """A taxon's page text edited in a textarea. Browsers submit line breaks as CRLF, so a text
    stored with LF would look changed on every save: compare, and store, with LF."""
    def to_python(self, value):
        return super().to_python(value).replace('\r\n', '\n')


# The trip field's help on the observation form: a missing trip is added on the trips page, or made from this observation
# itself (the "create_trip" box -- a one-dive trip, SampleForm.create_quick_trip).
TRIP_HELP = ('אם המסע לא מופיע ניתן להוסיף מסע באזור המסעות ולחזור על התהליך, או להשתמש בנתונים מתצפית זאת ליצירת מסע '
             'של צלילה אחת (ואפשר גם להוסיף לו תצפיות). סמנו את התיבה שלמטה ליצירה אוטומטית של מסע מתצפית זו.')
# The dive site list's "other" choice, first in the list: the new site's Hebrew and English names open under it and the
# save adds the site to the region's sites (SampleForm.create_new_site).
SITE_OTHER_LABEL = 'אחר...'


class RegionChoiceField(forms.ModelChoiceField):
    lang = 'he'
    def label_from_instance(self, obj):
        name = english_name if self.lang == 'en' else (lambda x: x.name)
        return f'{name(obj)} · {name(obj.country)}' if obj.country_id else name(obj)


class SampleForm(forms.ModelForm):
    # A native text input backed by a <datalist> (rendered in form.html from
    # species_options) rather than a <select> -- there can be hundreds of species, and
    # this is the same open-dropdown-with-autocomplete pattern used for the genus filter
    # on the observations list page. The submitted value is the scientific name itself
    # (matched case-insensitively in clean() below), not a pk. It must match an existing
    # species exactly -- species_other (below) is the deliberate, separate escape hatch
    # for a species that isn't catalogued yet, so a typo here can't silently turn into an
    # "unidentified species" record.
    species = forms.CharField(label='מין', required=False, widget=forms.TextInput(attrs={
        'list': 'species-options', 'autocomplete': 'off', 'placeholder': 'הקלידו לחיפוש…'}),
        help_text='שם המין בלבד, בלי הסוג (הסוג בשדה שלמעלה). אפשר לכלול cf. / sp. 7 וכד׳ כפי שהם רשומים ברשימת המינים.')
    # The taxonomic cascade: order -> family -> genus -> species. Which of them is available
    # depends on the kind (form.html's script enables/disables them live, and
    # Sample.sync_taxonomy() normalises on the server). Each is a text input with a <datalist>
    # that the script narrows by the level above it.
    existing_image = forms.CharField(required=False, label='או: תמונה קיימת בגלריה', widget=forms.TextInput(attrs={'dir': 'ltr', 'placeholder': '/observations/123/photo/'}),
        help_text='במקום להעלות קובץ אפשר להציג תמונה שכבר קיימת בגלריה: הדביקו את כתובת התמונה (כפתור "העתקת כתובת התמונה"), או בחרו מהגלריה. '
                  'התצפית תצביע על אותו קובץ, בלי להעתיק אותו. רק אחד משני השדות — תמונה חלופית או תמונה קיימת בגלריה — יכול להיות מוגדר. '
                  'מחיקת הכתובת מבטלת את התמונה הקיימת בגלריה.')
    full_name = forms.CharField(label='השם המדעי המלא (כולל מחבר ותוספות)', required=False, disabled=True,
        widget=forms.TextInput(attrs={'size': 60}),
        help_text='מתעדכן אוטומטית לפי הסדרה/המשפחה/הסוג/המין שנבחרו, סימון הזהות (cf./aff.) ושלב החיים.')
    identification_qualifier = reference_field(IdentificationQualifier, 'סימון זהות לא ודאית',
        'cf. = דומה ל…, aff. = קרוב ל… — מוצג בין הסוג למין. רק בדגימה מסוג ״מין״. הערכים נשמרים בטבלת העזר.')
    life_stage = reference_field(LifeStage, 'שלב חיים', 'למשל juv. = פרט צעיר — מוצג אחרי השם. הערכים נשמרים בטבלת העזר.')
    site = forms.ChoiceField(label='אתר צלילה',required=False)
    trip = TripChoiceField(label='מסע צלילה', queryset=DiveTrip.objects.exclude(code__in=LIBRARY_TRIP_CODES), required=False, help_text=TRIP_HELP)
    class Meta:
        model = Sample
        fields = ['title','title_en','kind','order','family','genus','species','full_name','identification_qualifier','life_stage','species_other','trip','spotter','site','site_other','day','depth','video_url','video_url_en','image','note_he','note_en']
        widgets = {'note_he': forms.Textarea(attrs={'rows': 3}), 'note_en': forms.Textarea(attrs={'rows': 3, 'dir': 'ltr'})}
        widgets = {'image': SampleImageInput,
                   'order': forms.TextInput(attrs={'list': 'order-options', 'autocomplete': 'off', 'placeholder': 'הקלידו לחיפוש…'}),
                   'family': forms.TextInput(attrs={'list': 'family-options', 'autocomplete': 'off', 'placeholder': 'הקלידו לחיפוש…'}),
                   'genus': forms.TextInput(attrs={'list': 'genus-options', 'autocomplete': 'off', 'placeholder': 'הקלידו לחיפוש…'})}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['kind'].required = False
        self.initial['full_name'] = self.instance.taxon_full_name if self.instance.pk else ''
        self.fields['video_url'].help_text = 'אפשר להשאיר ריק כאשר מעלים תמונה. ניתן להוסיף סרטון בהמשך.'
        # the library trips (Genera / Families / Orders) are not offered -- a taxon observation is
        # put into its own automatically (Sample.save) -- but an observation's current one stays valid
        trips = DiveTrip.objects.exclude(code__in=LIBRARY_TRIP_CODES)
        if self.instance.pk and self.instance.trip_id:
            trips = trips | DiveTrip.objects.filter(pk=self.instance.trip_id)
        self.fields['trip'].queryset = trips
        from .spotters import setup_spotter_field
        setup_spotter_field(self, 'לפי מסע הצלילה (אם צוין בו)')
        if self.instance.pk:
            # The undetermined_variant letter (if any) lives on the Sample, not the Species
            # it points to (see Sample.undetermined_variant) -- append it back onto the
            # displayed text so re-editing shows exactly what was typed, and clean() below
            # round-trips it the same way it does on first entry.
            self.initial['species'] = species_epithet_with_variant(self.instance)
            if self.instance.gallery_source_id:
                self.initial['existing_image'] = f'/observations/{self.instance.gallery_source_id}/photo/'
            elif self.instance.image and 'existing_image' in self.fields:
                # an own alternate image is set: the gallery-image field stays inactive until it is deleted
                self.fields['existing_image'].widget.attrs['data-own-image'] = '1'
                self.fields['existing_image'].help_text += ' לתצפית יש תמונה חלופית משלה — כדי לבחור תמונה קיימת יש למחוק אותה קודם.'
        self.fields['species_other'].help_text = 'אם המין לא נמצא ברשימה שלמעלה, אפשר לפרט כאן במקום לבחור מהרשימה.'
        self.fields['site'].choices = [('', 'בחרו…'), ('other', SITE_OTHER_LABEL)] + [(str(x.pk), str(x)) for x in Site.objects.all()]
        if self.instance.pk:
            self.initial['site'] = str(self.instance.site_id or ('other' if self.instance.site_other else ''))
        # "Other...": the new site's names. Saving adds it to the dive sites of the trip's region (create_new_site).
        self.fields['site_other'].label = 'שם אתר הצלילה החדש בעברית'
        self.fields['site_other'].help_text = 'האתר יתווסף לרשימת אתרי הצלילה של האזור של המסע.'
        self.fields['site_other'].widget.attrs.update({'data-other-for': 'site', 'data-other-required': '1'})
        self.fields['site_other_en'] = forms.CharField(required=False, max_length=180, label='שם אתר הצלילה החדש באנגלית (לא חובה)',
            widget=forms.TextInput(attrs={'dir': 'ltr', 'data-other-for': 'site'}))
        # A new observation may make its own one-dive trip instead of picking one (create_quick_trip): the box and the
        # trip's region, year and month follow the trip field; the observation's site and day complete it.
        if not self.instance.pk:
            self.fields['create_trip'] = forms.BooleanField(required=False, label='יצירה אוטומטית של מסע מתצפית זו',
                help_text='בחירת המסע מהרשימה מושבתת, וייווצר מסע של צלילה אחת לפי האזור, השנה, החודש, האתר והיום של התצפית.')
            self.fields['new_trip_region'] = RegionChoiceField(Region.objects.select_related('country').order_by('name'),
                required=False, label='אזור המסע', widget=forms.Select(attrs={'data-new-trip': '1'}))
            self.fields['new_trip_year'] = forms.IntegerField(required=False, min_value=1900, max_value=2100, label='שנת הצלילה',
                widget=forms.NumberInput(attrs={'data-new-trip': '1', 'style': 'width:7em'}))
            self.fields['new_trip_month'] = forms.IntegerField(required=False, min_value=1, max_value=12, label='חודש הצלילה',
                widget=forms.NumberInput(attrs={'data-new-trip': '1', 'style': 'width:5em'}))
        self._place_after('trip', 'create_trip', 'new_trip_region', 'new_trip_year', 'new_trip_month')
        self._place_after('site_other', 'site_other_en')
        self.created_site = self.created_trip = None
        # Changing the species of an existing observation: two extra choices, shown by the form's script only when
        # the species was actually changed (and the server checks them either way, see species_change below).
        self._original_identity = None
        self.species_change = None
        if self.instance.pk and self.instance.deleted_at:
            # only a manager can open a deleted observation (views.edit)
            self.fields['restore'] = forms.BooleanField(required=False, label='שחזור התצפית (ביטול המחיקה)',
                help_text='התצפית מחוקה. סמנו כדי להחזיר אותה לאתר אחרי שהשלמתם לה מדיה (תמונה או קישור סרטון). אפשר גם לשנות את המין באותו טופס: השינוי מתבצע באותו מנגנון כמו בכל תצפית. בלי הסימון השמירה משאירה אותה מחוקה.')
        if self.instance.pk and self.instance.kind == Sample.Kind.SPECIES and self.instance.species_id:
            self._original_identity = (self.instance.species_id, self.instance.undetermined_variant)
            self.fields['keep_old_media'] = forms.BooleanField(required=False, label='להמשיך עם התמונה הקיימת (עליה עדיין כתוב השם הקודם)',
                help_text='שינוי המין מחייב תמונה מעודכנת עם שם המין החדש: העלו אותה בשדה התמונה. אם לא — סמנו כאן כדי להמשיך עם התמונה הנוכחית, שתישמר בשם של המין החדש.')
            self.fields['on_conflict'] = forms.ChoiceField(required=False, widget=forms.RadioSelect, label='כבר קיימת במסע תצפית של המין החדש — מה לעשות?',
                choices=[('merge', 'להחליף את התמונה/הסרטון של התצפית הקיימת במדיה של תצפית זו, ולמחוק את תצפית זו'),
                         ('remove', 'למחוק את תצפית זו (כולל המדיה שלה) ולהשאיר את התצפית הקיימת כמות שהיא')],
                help_text='לביטול הפעולה — אל תשמרו, והשאירו את התצפית כפי שהיא.')
        # Whether this sample is the species' defining (gallery-representative) sample is
        # now checked live against the current species+trip fields (see form.html and
        # views.species_area_status), since either one changing changes the answer.
        self.fields['image'].help_text = 'JPEG, PNG או WebP, עד 10MB ועד 25 מיליון פיקסלים. מומלץ צילום רוחבי 1920×1080 ומעלה. נשמור JPEG עד 1920×1080, ללא חיתוך או הגדלת תמונה קטנה. תמונה שהועלתה תשמש כתצוגה מקדימה לסרטון; ללא סרטון תיפתח התמונה המלאה. ללא תמונה נשתמש בתצוגה המקדימה של YouTube. העלו רק תמונות שיש לכם הרשאה לפרסם.'
        # An order/family/genus observation describes a taxon, not a dive: the trip (and what hangs on it,
        # the dive site and day) isn't asked for. Disabled fields keep whatever the observation already
        # has, so editing an old one never wipes its trip. The picker script mirrors this live.
        self.fields['trip'].widget.attrs['required'] = True   # browser-side check; a disabled field is exempt from it
        kind_now = (self.data.get('kind') if self.is_bound else None) or self.initial.get('kind') or self.instance.kind
        if kind_now in self.TAXON_KINDS:
            for name in ('trip', 'site', 'site_other', 'site_other_en', 'day', 'create_trip', 'new_trip_region', 'new_trip_year', 'new_trip_month'):
                if name in self.fields: self.fields[name].disabled = True
            self.fields['trip'].help_text = 'לא נדרש לתצפית ברמת סדרה, משפחה או סוג.'
    TAXON_KINDS = (Sample.Kind.ORDER, Sample.Kind.FAMILY, Sample.Kind.GENUS)

    def localize(self, lang):
        """The observation form in the page's language (localize_fields), plus what is special to it: the existing
        gallery photo's extra help, the cf./juv. reference rows and the dive sites sorted by their English names.
        Called by the view once every field is in place (the photographer field and the manager fields are added
        there)."""
        if lang == 'en':
            suffix = ' לתצפית יש תמונה חלופית משלה — כדי לבחור תמונה קיימת יש למחוק אותה קודם.'
            field = self.fields.get('existing_image')
            extra = ''
            if field is not None and str(field.help_text).endswith(suffix):
                field.help_text, extra = str(field.help_text)[:-len(suffix)], suffix
        localize_fields(self, lang)
        if lang != 'en':
            return
        from .templatetags.seaslugs_i18n import t
        from .models import IdentificationQualifier, LifeStage
        if extra: self.fields['existing_image'].help_text += t(extra, lang)
        for name, model in (('identification_qualifier', IdentificationQualifier), ('life_stage', LifeStage)):
            if name in self.fields:
                self.fields[name].choices = reference_choices(model, lang)
                self.fields[name].widget.lang = lang
        sites = {str(x.pk): english_name(x) for x in Site.objects.all()}
        choices = [(value, sites.get(value) or label) for value, label in self.fields['site'].choices]
        self.fields['site'].choices = [c for c in choices if c[0] not in sites] + sorted((c for c in choices if c[0] in sites), key=lambda c: c[1].lower())

    def localize_errors(self):
        localize_errors(self)

    def _post_clean(self):
        super()._post_clean()
        # "create a trip from this observation" ticked but not done (its own fields have errors): the model's "choose a
        # dive trip" would only repeat them
        if self.cleaned_data.get('create_trip') and not self.cleaned_data.get('trip') and 'trip' in self._errors:
            del self._errors['trip']

    def _place_after(self, anchor, *names):
        """Moves the given fields (those that exist) right after `anchor`, so as_p shows them together."""
        names = [n for n in names if n in self.fields]
        if anchor not in self.fields or not names: return
        moved = {n: self.fields.pop(n) for n in names}
        fields = {}
        for key, field in self.fields.items():
            fields[key] = field
            if key == anchor: fields.update(moved)
        self.fields = fields

    def clean_new_place(self, data):
        """The "other" dive site and the "create a trip from this observation" box. Checks what they need -- the new
        trip's region, year and month; the new site's Hebrew name and a region to put it in -- and, when the rest of the
        form is valid, adds the site and the trip and puts them into the observation. The rows are created here, before
        the model's own checks (which need a trip), so the view runs the validation in a transaction that is rolled back
        when the form is invalid in the end (views.edit)."""
        create_trip = bool(data.get('create_trip')) and 'create_trip' in self.fields and not self.fields['create_trip'].disabled
        other_site = data.get('site') == 'other' and not self.fields['site'].disabled
        region = None
        if create_trip:
            region = data.get('new_trip_region')
            for name, message in (('new_trip_region', 'יש לבחור את אזור המסע.'), ('new_trip_year', 'יש לציין את שנת הצלילה.'),
                                  ('new_trip_month', 'יש לציין את חודש הצלילה.')):
                if not data.get(name) and name not in self.errors: self.add_error(name, message)
            day, year, month = data.get('day'), data.get('new_trip_year'), data.get('new_trip_month')
            if day and year and month:
                from datetime import date
                try: date(year, month, day)
                except ValueError: self.add_error('day', 'תאריך לא תקין.')
            site = data.get('site')
            if isinstance(site, Site) and region and site.region_id != region.pk:
                self.add_error('site', 'אתר הצלילה אינו שייך לאזור המסע.')
        elif data.get('trip'):
            region = data['trip'].region
        if other_site:
            name, name_en = (data.get('site_other') or '').strip(), ' '.join((data.get('site_other_en') or '').split())
            name = ' '.join(name.split())
            if not name:
                if 'site_other' not in self.errors: self.add_error('site_other', 'יש לכתוב את שם אתר הצלילה בעברית.')
            elif region is None and not (create_trip and 'new_trip_region' in self.errors):
                self.add_error('site', 'כדי להוסיף אתר צלילה חדש יש לבחור מסע צלילה (שהאזור שלו ידוע) או לסמן יצירת מסע מתצפית זו ולבחור אזור.')
        if self.errors:
            return
        if other_site:
            site = self.create_new_site(region, name, name_en)
            data['site'], data['site_other'] = site, ''
        if create_trip:
            data['trip'] = self.create_quick_trip(data, region)

    def create_new_site(self, region, name, name_en):
        """The "other" dive site: a site of that region with the same Hebrew or English name (any case) is used as is;
        otherwise a new one is added."""
        wanted = {n.lower() for n in (name, name_en) if n}
        same = next((x for x in Site.objects.filter(region=region) if wanted & ({x.name.lower(), x.name_en.lower()} - {''})), None)
        if same:
            return same
        self.created_site = Site.objects.create(region=region, name=name, name_en=name_en)
        return self.created_site

    def create_quick_trip(self, data, region):
        """A one-dive trip made from this observation: its region, year, month, day and site, named and coded like a trip
        added on the trips page (trip_naming), after the observation's photographer."""
        from .trip_naming import suggest_title, suggest_code, photographer_letter, region_code
        photographer = data.get('photographer') or self.instance.owner
        site = data.get('site') if isinstance(data.get('site'), Site) else None
        year, month, day = data['new_trip_year'], data['new_trip_month'], data.get('day')
        region_code(region, persist=True)
        photographer_letter(photographer, persist=True)
        trip = DiveTrip.objects.create(
            title=suggest_title(photographer, region, site, year, month, day), code=suggest_code(photographer, region, year, month, day),
            year=year, month=month, start_day=day, duration_days=1, region=region, site=site, country=region.country,
            country_name=region.country.name_en or region.country.name, region_name=region.name_en or region.name)
        self.created_trip = trip
        return trip

    @staticmethod
    def taxon_for(kind, order='', family='', genus=''):
        """The TaxonOrder / TaxonFamily / TaxonGenus row a taxon-level sample stands for (None
        when its name has no row in the taxonomy tables). A family with sub-family rows is
        represented by its plain row, as on the family page."""
        if kind == Sample.Kind.GENUS and genus:
            return TaxonGenus.objects.filter(name=genus).first()
        if kind == Sample.Kind.FAMILY and family:
            rows = list(TaxonFamily.objects.filter(name=family))
            return next((r for r in rows if not r.sub_family), rows[0] if rows else None)
        if kind == Sample.Kind.ORDER and order:
            return TaxonOrder.objects.filter(name=order, sub_order='', superfamily='').first()
        return None

    def enable_taxon_files(self):
        """Managers only (these texts and files are shared page content, not the sample's own):
        adds the page content of the order/family/genus this sample stands for -- description,
        identification and sources (Hebrew and English) and an article PDF for any of the three,
        plus the identification file with its caption and source for a genus -- so they can be
        edited right here instead of in the admin."""
        for attr, label, rows in self.TAXON_TEXT_FIELDS:
            self.fields['taxon_' + attr] = TaxonTextField(required=False, label=label,
                widget=forms.Textarea(attrs={'rows': rows, 'data-taxon-file': 'any'}),
                help_text='קישור בכל שורה (אפשר להוסיף טקסט לפני הקישור).' if attr == 'sources' else '')
        from .models import Article
        self.fields['taxon_articles'] = forms.ModelMultipleChoiceField(Article.objects.all(), required=False,
            label='מאמרים של הסדרה / המשפחה / הסוג',
            widget=forms.SelectMultiple(attrs={'data-taxon-file': 'any', 'size': 6}),
            help_text='בחירה מתוך המאמרים שכבר הועלו (Ctrl/Cmd לבחירה של כמה). מאמר חדש מעלים פעם אחת בניהול ← מאמרים.')
        self.fields['taxon_identification_file'] = forms.FileField(required=False, label='קובץ זיהוי של הסוג בעברית (PDF או תמונה)',
            widget=TaxonFileInput(attrs={'data-taxon-file': 'genus'}),
            validators=[FileExtensionValidator(IDENTIFICATION_FILE_EXTENSIONS), validate_taxon_file_size],
            help_text='תרשים, לוח תמונות או מפתח לזיהוי המינים בסוג: PDF או תמונה (JPG, PNG, WebP, GIF), עד 20MB.')
        self.fields['taxon_identification_page'] = PreviewPageField(required=False, min_value=1, initial=1, label='עמוד לתצוגה מקדימה (עברית)',
            widget=forms.NumberInput(attrs={'data-taxon-file': 'genus', 'min': 1, 'style': 'width:6em'}),
            help_text='העמוד ב-PDF שמוצג בריבוע התצוגה המקדימה ושבו הקובץ נפתח.')
        self.fields['taxon_identification_file_en'] = forms.FileField(required=False, label='קובץ זיהוי של הסוג באנגלית (PDF או תמונה)',
            widget=TaxonFileInput(attrs={'data-taxon-file': 'genus'}),
            validators=[FileExtensionValidator(IDENTIFICATION_FILE_EXTENSIONS), validate_taxon_file_size],
            help_text='מוצג באתר באנגלית (בלעדיו מוצג שם הקובץ העברי), עד 20MB.')
        self.fields['taxon_identification_page_en'] = PreviewPageField(required=False, min_value=1, initial=1, label='עמוד לתצוגה מקדימה (אנגלית)',
            widget=forms.NumberInput(attrs={'data-taxon-file': 'genus', 'min': 1, 'style': 'width:6em'}),
            help_text='העמוד ב-PDF האנגלי שמוצג בריבוע התצוגה המקדימה ושבו הקובץ נפתח.')
        self.fields['taxon_identification_caption'] = forms.CharField(required=False, max_length=300, label='כיתוב לקובץ הזיהוי',
            widget=forms.TextInput(attrs={'data-taxon-file': 'genus'}))
        self.fields['taxon_identification_caption_en'] = forms.CharField(required=False, max_length=300, label='כיתוב לקובץ הזיהוי (אנגלית)',
            widget=forms.TextInput(attrs={'data-taxon-file': 'genus', 'dir': 'ltr'}))
        self.fields['taxon_identification_source'] = forms.CharField(required=False, max_length=300, label='מקור קובץ הזיהוי',
            widget=forms.TextInput(attrs={'data-taxon-file': 'genus'}))
        instance = self.instance
        if instance.pk:
            kind, order, family, genus = instance.kind, instance.order, instance.family, instance.genus
        else:   # a new observation opened from a taxon page: kind and name arrive as initial values
            kind, order, family, genus = (self.initial.get(k) or '' for k in ('kind', 'order', 'family', 'genus'))
        taxon = self.taxon_for(kind, order, family, genus)
        if taxon is not None:
            for attr, _label, _rows in self.TAXON_TEXT_FIELDS:
                self.initial['taxon_' + attr] = getattr(taxon, attr)
            self.initial['taxon_articles'] = list(taxon.articles.values_list('pk', flat=True))
            if kind == Sample.Kind.GENUS:
                for code, suffix in taxon.IDENTIFICATION_SUFFIX.items():
                    file = taxon.identification_file_in(code)
                    self.initial['taxon_identification_file' + suffix] = file or None
                    self.initial['taxon_identification_page' + suffix] = taxon.identification_page_in(code)
                    if file:
                        widget = self.fields['taxon_identification_file' + suffix].widget
                        widget.link_url = taxon.identification_open_url(code)
                        widget.preview_url = taxon.identification_preview_url(code)
                self.initial['taxon_identification_caption'] = taxon.identification_caption
                self.initial['taxon_identification_caption_en'] = taxon.identification_caption_en
                self.initial['taxon_identification_source'] = taxon.identification_source

    # (TaxonOrder/Family/Genus attribute, label, textarea rows) -- the page texts every taxon-level sample can edit
    TAXON_TEXT_FIELDS = (
        ('description_he', 'תיאור בעברית (של הסדרה / המשפחה / הסוג)', 5),
        ('description_en', 'תיאור באנגלית (של הסדרה / המשפחה / הסוג)', 5),
        ('identification_he', 'סימני זיהוי בעברית', 4),
        ('identification_en', 'סימני זיהוי באנגלית', 4),
        ('sources', 'מקורות', 3),
    )
    TAXON_FILE_FIELDS = (tuple('taxon_' + attr for attr, _l, _r in TAXON_TEXT_FIELDS)
                         + ('taxon_articles', 'taxon_identification_file', 'taxon_identification_page', 'taxon_identification_file_en', 'taxon_identification_page_en', 'taxon_identification_caption', 'taxon_identification_caption_en', 'taxon_identification_source'))
    # the identification file, its captions and its source exist for genera only
    GENUS_ONLY_FIELDS = ('taxon_identification_file', 'taxon_identification_page', 'taxon_identification_file_en', 'taxon_identification_page_en', 'taxon_identification_caption', 'taxon_identification_caption_en', 'taxon_identification_source')

    def clean_taxon_files(self, data):
        """Rejects an upload/clear that has no taxon row to attach to or that does not match
        the sample's kind (the fields stay on the page while the kind select changes)."""
        if 'taxon_articles' not in self.fields:
            return
        touched = [n for n in self.TAXON_FILE_FIELDS if n in self.changed_data]
        if not touched:
            return
        kind = data.get('kind')
        if kind not in self.TAXON_KINDS:
            self.add_error(touched[0], 'קבצים אלה מתאימים רק לדגימה מסוג סדרה, משפחה או סוג.')
            return
        if kind != Sample.Kind.GENUS and any(n in self.GENUS_ONLY_FIELDS for n in touched):
            self.add_error(next(n for n in touched if n in self.GENUS_ONLY_FIELDS), 'קובץ זיהוי, כיתוב ומקור זמינים רק בסוג.')
            return
        if self.taxon_for(kind, data.get('order') or '', data.get('family') or '', data.get('genus') or '') is None:
            self.add_error(touched[0], 'לא נמצאה שורה בטבלת הטקסונומיה לסדרה/משפחה/סוג שנבחרו — יש להוסיף אותה בניהול.')

    def save_taxon_files(self, sample):
        """After the sample is saved: store/clear the order/family/genus files submitted with it."""
        if 'taxon_articles' not in self.fields or sample.kind not in self.TAXON_KINDS:
            return None
        taxon = self.taxon_for(sample.kind, sample.order, sample.family, sample.genus)
        if taxon is None:
            return None
        changed = []
        def apply(attr, field):
            if field not in self.changed_data:
                return
            value = self.cleaned_data.get(field)
            current = getattr(taxon, attr)
            if current:
                current.delete(save=False)
            if value:
                setattr(taxon, attr, value)
            changed.append(attr)
        if 'taxon_articles' in self.changed_data:
            taxon.articles.set(self.cleaned_data.get('taxon_articles') or [])
        for attr, _label, _rows in self.TAXON_TEXT_FIELDS:
            if 'taxon_' + attr in self.changed_data:
                setattr(taxon, attr, self.cleaned_data.get('taxon_' + attr) or '')
                changed.append(attr)
        if sample.kind == Sample.Kind.GENUS:
            apply('identification_file', 'taxon_identification_file')
            apply('identification_file_en', 'taxon_identification_file_en')
            for attr in ('identification_page', 'identification_page_en'):
                if 'taxon_' + attr in self.changed_data:
                    setattr(taxon, attr, self.cleaned_data.get('taxon_' + attr) or 1)
                    changed.append(attr)
            for attr, field in (('identification_caption', 'taxon_identification_caption'), ('identification_caption_en', 'taxon_identification_caption_en'),
                            ('identification_source', 'taxon_identification_source')):
                if field in self.changed_data:
                    setattr(taxon, attr, self.cleaned_data.get(field) or '')
                    changed.append(attr)
        if changed:
            taxon.save(update_fields=changed)
        return taxon

    def enable_add_links(self):
        """Show an "add a value" link next to the two reference-table selects (managers only --
        the tables are edited in the admin)."""
        for name, model in (('identification_qualifier', 'identificationqualifier'), ('life_stage', 'lifestage')):
            self.fields[name].widget.add_url = reverse(f'admin:observations_{model}_add')
    def clean(self):
        data = super().clean()
        data['kind'] = data.get('kind') or Sample.Kind.SPECIES
        if self.add_prefix('spotter') not in self.data:
            data['spotter'] = self.instance.spotter      # a post without the field (an older open form, a script) changes nothing

        # An existing gallery image chosen instead of an upload: the sample points at the very same stored
        # file (images are shared between records -- see media_transfer.delete_image_if_unused), and the
        # "one image, one observation" rule is waived because the choice is deliberate.
        reference = (data.get('existing_image') or '').strip()
        uploaded = self.files.get(self.add_prefix('image'))
        if reference and 'existing_image' in self.fields:
            match = re.search(r'/observations/(\d+)/photo/?(?:[?#].*)?$', reference)
            source = Sample.objects.filter(pk=int(match.group(1)), deleted_at__isnull=True).exclude(image='').first() if match else None
            if source and source.gallery_source_id: source = source.gallery_source   # always the photo's owner
            if not source or source.deleted_at or (source.status != Sample.Status.PUBLISHED and source.pk != self.instance.gallery_source_id):
                self.add_error('existing_image', 'הכתובת אינה כתובת של תמונה קיימת בגלריה. בחרו תמונה מהרשימה, או הדביקו את כתובת התמונה כפי שהועתקה מהאתר.')
            elif uploaded:
                self.add_error('existing_image', 'רק אחד מהשדות יכול להיות מוגדר: תמונה חלופית (העלאת קובץ) או תמונה קיימת בגלריה.')
            elif self.instance.pk and source.pk == self.instance.pk:
                self.add_error('existing_image', 'זו התמונה של התצפית עצמה.')
            elif self.instance.pk and not self.instance.gallery_source_id and self.instance.image and self.instance.gallery_references.filter(deleted_at__isnull=True).exists():
                self.add_error('existing_image', 'התמונה של תצפית זו מוצגת גם בתצפיות אחרות (כתמונה קיימת בגלריה), ולכן אי אפשר להחליף אותה בתמונה של תצפית אחרת.')
            else:
                data['image'] = source.image.name
                self.instance.gallery_source = source
                self.instance._gallery_choice = True
        elif 'existing_image' in self.fields and self.instance.gallery_source_id and not uploaded:
            # the gallery-image address was erased: the observation no longer shows that photo
            data['image'] = ''
            self.instance.gallery_source = None
            self.instance._gallery_choice = True
        if uploaded:
            self.instance.gallery_source = None   # an uploaded alternate image is the observation's own
        # species_other, if filled in, always wins -- it's a deliberate manual override.
        # Otherwise, whatever was typed into species must match an existing species
        # exactly (case-insensitively); if it doesn't, that's a validation error rather
        # than a silent fallback, since a typo or a near-miss must not quietly become an
        # "unidentified species" record.
        species_text = (data.get('species') or '').strip()
        other_text = (data.get('species_other') or '').strip()
        if data['kind'] in (Sample.Kind.ORDER, Sample.Kind.FAMILY, Sample.Kind.GENUS):
            # A taxon-level sample is identified by its order / family / genus field; a species
            # (or "other species") left over from switching kinds does not apply.
            species_text = other_text = ''
            data['species_other'] = ''
        # instance.undetermined_variant only ever comes from the catalog-match branch
        # below -- reset it up front so a switch to species_other, or clearing the
        # field, drops any letter left over from a previous edit of this instance.
        self.instance.undetermined_variant = ''
        if other_text:
            data['species'] = None
            data['species_other'] = other_text
        elif species_text:
            match, variant = resolve_species(data.get('genus'), species_text)
            if match:
                data['species'] = match
                data['species_other'] = ''
                self.instance.undetermined_variant = variant
            else:
                self.add_error('species', 'לא נמצא מין תואם ברשימה (ביחד עם הסוג שנבחר). יש לבחור מין קיים, או למלא "מין אחר".')
                data['species'] = None
        else:
            data['species'] = None
            data['species_other'] = ''

        value = data.get('site')
        if value == 'other':
            data['site'] = 'other'     # becomes a dive site of the region in clean_new_place (below)
        elif value:
            try:
                data['site'] = Site.objects.get(pk=value)
            except (Site.DoesNotExist, ValueError, TypeError):
                self.add_error('site','ערך לא תקין.')
                data['site'] = None
            else:
                data['site_other'] = ''
        else:
            data['site'] = None
            data['site_other'] = ''
        self.species_change = self._check_species_change(data)
        self.clean_taxon_files(data)
        if data.get('trip') and data.get('create_trip'):
            data['trip'] = None        # the box wins over a trip left chosen (the browser disables the list anyway)
        # A dive-trip planning is written only for a trip that has not ended yet; one whose date has passed is closed
        # (planned_trips.py) and can only be turned into a regular dive trip (kind "collection" with media).
        trip = data.get('trip')
        if data.get('kind') == Sample.Kind.PLANNED and trip and trip.year and trip.month:
            from datetime import date
            if trip.series_end_date() < date.today():
                self.add_error('trip', 'תאריך המסע כבר עבר, ולכן התכנון נסגר. אפשר להפוך אותו למסע צלילה רגיל: '
                                       'בחרו את הסוג "אוסף מינים / מסע צלילה" והוסיפו סרטון או תמונה.')
        self.clean_new_place(data)
        if data.get('site') == 'other':
            data['site'] = None        # not saved (the form has errors): the choice and the names stay on the page
        return data
    def _check_species_change(self, data):
        """None unless an existing species observation is being given another catalogued species (or sp. letter). Then
        {'conflict': the observation of that species already on the trip or None, 'choice': 'merge' / 'remove' / '',
        'keep': keep the current photo}. Raises the form errors that stop the save until the editor has said what to do:
        an updated photo (or a deliberate keep of the current one) and, when the new species is already on the trip,
        what becomes of the two observations."""
        if not self._original_identity or data.get('kind') != Sample.Kind.SPECIES or 'on_conflict' not in self.fields: return None
        species = data.get('species')
        identity = (species.pk if species else None, self.instance.undetermined_variant)
        if not species or identity == self._original_identity: return None
        trip = data.get('trip')
        conflict = None
        if trip:
            conflict = Sample.objects.filter(kind=Sample.Kind.SPECIES, species=species, trip=trip, deleted_at__isnull=True,
                undetermined_variant=self.instance.undetermined_variant).exclude(pk=self.instance.pk).first()
        choice = data.get('on_conflict') or ''
        keep = bool(data.get('keep_old_media'))
        change = {'conflict': conflict, 'choice': choice if conflict else '', 'keep': keep}
        if conflict:
            self.instance._allow_species_collision = True       # decided here instead of by Sample.clean's hard block
            if not choice:
                self.add_error('on_conflict', f'המין החדש כבר קיים במסע זה בתצפית אחרת ({conflict}). בחרו מה לעשות בשתי התצפיות.')
        if choice != 'remove':
            original = Sample.objects.filter(pk=self.instance.pk).first()
            own_image = bool(original and original.image and not original.gallery_source_id)
            new_media = bool(self.files.get(self.add_prefix('image'))) or bool(getattr(self.instance, '_gallery_choice', False))
            if own_image and not new_media and not keep:
                self.add_error('keep_old_media', 'שינוי המין מחייב תמונה מעודכנת עם שם המין החדש. העלו תמונה בשדה התמונה, או סמנו שברצונכם להמשיך עם התמונה הקיימת.')
        return change
    def clean_image(self):
        file = self.cleaned_data.get('image')
        if not file or not hasattr(file, 'content_type'): return file
        if file.size > 10 * 1024 * 1024: raise forms.ValidationError('התמונה גדולה מ־10MB.')
        try:
            file.seek(0)
            with Image.open(file) as original:
                if original.format not in {'JPEG','PNG','WEBP'} or original.width * original.height > 25_000_000:
                    raise ValueError()
                image = ImageOps.exif_transpose(original).convert('RGB')
                image.thumbnail((1920,1080), Image.Resampling.LANCZOS)
                output = BytesIO()
                image.save(output,format='JPEG',quality=80,optimize=True)
            return ContentFile(output.getvalue(),name=f'{uuid4().hex}.jpg')
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            raise forms.ValidationError('יש להעלות תמונת JPEG, PNG או WebP תקינה, עד 25 מיליון פיקסלים.')


class SampleChangelistForm(forms.ModelForm):
    """The inline-editable columns of the Samples admin list (like the Species list): order,
    family, genus and species (epithet only) plus the cf./aff. and juv. markers. The species
    column is looked up through genus + epithet exactly like the observation form does; only a
    SPECIES-kind sample has one."""
    species = forms.CharField(label='מין', required=False, widget=forms.TextInput(attrs={'size': 12, 'list': 'sample-species-options', 'autocomplete': 'off'}))
    identification_qualifier = forms.ChoiceField(label='סימון זהות', required=False,
        choices=lambda: [('', '—')] + [(r.code, r.code) for r in IdentificationQualifier.objects.all()])
    life_stage = forms.ChoiceField(label='שלב חיים', required=False,
        choices=lambda: [('', '—')] + [(r.code, r.code) for r in LifeStage.objects.all()])
    class Meta:
        model = Sample
        fields = ['order', 'family', 'genus', 'species', 'identification_qualifier', 'life_stage']
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk: self.initial['species'] = species_epithet_with_variant(self.instance)
    def clean(self):
        data = super().clean()
        if self.instance.kind != Sample.Kind.SPECIES:
            data['species'] = None
            return data
        text = (data.get('species') or '').strip()
        if text:
            match, variant = resolve_species(data.get('genus'), text)
            if match:
                data['species'] = match
                self.instance.undetermined_variant = variant
            else:
                self.add_error('species', 'לא נמצא מין תואם ברשימה (ביחד עם הסוג).')
                data['species'] = None
        else:
            data['species'] = None
            self.instance.undetermined_variant = ''
        return data
    def _post_clean(self):
        if self.instance.deleted_at:
            # A deleted observation is only listed here so it can be restored: its (possibly incomplete
            # or duplicate) data must not block saving the other rows of the list.
            from django.forms.models import construct_instance
            self.instance = construct_instance(self, self.instance, self._meta.fields, self._meta.exclude)
            return
        super()._post_clean()
    def add_error(self, field, error):
        # The model's own validation reports problems on fields this list form does not have (media,
        # trip...). Django would raise a ValueError -- a server error page -- for those; show them as
        # the row's general errors instead.
        from django.core.exceptions import ValidationError, NON_FIELD_ERRORS
        if field is None and isinstance(error, ValidationError) and hasattr(error, 'error_dict'):
            rebuilt = {}
            for name, errors in error.error_dict.items():
                if name == NON_FIELD_ERRORS or name in self.fields:
                    rebuilt.setdefault(name, []).extend(errors)
                    continue
                try: label = str(Sample._meta.get_field(name).verbose_name)
                except Exception: label = name
                rebuilt.setdefault(NON_FIELD_ERRORS, []).extend(ValidationError(f'{label}: {message}') for e in errors for message in e.messages)
            error = ValidationError(rebuilt)
        super().add_error(field, error)


class DiveTripForm(forms.ModelForm):
    country = forms.ChoiceField(label='מדינה')
    region = forms.ChoiceField(label='אזור')
    class Meta:
        model = DiveTrip
        fields = ['title','country','region','year','month','start_day','duration_days','reserve']
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['region'].help_text = 'רשימת האזורים מסוננת לפי המדינה שנבחרה.'
        for name, model in [('country',Country),('region',Region)]:
            self.fields[name].choices = [('', 'בחרו…')] + [(str(x.pk), str(x)) for x in model.objects.all()]
            if self.instance.pk:
                self.initial[name] = str(getattr(self.instance,name+'_id') or '')
    def clean(self):
        data = super().clean()
        for name, model in [('country',Country),('region',Region)]:
            value = data.get(name)
            data[name] = model.objects.get(pk=value) if value else None
        if data.get('region') and data.get('country') and data['region'].country_id != data['country'].id:
            self.add_error('region', 'האזור אינו שייך למדינה שנבחרה.')
        return data
    def save(self, commit=True):
        trip = super().save(commit=False)
        if trip.country_id: trip.country_name = trip.country.name_en or trip.country.name
        if trip.region_id: trip.region_name = trip.region.name_en or trip.region.name
        if commit: trip.save()
        return trip


class SpeciesQuickForm(forms.Form):
    """A manager adds a species that is not in the catalog yet, from the observation form. Follows the
    catalog rules: no duplicates (a name already there is refused), an author for every species except
    an undescribed "sp." one, and the family/order/superfamily filled in from the taxonomy tables."""
    genus = forms.CharField(max_length=150, label='סוג (Genus)')
    species = forms.CharField(max_length=150, label='מין (Species)', help_text='שם המין בלבד, למשל strigata. אפשר גם cf. strigata או sp. 7.')
    author = forms.CharField(required=False, max_length=200, label='מחבר ושנת תיאור', help_text='למשל Rudman, 1982. חובה לכל מין מלבד sp. שטרם תואר.')
    family = forms.CharField(required=False, max_length=150, label='משפחה (Family)', help_text='נשלף אוטומטית כשהסוג כבר קיים. לסוג חדש יש למלא.')
    order = forms.CharField(required=False, max_length=150, label='סדרה (Order)')
    name_he = forms.CharField(required=False, max_length=200, label='שם בעברית (לא חובה)')
    name_en = forms.CharField(required=False, max_length=200, label='שם באנגלית (לא חובה)')

    def clean(self):
        data = super().clean()
        genus, epithet = ' '.join((data.get('genus') or '').split()), ' '.join((data.get('species') or '').split())
        if not genus or not epithet:
            return data
        data['genus'], data['species'] = genus, epithet
        if ' ' in genus:
            self.add_error('genus', 'הסוג הוא מילה אחת.')
        elif Species.find_by_name(f'{genus} {epithet}'):
            self.add_error('species', 'המין כבר קיים ברשימה.')
        if not (data.get('author') or '').strip() and not re.match(r'^sp(\.|\s|$)', epithet, re.I):
            self.add_error('author', 'חובה לציין מחבר ושנה (רק sp. שטרם תואר פטור).')
        family, order, superfamily = (data.get('family') or '').strip(), (data.get('order') or '').strip(), ''
        known = TaxonGenus.objects.select_related('family__order').filter(name__iexact=genus).first()
        if known and known.family_id:
            family = family or known.family.name
            order = order or (known.family.order.name if known.family.order_id else '')
        row = TaxonFamily.objects.select_related('order').filter(name=family).exclude(order=None).first() if family else None
        if row:
            order = order or row.order.name
            superfamily = row.superfamily
        if not family:
            self.add_error('family', 'הסוג חדש ברשימה — יש לציין את המשפחה.')
        data.update(family=family, order=order, superfamily=superfamily, author=(data.get('author') or '').strip())
        return data

    def save(self):
        d = self.cleaned_data
        species = Species.objects.create(genus=d['genus'], species=d['species'], author=d['author'], family=d['family'],
            order=d['order'], superfamily=d['superfamily'], name_he=d['name_he'].strip(), name_en=d['name_en'].strip())
        # A new genus also gets its taxonomy row, so the gallery can show it.
        if not TaxonGenus.objects.filter(name__iexact=d['genus']).exists():
            family = TaxonFamily.objects.filter(name=d['family'], sub_family='').first()
            TaxonGenus.objects.create(name=d['genus'], family=family)
        return species


class SiteQuickForm(forms.ModelForm):
    """A dive site that is not in the list yet: its region and name (Hebrew, English optional). A name that is
    already in the region (Hebrew or English, any case) is refused, so the list never gets a duplicate."""
    region = forms.ModelChoiceField(Region.objects.select_related('country').order_by('name'), label='אזור')

    class Meta:
        model = Site
        fields = ['region', 'name', 'name_en']
        labels = {'name': 'שם האתר', 'name_en': 'שם האתר באנגלית (לא חובה)'}

    def clean(self):
        data = super().clean()
        region, name, name_en = data.get('region'), (data.get('name') or '').strip(), (data.get('name_en') or '').strip()
        if region and name:
            wanted = {n.lower() for n in (name, name_en) if n}
            same = next((x for x in Site.objects.filter(region=region) if wanted & ({x.name.lower(), x.name_en.lower()} - {''})), None)
            if same:
                shown = english_name(same) if getattr(self, 'lang', 'he') == 'en' else same.name
                self.add_error('name', f'האתר "{shown}" כבר קיים באזור הזה. בחרו אותו מרשימת האתרים.')
        data['name'], data['name_en'] = name, name_en
        return data


class TripQuickForm(forms.ModelForm):
    """The fast dive-trip form: place (a site, or just a region), year, month, optional day, and a
    suggested name and code (trip_naming) that the server fills in whenever they are left empty.
    `photographer` only feeds the name and code -- a trip has no photographer of its own."""
    region = forms.ModelChoiceField(Region.objects.select_related('country').all(), label='אזור')
    site = forms.ModelChoiceField(Site.objects.all(), required=False, label='אתר צלילה (לא חובה)')
    photographer = forms.ModelChoiceField(User.objects.none(), required=False, label='צלם')
    day = forms.IntegerField(required=False, min_value=1, max_value=31, label='יום (לא חובה)')
    title = forms.CharField(required=False, max_length=400, label='שם המסע')
    code = forms.CharField(required=False, max_length=40, label='סימון המסע (קוד)')

    class Meta:
        model = DiveTrip
        fields = ['region', 'site', 'year', 'month', 'duration_days', 'spotter', 'title', 'code']

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields['year'].required = True
        self.fields['month'].required = True
        self.fields['duration_days'].label = 'מספר ימים (לא חובה)'
        manager = bool(user and user.is_staff and user.has_perm('observations.change_sample'))
        from .photographers import photographer_users, photographer_label
        # a manager may name any photographer, guest photographers (inactive users) included
        self.fields['photographer'].queryset = photographer_users() if manager else User.objects.filter(pk=getattr(user, 'pk', None))
        self.fields['photographer'].label_from_instance = photographer_label
        self.fields['photographer'].required = False
        from .spotters import setup_spotter_field
        setup_spotter_field(self, 'ללא')
        self.fields['spotter'].label = 'ספוטר (לא חובה)'

    def clean(self):
        from .trip_naming import suggest_title, suggest_code
        data = super().clean()
        region, site = data.get('region'), data.get('site')
        if site and region and site.region_id != region.id:
            self.add_error('site', 'האתר אינו שייך לאזור שנבחר.')
        if data.get('month') and not 1 <= data['month'] <= 12:
            self.add_error('month', 'חודש בין 1 ל-12.')
        if not (region and data.get('year') and data.get('month')) or self.errors:
            return data
        photographer = data.get('photographer') or self.user
        day = data.get('day')
        if day:
            try:
                from datetime import date
                date(data['year'], data['month'], day)
            except ValueError:
                self.add_error('day', 'תאריך לא תקין.')
                return data
        if not (data.get('title') or '').strip():
            data['title'] = suggest_title(photographer, region, site, data['year'], data['month'], day)
        if not (data.get('code') or '').strip():
            data['code'] = suggest_code(photographer, region, data['year'], data['month'], day)
        data['title'], data['code'] = data['title'].strip(), data['code'].strip()
        return data

    def save(self, commit=True):
        from .trip_naming import photographer_letter, region_code
        trip = super().save(commit=False)
        trip.country = trip.region.country
        trip.country_name = trip.country.name_en or trip.country.name
        trip.region_name = trip.region.name_en or trip.region.name
        trip.start_day = self.cleaned_data.get('day')
        if commit:
            # a derived letter becomes permanent the first time a trip uses it
            region_code(trip.region, persist=True)
            photographer_letter(self.cleaned_data.get('photographer') or self.user, persist=True)
            trip.save()
        return trip


class GuestPhotographerForm(forms.Form):
    """A manager sets up a guest photographer: someone without an account whose photos a manager adds under their
    name (observations/photographers.py). Becomes an inactive user, with no password, in the photographer group."""
    first_name = forms.CharField(max_length=150, label='שם פרטי')
    last_name = forms.CharField(max_length=150, label='שם משפחה')
    first_name_en = forms.CharField(max_length=150, required=False, label='שם פרטי באנגלית')
    last_name_en = forms.CharField(max_length=150, required=False, label='שם משפחה באנגלית')
    email = forms.EmailField(required=False, label='דואר אלקטרוני')
    phone = forms.CharField(max_length=30, required=False, label='טלפון', validators=[PHONE_VALIDATOR])

    def group_name(self):
        from .photographers import PHOTOGRAPHER_GROUP
        return PHOTOGRAPHER_GROUP

    def clean_email(self):
        email = self.cleaned_data['email'].strip()
        if email and User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('כבר קיים משתמש עם כתובת הדואר הזו - אפשר לבחור אותו ברשימת הצלמים.' if self.group_name() == 'Macro photographer'
                                        else 'כבר קיים משתמש עם כתובת הדואר הזו. אפשר לצרף אותו לקבוצה Spotter בניהול המשתמשים.')
        return email

    def save(self):
        from django.contrib.auth.models import Group
        from .photographers import guest_username
        data = self.cleaned_data
        user = User(username=guest_username(data['first_name_en'], data['last_name_en']), first_name=data['first_name'],
                    last_name=data['last_name'], email=data['email'], is_active=False)
        user.set_unusable_password()
        user.save()
        user.groups.add(Group.objects.get_or_create(name=self.group_name())[0])
        profile, _ = Profile.objects.get_or_create(user=user)
        profile.first_name_en, profile.last_name_en, profile.phone = data['first_name_en'], data['last_name_en'], data['phone']
        profile.save()
        return user


class SpotterForm(GuestPhotographerForm):
    """A manager sets up a spotter (observations/spotters.py): an inactive user, with no password, in the spotter
    group. The family name is optional -- a spotter is often known by his first name only; the English first name is
    required because it makes the username, which is his permanent gallery address (/?spotter=<username>)."""
    last_name = forms.CharField(max_length=150, required=False, label='שם משפחה')
    first_name_en = forms.CharField(max_length=150, label='שם פרטי באנגלית')

    def group_name(self):
        from .spotters import SPOTTER_GROUP
        return SPOTTER_GROUP
