import calendar
import hashlib
import re
import uuid
from datetime import date, timedelta
from urllib.parse import urlparse, parse_qs
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator, FileExtensionValidator, RegexValidator
from django.db import models, transaction
from django.utils import timezone
from django.utils.text import slugify
from .local_videos import validate_local_video_folder, validate_local_video_file, validate_drive_video_id


def normalize_sp_spacing(text):
    """Canonicalize the space between an sp./spp. qualifier and its number or single-letter
    variant marker, so 'Tenellia sp.18'/'Tenellia sp. 18' and 'Coryphellina sp.A'/
    'Coryphellina sp. A' each compare equal -- photographers' filenames and the species
    table don't always agree on whether there's a space there. The letter case stays
    case-SENSITIVE (unlike the "sp."/"spp." word itself) so an ordinary lowercase
    continuation like "sp.aff" is never mistaken for a variant marker (see
    Sample.undetermined_variant/SpeciesArea.undetermined_variant for what the marker means)."""
    return re.sub(r'\b((?i:spp?\.))\s*(\d|[A-Z](?![A-Za-z]))', r'\1 \2', text or '')


UNDETERMINED_VARIANT_RE = re.compile(r'\b((?i:spp?\.))\s([A-Z])(?![A-Za-z])')


def split_undetermined_variant(text):
    """Split off a photographer's ad hoc A/B/C... undetermined-species marker (immediately
    following an sp./spp. qualifier, e.g. 'Coryphellina sp. A') from `text`, returning
    (text_without_the_marker, the_marker) -- or (text, '') when there is none. The marker
    can be followed by further text (an author citation, a qualifier...), exactly like the
    bare "sp." qualifier itself can be, since it only marks which physical, still-undescribed
    form of the genus this observation is -- it is not part of the catalogued scientific
    name (see Sample.undetermined_variant / SpeciesArea.undetermined_variant)."""
    normalized_text = normalize_sp_spacing(text or '').strip()
    match = UNDETERMINED_VARIANT_RE.search(normalized_text)
    if not match:
        return normalized_text, ''
    stripped = normalized_text[:match.start()] + match.group(1) + normalized_text[match.end():]
    return stripped.strip(), match.group(2)


def youtube_id(url):
    p = urlparse(url)
    host = (p.hostname or '').lower()
    if p.scheme != 'https' or host not in {'youtube.com','www.youtube.com','m.youtube.com','youtu.be'}:
        raise ValidationError('יש להזין קישור HTTPS לסרטון YouTube.')
    parts = p.path.strip('/').split('/')
    value = parts[0] if host == 'youtu.be' else (parse_qs(p.query).get('v', [''])[0] if p.path == '/watch' else (parts[1] if len(parts) == 2 and parts[0] in {'shorts','embed','live'} else ''))
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', value):
        raise ValidationError('קישור הסרטון אינו תקין.')
    return value


class Named(models.Model):
    name = models.CharField('שם בעברית', max_length=180)
    name_en = models.CharField('שם באנגלית', max_length=180, blank=True)
    class Meta:
        abstract = True
        ordering = ['name']
    def __str__(self): return self.name


class Country(Named):
    class Meta(Named.Meta): verbose_name = 'מדינה'; verbose_name_plural = 'מדינות'


# Codes the gallery itself uses for its pseudo-areas in shareable links (app.js AREA_PSEUDO_CODES) -- a sea can't take them.
RESERVED_SEA_URL_CODES = {'all', 'multi', 'migrant'}


class Sea(Named):
    # The sea's short code in shareable gallery links (/?area=med; app.js galleryQuery / applyGalleryQuery). Like
    # SpeciesArea.slug it is permanent once links are out: a sea without a code is linked as "sea-<id>".
    url_code = models.SlugField('קוד בקישורי הגלריה', max_length=30, blank=True,
        help_text='קוד קצר באנגלית לקישורים משותפים לגלריה, למשל med ← /?area=med. אין לשנות אחרי ששותפו קישורים.')
    class Meta(Named.Meta): verbose_name = 'ים'; verbose_name_plural = 'ימים'
    def clean(self):
        super().clean()
        code = (self.url_code or '').strip().lower()
        self.url_code = code
        if not code:
            return
        if code in RESERVED_SEA_URL_CODES or code.startswith('sea-'):
            raise ValidationError({'url_code': 'הקוד הזה שמור לגלריה עצמה.'})
        if Sea.objects.filter(url_code=code).exclude(pk=self.pk).exists():
            raise ValidationError({'url_code': 'הקוד הזה כבר משמש ים אחר.'})
    @property
    def gallery_code(self):
        return self.url_code or f'sea-{self.pk}'


class Region(Named):
    country = models.ForeignKey(Country, on_delete=models.PROTECT, verbose_name='מדינה')
    sea = models.ForeignKey(Sea, on_delete=models.PROTECT, verbose_name='ים')
    trip_code = models.CharField('אות/ות האזור בסימון מסעות', max_length=6, blank=True,
        help_text='משמשת בסימון המסע (למשל I26Aug). אם נשאר ריק, נקבעת אוטומטית בהוספת המסע הראשון באזור.')
    class Meta(Named.Meta): verbose_name = 'אזור'; verbose_name_plural = 'אזורים'
    def clean(self):
        super().clean()
        if self.trip_code and Region.objects.filter(trip_code=self.trip_code).exclude(pk=self.pk).exists():
            raise ValidationError({'trip_code': 'האות/ות האלה כבר משמשות אזור אחר.'})


class Site(Named):
    region = models.ForeignKey(Region, on_delete=models.PROTECT, verbose_name='אזור')
    class Meta(Named.Meta): verbose_name = 'אתר צלילה'; verbose_name_plural = 'אתרי צלילה'


ARTICLE_PDF_MAX_BYTES = 20 * 1024 * 1024


def validate_article_pdf_size(value):
    if getattr(value, 'size', 0) > ARTICLE_PDF_MAX_BYTES:
        raise ValidationError(f'הקובץ גדול מדי (עד {ARTICLE_PDF_MAX_BYTES // (1024 * 1024)}MB).')


class Article(models.Model):
    """The site's article library. Every article (its PDF in Hebrew and/or English) is uploaded here ONCE;
    species, orders, families, genera and dive trips then pick it from this table (their `articles`
    field), so one article can be shown from as many pages as it concerns. Listed at /articles/, and on
    the home page when show_on_home is ticked."""
    slug = models.SlugField('כתובת', max_length=120, unique=True,
        help_text='באותיות לטיניות, ספרות ומקפים -- חלק מכתובת הקובץ ומהעוגן ברשימת המאמרים.')
    title_he = models.CharField('כותרת (עברית)', max_length=300, blank=True)
    title_en = models.CharField('כותרת (אנגלית)', max_length=300, blank=True)
    source = models.CharField('מקור / מחברים', max_length=300, blank=True,
        help_text='למשל: Yonow, N. (2020). ZooKeys 1006. מוצג כפי שהוא בשתי השפות.')
    # An article written on the site (its sections are ArticleBlock rows) also has these; a PDF-only article does not.
    subtitle_he = models.CharField('כותרת משנה (עברית)', max_length=500, blank=True)
    subtitle_en = models.CharField('כותרת משנה (אנגלית)', max_length=500, blank=True)
    byline_he = models.CharField('קרדיט (עברית)', max_length=300, blank=True, help_text='למשל: תצלומים ותצפיות: בעז ליבס | אוקטובר 2026')
    byline_en = models.CharField('קרדיט (אנגלית)', max_length=300, blank=True)
    editorial_he = models.TextField('הערת עריכה (עברית)', blank=True, help_text='מוצגת בקטן בסוף המאמר.')
    editorial_en = models.TextField('הערת עריכה (אנגלית)', blank=True)
    link = models.URLField('קישור חיצוני (DOI וכד׳)', max_length=300, blank=True)
    # The library is a bibliography too: each entry has a kind (the section of /articles/ it is listed in), its full
    # bibliographic reference, and the short form species cite it by. An entry may be a reference only -- no PDF and
    # no sections (a book, or a paper not kept on the site): it is listed with its reference and its link.
    class Kind(models.TextChoices):
        GENERAL = 'general', 'מאמר מדעי בנושא כללי'
        GUIDE = 'guide', 'מגדיר / ספר זיהוי'
        DESCRIPTION = 'description', 'תיאור והגדרת מינים'
    kind = models.CharField('סוג', max_length=12, choices=Kind.choices, default=Kind.GENERAL,
        help_text='מגדירים; מאמרים שבהם תוארו או הוגדרו מינים (התיאור המקורי, מספור sp.); או מאמר מדעי בנושא כללי.')
    citation = models.TextField('ביבליוגרפיה', blank=True,
        help_text='הפניה מלאה: מחברים (שנה). כותרת. כתב העת / ההוצאה, כרך(גיליון): עמודים. מוצגת ברשימת המאמרים כפי שהיא.')
    short_ref = models.CharField('קיצור לציטוט', max_length=200, blank=True, db_index=True,
        help_text='הקיצור שבו מינים מצטטים את הפרסום, בדיוק כמו בשדה "מקור השם" של המין, '
                  'למשל "NSSI-2 Gosliner, Valdés & Behrens, 2018" או "Martín-Hervás et al., 2021". '
                  'כך "(Source: …)" בעמוד המין מקשר לכאן.')
    pdf_he = models.FileField('PDF בעברית', upload_to='articles/', blank=True,
        validators=[FileExtensionValidator(['pdf']), validate_article_pdf_size])
    pdf_en = models.FileField('PDF באנגלית', upload_to='articles/', blank=True,
        validators=[FileExtensionValidator(['pdf']), validate_article_pdf_size])
    published_on = models.DateField('תאריך פרסום באתר', default=date.today)
    show_on_home = models.BooleanField('הצגה בדף הבית', default=False)
    # Previews of the first page of each PDF -- made automatically (article_thumbs.py), never edited by hand.
    thumb_he = models.FileField('תצוגה מקדימה (עברית)', upload_to='articles/thumbs/', blank=True, editable=False)
    thumb_en = models.FileField('תצוגה מקדימה (אנגלית)', upload_to='articles/thumbs/', blank=True, editable=False)
    class Meta:
        ordering = ['-published_on', 'slug']
        verbose_name = 'מאמר'; verbose_name_plural = 'מאמרים'
    def __str__(self): return self.title_he or self.title_en or self.slug
    def clean(self):
        super().clean()
        if not (self.title_he or self.title_en):
            raise ValidationError('יש למלא כותרת בעברית או באנגלית.')
        # Content (a PDF, or sections written on the site) is checked in the admin form, where the sections are.
    def save(self, *args, **kwargs):
        # A replaced or removed PDF takes its preview with it (the old preview file is deleted by
        # _delete_replaced_files); a new preview is made right after the save.
        previous = Article.objects.filter(pk=self.pk).first() if self.pk else None
        for code in ('he', 'en'):
            if previous is None or getattr(previous, 'pdf_' + code).name != getattr(self, 'pdf_' + code).name:
                setattr(self, 'thumb_' + code, '')
        super().save(*args, **kwargs)
        from .article_thumbs import ensure_thumbnail
        for code in ('he', 'en'):
            if getattr(self, 'pdf_' + code) and not getattr(self, 'thumb_' + code):
                ensure_thumbnail(self, code)
    def title(self, lang):
        return (self.title_en or self.title_he) if lang == 'en' else (self.title_he or self.title_en)
    @property
    def is_reference_only(self):
        """A bibliography entry only: no PDF and no sections on the site."""
        return not (self.pdf_he or self.pdf_en) and not self.is_written
    def list_url(self, lang):
        from django.urls import reverse
        url = reverse('article-list') + ('?lang=en' if lang == 'en' else '')
        return f'{url}#{self.slug}'
    def thumb_url(self, lang):
        from django.urls import reverse
        code = self.pdf_lang(lang)
        return reverse('article-thumb', args=[self.slug, code]) if code else ''
    @property
    def is_written(self):
        """Written on the site (has sections), rather than an uploaded PDF only."""
        cached = getattr(self, '_prefetched_objects_cache', {}).get('blocks')
        return bool(cached) if cached is not None else self.blocks.exists()
    def page_url(self, lang):
        from django.urls import reverse
        url = reverse('article-page', args=[self.slug])
        return url + '?lang=en' if lang == 'en' else url
    def url(self, lang):
        """Where a link to the article leads: its page on the site when written here, else its PDF."""
        return self.page_url(lang) if self.is_written else self.pdf_url(lang)
    def first_figure(self):
        return next((b.sample for b in self.blocks.all() if b.kind == ArticleBlock.Kind.FIGURE and b.sample_id
                     and b.sample.image and not b.sample.deleted_at), None)
    def pdf_lang(self, lang):
        """The language whose PDF a page in `lang` links to: its own when uploaded, else the other one, else None."""
        other = 'he' if lang == 'en' else 'en'
        return next((code for code in (lang, other) if getattr(self, 'pdf_' + code)), None)
    def pdf_url(self, lang):
        from django.urls import reverse
        code = self.pdf_lang(lang)
        return reverse('article-pdf', args=[self.slug, code]) if code else ''


class Species(models.Model):
    # DERIVED -- never typed: always "<genus> <species>" (see sync_scientific_name). genus,
    # species (the epithet, which may also carry an open-nomenclature qualifier such as
    # "cf. strigata" or "sp. 7") and author are the authoritative fields. Kept as a stored,
    # indexed column because it is the natural key for lookups, transfers and filenames.
    scientific_name = models.CharField('שם מדעי (נגזר מסוג + מין)', max_length=200, db_index=True, editable=False)
    name_he = models.CharField('שם בעברית', max_length=200, blank=True)
    name_en = models.CharField('שם באנגלית', max_length=200, blank=True)
    source_id = models.CharField('מזהה מקור לייבוא', max_length=200, blank=True, editable=False)
    genus = models.TextField('Genus — סוג', blank=True)
    species = models.TextField('Species — שם המין', blank=True)
    author = models.TextField('Author — מחבר ושנת תיאור', blank=True)
    # An undescribed species marked "sp." with a number (or a number and a year) has no author: its name is the number a
    # book or paper gave it. This is that publication, e.g. "NSSI-2 Gosliner, Valdés & Behrens, 2018" or
    # "Martín-Hervás et al., 2021"; the site shows "Source: ..." where a described species shows its author
    # (Species.author_text, app.js authorText).
    name_source = models.CharField('מקור השם (sp. עם מספר)', max_length=200, blank=True,
        help_text='למין שטרם תואר ומסומן sp. עם מספר: הספר או המאמר שבו מופיע המספר, למשל "NSSI-2 Gosliner, Valdés & Behrens, 2018" '
                  'או "Martín-Hervás et al., 2021". מוצג במקום המחבר: (Source: …). ריק — לא מוצג דבר.')
    # The genus the species was first described in (ICZN: the authority is in parentheses exactly when the species now
    # stands in another genus) -- recorded so the parentheses can be checked rather than copied (author_parentheses_ok,
    # manage.py check_author_parentheses). Filled from WoRMS's "original combination" (migration 0131).
    original_genus = models.CharField('סוג מקורי (Original genus)', max_length=150, blank=True,
        help_text='הסוג שבו תואר המין לראשונה. לפי ICZN: מחבר בסוגריים רק אם המין עבר מאז לסוג אחר.')
    order = models.TextField('Order — סדרה', blank=True)
    family = models.TextField('Family — משפחה', blank=True)
    superfamily = models.TextField('Superfamily — על־משפחה', blank=True)
    accepted_genus = models.TextField('Accepted genus — סוג מקובל', blank=True)
    accepted_species = models.TextField('Accepted species — מין מקובל', blank=True)
    common_name = models.TextField('Common name — שם נפוץ', blank=True)
    transliteration = models.TextField('Transliteration — תעתיק', blank=True)
    language = models.TextField('Language — שפה', blank=True)
    formatted_author = models.TextField('Formatted author — מחבר מעוצב', blank=True)
    distribution = models.TextField('Distribution — תפוצה', blank=True)
    phylogenetic_order = models.CharField('סדר אבולוציוני', max_length=40, blank=True)
    full_species_name_with_order = models.TextField('שם מלא עם סדר — מהאקסל', blank=True)
    reference_author = models.TextField('מחבר נוסף / מקור זיהוי — Author באקסל', blank=True)
    # Content for the upcoming per-species page (not from the import spreadsheet -- entered by hand).
    habitat = models.TextField('בית גידול', blank=True)
    food = models.TextField('מזון', blank=True)
    is_migrant = models.BooleanField('מין מהגר', default=False)
    first_observed_year = models.PositiveSmallIntegerField('שנת תצפית ראשונה', null=True, blank=True, validators=[MinValueValidator(1900)])
    last_observed_year = models.PositiveSmallIntegerField('שנת תצפית אחרונה', null=True, blank=True, validators=[MinValueValidator(1900)])
    # A typical size range (size_from/size_to) plus, separately, the largest individual
    # actually observed (size_max, which may exceed the typical range) -- see size_text()
    # below for how these three combine into the sentence shown on the species page.
    size_from = models.DecimalField('גודל אופייני מינימלי (מ״מ)', max_digits=6, decimal_places=1, null=True, blank=True, validators=[MinValueValidator(0)])
    size_to = models.DecimalField('גודל אופייני מקסימלי (מ״מ)', max_digits=6, decimal_places=1, null=True, blank=True, validators=[MinValueValidator(0)])
    size_max = models.DecimalField('גודל מקסימלי שנצפה (מ״מ)', max_digits=6, decimal_places=1, null=True, blank=True, validators=[MinValueValidator(0)])
    description_he = models.TextField('תיאור בעברית', blank=True)
    description_en = models.TextField('תיאור באנגלית', blank=True)
    link = models.URLField('קישור', blank=True)
    # For the site manager only (admin table): a page to glance at what the species looks like --
    # an iNaturalist taxon page with photos when one exists, otherwise its WoRMS page. Never shown
    # on the public site; filled by the fill_reference_links command and editable by hand.
    reference_link = models.URLField('קישור עזר (תמונה / WoRMS)', max_length=300, blank=True)
    articles = models.ManyToManyField('Article', blank=True, related_name='species', verbose_name='מאמרים',
        help_text='בחירה מתוך טבלת המאמרים (מאמר מועלה פעם אחת בניהול ← מאמרים).')
    # Species-page content in both languages. habitat / food above hold the Hebrew text;
    # their English counterparts are habitat_en / food_en.
    habitat_en = models.TextField('בית גידול (אנגלית)', blank=True)
    food_en = models.TextField('מזון (אנגלית)', blank=True)
    identification_he = models.TextField('סימני זיהוי', blank=True)
    identification_en = models.TextField('סימני זיהוי (אנגלית)', blank=True)
    similar_species_he = models.TextField('מינים דומים', blank=True)
    similar_species_en = models.TextField('מינים דומים (אנגלית)', blank=True)
    native_range_he = models.TextField('תפוצה מקורית', blank=True)
    native_range_en = models.TextField('תפוצה מקורית (אנגלית)', blank=True)
    depth_min = models.PositiveSmallIntegerField('עומק מינימלי (מ׳)', null=True, blank=True)
    depth_max = models.PositiveSmallIntegerField('עומק מקסימלי (מ׳)', null=True, blank=True)
    # Migrant species: how and where it was recorded in the Mediterranean (the years are
    # first_observed_year / last_observed_year above).
    introduction_route_he = models.CharField('דרך ההגעה לים התיכון', max_length=200, blank=True)
    introduction_route_en = models.CharField('דרך ההגעה לים התיכון (אנגלית)', max_length=200, blank=True)
    med_status_he = models.CharField('מעמד בים התיכון', max_length=200, blank=True)
    med_status_en = models.CharField('מעמד בים התיכון (אנגלית)', max_length=200, blank=True)
    first_record_place_he = models.CharField('מקום התצפית הראשונה', max_length=200, blank=True)
    first_record_place_en = models.CharField('מקום התצפית הראשונה (אנגלית)', max_length=200, blank=True)
    last_record_place_he = models.CharField('מקום התצפית האחרונה', max_length=200, blank=True)
    last_record_place_en = models.CharField('מקום התצפית האחרונה (אנגלית)', max_length=200, blank=True)
    sources = models.TextField('מקורות (קישור בכל שורה)', blank=True)
    class Meta:
        ordering = [models.functions.NullIf('phylogenetic_order', models.Value('')).asc(nulls_last=True), 'scientific_name']
        verbose_name = 'מין'; verbose_name_plural = 'מינים'
    def __str__(self): return self.scientific_name
    def sync_scientific_name(self):
        """genus + species are authoritative: when both are set the scientific name is exactly
        "<genus> <species>". Compatibility for callers that only know a full name (importers
        reading filenames, the species catalog): when genus AND species are both blank they are
        split out of scientific_name (first word = genus, the rest = species); a name given
        with only one of the two is kept as typed."""
        genus, epithet = (self.genus or '').strip(), (self.species or '').strip()
        name = ' '.join((self.scientific_name or '').split())
        if not genus and not epithet and name:
            genus, _, epithet = name.partition(' ')
        if genus and epithet or not name:
            name = f'{genus} {epithet}'.strip()
        self.genus, self.species, self.scientific_name = genus, epithet, name
    # "Source:" in both languages, as on the photo labels (the owner's rule): it belongs with the Latin name line.
    SOURCE_LABEL = {'he': 'Source', 'en': 'Source'}
    @property
    def is_undescribed(self):
        """An undescribed species: its epithet is "sp." (with or without a number or letter)."""
        return bool(re.match(r'^sp\.', (self.species or '').strip()))
    @property
    def source_display(self):
        """The name source as shown to visitors: the publication as "Authors, Year", without the library's edition code
        ("NSSI-3 Gosliner, Valdés & Behrens, 2026" -> "Gosliner, Valdés & Behrens, 2026") -- the owner's uniform rule for
        sources, as on the photo labels. name_source itself keeps the code: it is the library entry's short_ref."""
        source = re.sub(r'^[A-Z]+-\d+\s+', '', (self.name_source or '').strip())
        as_name = self.source_publication_name() if source else ''
        return f'{source}, as {as_name}' if as_name else source
    def source_publication_name(self):
        """The name the source publication gives this species when it differs from the site's -- e.g. the site's
        Phestilla sp. 91 is "Tenellia sp. 91" in the 3rd edition (owner's decision, 28/12/2026; migration 0163) -- so the
        source reads "Gosliner, Valdés & Behrens, 2026, as Tenellia sp. 91"; '' when it is the same or not recorded
        (SpeciesPublicationName for the source's library entry)."""
        if not self.pk:
            return ''
        article = self.source_article()
        if article is None:
            return ''
        name = (SpeciesPublicationName.objects.filter(species=self, article=article)
                .values_list('name', flat=True).first() or '').strip()
        return name if name and name != (self.scientific_name or '').strip() else ''
    def author_text(self, lang='he'):
        """What follows the name: the author and year of a described species; for an undescribed "sp." species the
        source of its number, "Source: Gosliner, Valdés & Behrens, 2018" (source_display) -- without parentheses, which
        belong to a taxonomic authority only, as on the photo labels; '' when there is neither.
        dist/app.js authorText follows the same rule (catalog.js sends source_display) -- keep the two in step."""
        source = self.source_display
        if self.is_undescribed and source:
            return f'{self.SOURCE_LABEL.get(lang, "Source")}: {source}'
        return (self.author or '').strip()
    def author_parentheses_ok(self):
        """ICZN: the authority is in parentheses exactly when the species stands in another genus than the one it was
        described in. True / False against original_genus; None when that, or the author, is not known."""
        author, original = (self.author or '').strip(), (self.original_genus or '').strip()
        if not author or not original or self.is_undescribed:
            return None
        current = (self.accepted_genus or self.genus or '').strip()
        return author.startswith('(') == (original != current)
    def source_article(self):
        """The library entry (Article) the source of an undescribed species' name refers to -- the one whose short
        reference (Article.short_ref) is exactly that source; None for a site observation or an unknown source."""
        source = (self.name_source or '').strip()
        if not (self.is_undescribed and source):
            return None
        return Article.objects.filter(short_ref=source).first()
    @property
    def is_marked_sp(self):
        """A "sp." with a mark -- a number or a letter ("sp. 7", "sp. A"), not a bare "sp." (an unidentified animal)."""
        return bool(re.match(r'^sp\.\s*\S', (self.species or '').strip()))
    def site_source(self):
        """For a species marked on this site (the owner's own "sp. A" / "sp. 3"): the observation that defines it -- the
        earliest published observation of the species on the site, as "SeaSlugs.org.il observation: <photographer>,
        <region>, <year>" (in English, like a book citation); '' when it has none."""
        samples = Sample.objects.filter(species=self, kind=Sample.Kind.SPECIES, status=Sample.Status.PUBLISHED,
                                        deleted_at__isnull=True).select_related('trip__region', 'owner__profile')
        first = min(samples, key=lambda s: (s.trip.year or 9999, s.trip.month or 13, s.trip.start_day or 99, s.pk), default=None)
        if first is None:
            return ''
        trip = first.trip
        parts = [full_name_for(first.owner, 'en') if first.owner_id else '',
                 (trip.region.name_en or trip.region.name) if trip.region_id else '', str(trip.year or '')]
        return 'SeaSlugs.org.il observation: ' + ', '.join(p for p in parts if p)
    @property
    def full_name(self):
        """The scientific name followed by its author and year, e.g.
        "Chromodoris strigata Rudman, 1982" -- read-only, built from the authoritative fields."""
        return f'{self.scientific_name} {(self.author or "").strip()}'.strip()
    def save(self, *args, **kwargs):
        self.sync_scientific_name()
        update_fields = kwargs.get('update_fields')
        if update_fields is not None and ({'genus', 'species'} & set(update_fields)):
            kwargs['update_fields'] = set(update_fields) | {'scientific_name'}
        super().save(*args, **kwargs)
    @classmethod
    def find_by_name(cls, text):
        """Match `text` (typed into the observation form, or extracted from a bulk-import
        filename) against the catalog: an exact case-insensitive match on scientific_name,
        falling back to a spacing-tolerant compare (normalize_sp_spacing) so 'sp.18'/'sp. 18'
        are each recognised as the same species regardless of which spacing the catalog or
        the photographer used. Two undescribed "sp." forms of one genus that the photographer
        wants to tell apart are NOT distinguished here -- see Sample.undetermined_variant /
        SpeciesArea.undetermined_variant, and split_undetermined_variant, for that."""
        text = (text or '').strip()
        if not text:
            return None
        match = cls.objects.filter(scientific_name__iexact=text).first()
        if match:
            return match
        key = normalize_sp_spacing(text).casefold()
        return next((item for item in cls.objects.all() if normalize_sp_spacing(item.scientific_name).casefold() == key), None)
    def clean(self):
        super().clean()
        self.sync_scientific_name()
        errors = {}
        if self.first_observed_year and self.first_observed_year > date.today().year:
            errors['first_observed_year'] = 'שנת תצפית ראשונה אינה יכולה להיות בעתיד.'
        if self.last_observed_year and self.last_observed_year > date.today().year:
            errors['last_observed_year'] = 'שנת תצפית אחרונה אינה יכולה להיות בעתיד.'
        if self.first_observed_year and self.last_observed_year and self.last_observed_year < self.first_observed_year:
            errors['last_observed_year'] = 'שנת תצפית אחרונה אינה יכולה להיות לפני שנת התצפית הראשונה.'
        if self.size_from is not None and self.size_to is not None and self.size_to < self.size_from:
            errors['size_to'] = 'הגודל המקסימלי האופייני אינו יכול להיות קטן מהגודל המינימלי האופייני.'
        largest_typical = self.size_to if self.size_to is not None else self.size_from
        if self.size_max is not None and largest_typical is not None and self.size_max < largest_typical:
            errors['size_max'] = 'הגודל המקסימלי שנצפה אינו יכול להיות קטן מהגודל האופייני.'
        if errors: raise ValidationError(errors)

    def size_text(self, lang='he'):
        """The species page's size sentence, built from size_from/size_to (a typical size
        range) and size_max (the largest individual actually observed, which may exceed
        that range) -- fully resolved here in Python rather than through the seaslugs_i18n
        `t` filter, since that filter is a static string lookup and can't parametrize a
        dynamic, numeric sentence like this one. Returns '' when none of the three fields
        are set (nothing to show on the page)."""
        def fmt(value):
            if value == value.to_integral_value():
                return str(int(value))
            return str(value.normalize())
        if self.size_from is not None and self.size_to is not None:
            range_text = (f'מ- {fmt(self.size_from)}מ״מ עד {fmt(self.size_to)}מ״מ' if lang != 'en'
                          else f'from {fmt(self.size_from)}mm to {fmt(self.size_to)}mm')
        elif self.size_from is not None or self.size_to is not None:
            only = self.size_from if self.size_from is not None else self.size_to
            range_text = f'{fmt(only)}מ״מ' if lang != 'en' else f'{fmt(only)}mm'
        else:
            range_text = ''
        max_text = ''
        if self.size_max is not None:
            max_text = (f'גודל מקסימלי שנצפה {fmt(self.size_max)}מ״מ' if lang != 'en'
                       else f'maximum observed size {fmt(self.size_max)}mm')
        if not range_text and not max_text:
            return ''
        label = 'גודל: ' if lang != 'en' else 'Size: '
        if range_text and max_text:
            return f'{label}{range_text} {max_text}.'
        if range_text:
            return f'{label}{range_text}.'
        return f'{max_text[0].upper()}{max_text[1:]}.' if lang == 'en' else f'{max_text}.'


class TaxonOrder(models.Model):
    """The taxonomy table of everything above the family: orders, sub-orders and superfamilies, one
    row each. `rank` says which a row is (it follows from the two columns below, see save()):
    an ORDER row has neither sub_order nor superfamily; a SUB-ORDER row (Nudibranchia / Doridina) names
    its sub_order; a SUPERFAMILY row (Nudibranchia / Doridina / Doridoidea) names its superfamily, and its
    sub_order when it sits in one. `name` is always the order's name, the common names are the row's own
    taxon's. build_taxonomy_tables seeds/updates the order and sub-order rows from the curated
    taxon_order_reference list in the supplement JSON; it never overwrites a value the user has
    since edited by hand in admin."""
    class Rank(models.TextChoices):
        ORDER = 'order', 'סדרה'
        SUBORDER = 'suborder', 'תת-סדרה'
        SUPERFAMILY = 'superfamily', 'על-משפחה'
    name = models.CharField('סדרה', max_length=150)
    name_he = models.CharField('שם בעברית', max_length=150, blank=True)
    name_en = models.CharField('שם באנגלית', max_length=150, blank=True)
    sub_order = models.CharField('תת-סדרה', max_length=150, blank=True)
    superfamily = models.CharField('על-משפחה', max_length=150, blank=True)
    rank = models.CharField('דרגה', max_length=20, choices=Rank.choices, default=Rank.ORDER, editable=False,
        help_text='נקבעת לפי העמודות "תת-סדרה" ו"על-משפחה": ריקות - סדרה; רק תת-סדרה - תת-סדרה; על-משפחה - על-משפחה.')
    taxonomic_order = models.CharField('סדר טקסונומי', max_length=40, blank=True)
    defining_sample = models.ForeignKey('Sample', null=True, blank=True, on_delete=models.SET_NULL, related_name='+', verbose_name='דגימה מגדירה',
        help_text='הדגימה שתמונתה או סרטון היוטיוב שלה יוצגו בכותרת השורה בגלריה ובדף שלה.')
    description_he = models.TextField('תיאור בעברית', blank=True)
    description_en = models.TextField('תיאור באנגלית', blank=True)
    identification_he = models.TextField('סימני זיהוי', blank=True)
    identification_en = models.TextField('סימני זיהוי (אנגלית)', blank=True)
    sources = models.TextField('מקורות (קישור בכל שורה)', blank=True)
    link = models.URLField('קישור', blank=True)
    articles = models.ManyToManyField('Article', blank=True, related_name='orders', verbose_name='מאמרים',
        help_text='בחירה מתוך טבלת המאמרים (מאמר מועלה פעם אחת בניהול ← מאמרים).')
    class Meta:
        ordering = [models.functions.NullIf('taxonomic_order', models.Value('')).asc(nulls_last=True), 'name', 'sub_order', 'superfamily']
        verbose_name = 'סדרה / תת-סדרה / על-משפחה (טקסונומיה)'
        verbose_name_plural = 'סדרות, תתי-סדרות ועל-משפחות (טקסונומיה)'
        constraints = [models.UniqueConstraint(fields=['name', 'sub_order', 'superfamily', 'taxonomic_order'], name='unique_taxonorder_path')]
    def __str__(self):
        return ' / '.join(part for part in (self.name, self.sub_order, self.superfamily) if part)
    @staticmethod
    def rank_of(sub_order, superfamily):
        if superfamily:
            return TaxonOrder.Rank.SUPERFAMILY
        return TaxonOrder.Rank.SUBORDER if sub_order else TaxonOrder.Rank.ORDER
    def save(self, *args, **kwargs):
        self.rank = self.rank_of(self.sub_order, self.superfamily)
        if kwargs.get('update_fields') is not None and ('sub_order' in kwargs['update_fields'] or 'superfamily' in kwargs['update_fields']):
            kwargs['update_fields'] = {*kwargs['update_fields'], 'rank'}
        super().save(*args, **kwargs)
    @property
    def display_sub_order(self):
        """The sub-order the gallery and the admin filters show (blank for an order's own row)."""
        return self.sub_order
    @property
    def own_name(self):
        """The Latin name of the taxon this row stands for: its superfamily, else its sub-order, else the order."""
        return self.superfamily or self.sub_order or self.name


class TaxonFamily(models.Model):
    # Same pattern as TaxonOrder.name: name is not unique alone, so a family can have several
    # rows, one per sub_family. (name, sub_family) is the unique pair.
    order = models.ForeignKey(TaxonOrder, on_delete=models.PROTECT, null=True, blank=True, related_name='families', verbose_name='סדרה', limit_choices_to={'superfamily': ''})
    name = models.CharField('משפחה', max_length=150)
    name_he = models.CharField('שם בעברית', max_length=150, blank=True)
    name_en = models.CharField('שם באנגלית', max_length=150, blank=True)
    sub_family = models.CharField('תת-משפחה', max_length=150, blank=True)
    superfamily = models.CharField('על-משפחה', max_length=150, blank=True)
    taxonomic_order = models.CharField('סדר טקסונומי', max_length=40, blank=True)
    defining_sample = models.ForeignKey('Sample', null=True, blank=True, on_delete=models.SET_NULL, related_name='+', verbose_name='דגימה מגדירה',
        help_text='הדגימה שתמונתה או סרטון היוטיוב שלה יוצגו בכותרת המשפחה בגלריה.')
    description_he = models.TextField('תיאור בעברית', blank=True)
    description_en = models.TextField('תיאור באנגלית', blank=True)
    identification_he = models.TextField('סימני זיהוי', blank=True)
    identification_en = models.TextField('סימני זיהוי (אנגלית)', blank=True)
    sources = models.TextField('מקורות (קישור בכל שורה)', blank=True)
    link = models.URLField('קישור', blank=True)
    articles = models.ManyToManyField('Article', blank=True, related_name='families', verbose_name='מאמרים',
        help_text='בחירה מתוך טבלת המאמרים (מאמר מועלה פעם אחת בניהול ← מאמרים).')
    class Meta:
        ordering = [models.functions.NullIf('taxonomic_order', models.Value('')).asc(nulls_last=True), 'name', 'sub_family']
        verbose_name = 'משפחה (טקסונומיה)'
        verbose_name_plural = 'משפחות (טקסונומיה)'
        constraints = [models.UniqueConstraint(fields=['name', 'sub_family'], name='unique_taxonfamily_name_sub_family')]
    def __str__(self): return f'{self.name} ({self.sub_family})' if self.sub_family else self.name


IDENTIFICATION_FILE_EXTENSIONS = ['pdf', 'jpg', 'jpeg', 'png', 'webp', 'gif']
IDENTIFICATION_IMAGE_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp', 'gif'}
IDENTIFICATION_FILE_MAX_BYTES = 20 * 1024 * 1024


def validate_identification_file_size(value):
    # Also runs against an already-stored file when a genus is re-saved; if that file is
    # missing from disk (e.g. after a database replace) the check must not break the save.
    try:
        size = value.size
    except (OSError, ValueError):
        return
    if size > IDENTIFICATION_FILE_MAX_BYTES:
        raise ValidationError('קובץ הזיהוי גדול מדי (עד 20MB).')


class TaxonGenus(models.Model):
    family = models.ForeignKey(TaxonFamily, on_delete=models.PROTECT, null=True, blank=True, related_name='genera', verbose_name='משפחה')
    name = models.CharField('סוג', max_length=150, unique=True)
    name_he = models.CharField('שם בעברית', max_length=150, blank=True)
    name_en = models.CharField('שם באנגלית', max_length=150, blank=True)
    taxonomic_order = models.CharField('סדר טקסונומי', max_length=40, blank=True)
    defining_sample = models.ForeignKey('Sample', null=True, blank=True, on_delete=models.SET_NULL, related_name='+', verbose_name='דגימה מגדירה',
        help_text='הדגימה שתמונתה או סרטון היוטיוב שלה יוצגו בכותרת הסוג ובאוסף המינים שלו בגלריה.')
    description_he = models.TextField('תיאור בעברית', blank=True)
    description_en = models.TextField('תיאור באנגלית', blank=True)
    identification_he = models.TextField('סימני זיהוי', blank=True)
    identification_en = models.TextField('סימני זיהוי (אנגלית)', blank=True)
    sources = models.TextField('מקורות (קישור בכל שורה)', blank=True)
    link = models.URLField('קישור', blank=True)
    articles = models.ManyToManyField('Article', blank=True, related_name='genera', verbose_name='מאמרים',
        help_text='בחירה מתוך טבלת המאמרים (מאמר מועלה פעם אחת בניהול ← מאמרים).')
    # The scientific identification file of the genus -- a diagram, plate of photos or key for telling
    # its species apart: a PDF or an image (see IDENTIFICATION_FILE_EXTENSIONS) -- in Hebrew and in
    # English. Each language's page shows its own file, or the other one when it has none. A PDF is
    # shown as a preview of one chosen page (made automatically, article_thumbs.py) and opens at that page.
    identification_file = models.FileField('קובץ זיהוי בעברית (PDF או תמונה)', upload_to='identification/genera/', blank=True,
        validators=[FileExtensionValidator(IDENTIFICATION_FILE_EXTENSIONS), validate_identification_file_size],
        help_text='תרשים, לוח תמונות או מפתח לזיהוי המינים בסוג: PDF או תמונה (JPG, PNG, WebP, GIF), עד 20MB.')
    identification_page = models.PositiveSmallIntegerField('עמוד לתצוגה מקדימה (עברית)', default=1, validators=[MinValueValidator(1)],
        help_text='העמוד ב-PDF שמוצג בריבוע התצוגה המקדימה ושבו הקובץ נפתח.')
    identification_file_en = models.FileField('קובץ זיהוי באנגלית (PDF או תמונה)', upload_to='identification/genera/', blank=True,
        validators=[FileExtensionValidator(IDENTIFICATION_FILE_EXTENSIONS), validate_identification_file_size],
        help_text='מוצג באתר באנגלית (בלעדיו מוצג שם הקובץ העברי), עד 20MB.')
    identification_page_en = models.PositiveSmallIntegerField('עמוד לתצוגה מקדימה (אנגלית)', default=1, validators=[MinValueValidator(1)],
        help_text='העמוד ב-PDF האנגלי שמוצג בריבוע התצוגה המקדימה ושבו הקובץ נפתח.')
    identification_thumb = models.FileField('תצוגה מקדימה של קובץ הזיהוי (עברית)', upload_to='identification/thumbs/', blank=True, editable=False)
    identification_thumb_en = models.FileField('תצוגה מקדימה של קובץ הזיהוי (אנגלית)', upload_to='identification/thumbs/', blank=True, editable=False)
    identification_caption = models.CharField('כיתוב לקובץ הזיהוי', max_length=300, blank=True)
    identification_caption_en = models.CharField('כיתוב לקובץ הזיהוי (אנגלית)', max_length=300, blank=True)
    identification_source = models.CharField('מקור קובץ הזיהוי', max_length=300, blank=True,
        help_text='למשל: שם המחבר, הספר או המאמר שממנו נלקח התרשים.')
    class Meta:
        ordering = [models.functions.NullIf('taxonomic_order', models.Value('')).asc(nulls_last=True), 'name']
        verbose_name = 'סוג (טקסונומיה)'
        verbose_name_plural = 'סוגים (טקסונומיה)'
    def __str__(self): return self.name
    @property
    def identification_is_image(self):
        return self.identification_is_image_in('he')
    # --- the identification file in one language ('he' / 'en') ---
    IDENTIFICATION_SUFFIX = {'he': '', 'en': '_en'}
    def identification_file_in(self, code):
        return getattr(self, 'identification_file' + self.IDENTIFICATION_SUFFIX[code])
    def identification_page_in(self, code):
        return getattr(self, 'identification_page' + self.IDENTIFICATION_SUFFIX[code]) or 1
    def identification_is_image_in(self, code):
        file = self.identification_file_in(code)
        return bool(file) and file.name.rsplit('.', 1)[-1].lower() in IDENTIFICATION_IMAGE_EXTENSIONS
    def identification_code(self, lang):
        """The language of the file the page in `lang` shows: its own, else the other one; '' when there is none."""
        order = ('en', 'he') if lang == 'en' else ('he', 'en')
        return next((code for code in order if self.identification_file_in(code)), '')
    def identification_url(self, code):
        from django.urls import reverse
        return reverse('genus-identification', args=[self.name]) if code == 'he' else reverse('genus-identification-lang', args=[self.name, code])
    def identification_preview_url(self, code):
        from django.urls import reverse
        return reverse('genus-identification-preview', args=[self.name, code])
    def identification_open_url(self, code):
        """The file's address; a PDF opens at the preview page."""
        url, page = self.identification_url(code), self.identification_page_in(code)
        return url if self.identification_is_image_in(code) or page <= 1 else f'{url}#page={page}'
    def save(self, *args, **kwargs):
        # A replaced/removed file or a different preview page drops the old preview (its file is deleted
        # by _delete_replaced_files); a new one is made right after the save.
        previous = TaxonGenus.objects.filter(pk=self.pk).first() if self.pk else None
        dropped = []
        for code, suffix in self.IDENTIFICATION_SUFFIX.items():
            thumb = 'identification_thumb' + suffix
            if getattr(self, thumb) and (previous is None
                    or previous.identification_file_in(code).name != self.identification_file_in(code).name
                    or previous.identification_page_in(code) != self.identification_page_in(code)):
                setattr(self, thumb, '')
                dropped.append(thumb)
        if dropped and kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = list(kwargs['update_fields']) + dropped
        super().save(*args, **kwargs)
        from .article_thumbs import ensure_identification_thumbnail
        for code, suffix in self.IDENTIFICATION_SUFFIX.items():
            if self.identification_file_in(code) and not getattr(self, 'identification_thumb' + suffix):
                ensure_identification_thumbnail(self, code)
    @staticmethod
    def pick_defining_sample(name):
        """The genus-kind sample that represents a genus by this exact name: the NEWEST published,
        non-deleted one that has a photo or a video (a purpose-built genus observation the
        manager saved last is the one that should show)."""
        candidates = list(Sample.objects.filter(
            kind=Sample.Kind.GENUS, genus=name, status=Sample.Status.PUBLISHED, deleted_at__isnull=True,
        ).order_by('-created_at', '-pk'))
        candidates = [c for c in candidates if c.image or c.video_url]
        return candidates[0] if candidates else None


def taxon_kind_defining_sample(kind, name):
    """The FAMILY- or ORDER-kind sample that represents the taxon of this name: the NEWEST
    published, non-deleted one that has a photo or a video -- the same rule as
    TaxonGenus.pick_defining_sample."""
    field = 'family' if kind == Sample.Kind.FAMILY else 'order'
    candidates = [c for c in Sample.objects.filter(
        kind=kind, **{field: name}, status=Sample.Status.PUBLISHED, deleted_at__isnull=True,
    ).order_by('-created_at', '-pk') if c.image or c.video_url]
    return candidates[0] if candidates else None


class SiteImage(models.Model):
    key = models.SlugField('מזהה', max_length=50, unique=True)
    image = models.ImageField('תמונה', upload_to='site/')
    updated_at = models.DateTimeField('עודכן', auto_now=True)
    class Meta:
        verbose_name = 'תמונת אתר'; verbose_name_plural = 'תמונות אתר'
    def __str__(self): return self.key


class HomeText(models.Model):
    """A home-page text edited on the edit screen (views.home_text_edit): one row per section and language,
    replacing the default wording of observations/home_defaults.py. No row = the default."""
    key = models.CharField('מזהה', max_length=40)
    lang = models.CharField('שפה', max_length=2)
    content = models.TextField('תוכן')
    updated_at = models.DateTimeField('עודכן', auto_now=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['key', 'lang'], name='unique_home_text')]
        verbose_name = 'טקסט בדף הבית'; verbose_name_plural = 'טקסטים בדף הבית'
    def __str__(self): return f'{self.key} ({self.lang})'


PHONE_VALIDATOR = RegexValidator(r'^[0-9+\-()\s]{5,30}$', 'מספר טלפון לא תקין.')


class Profile(models.Model):
    """The Hebrew name (first/last) lives on the built-in User model itself
    (user.first_name / user.last_name) -- these are only the English counterparts,
    since not every user has (or needs) an English name on file. See
    given_name_for/full_name_for below for how the two languages combine for display."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    first_name_en = models.CharField('שם פרטי באנגלית', max_length=150, blank=True)
    last_name_en = models.CharField('שם משפחה באנגלית', max_length=150, blank=True)
    phone = models.CharField('טלפון', max_length=30, blank=True, validators=[PHONE_VALIDATOR])
    macro_diver = models.BooleanField('מעוניין במציאת שותפים לצלילת מאקרו', default=False)
    visible_to_members = models.BooleanField('הצגת הפרופיל למשתמשים רשומים', default=False)
    regions = models.ManyToManyField(Region, blank=True, verbose_name='אזורי צלילה')
    countries = models.ManyToManyField(Country, blank=True, verbose_name='מדינות צלילה')
    bio = models.TextField('על עצמי (עברית)', blank=True, max_length=1500)
    bio_en = models.TextField('על עצמי (אנגלית)', blank=True, max_length=1500)
    # The observations forum (forum.py, notifications.notify_forum_message): an email when a new comment arrives in a
    # discussion of one of my observations or one I wrote in. Off until the member ticks it on the profile page.
    forum_email = models.BooleanField('שליחת מייל כשמגיעה תגובה חדשה בפורום', default=False,
        help_text='על התצפיות שלך ובדיונים שכתבת בהם.')
    # A temporary password a manager gave: the member must choose their own at the next login
    # (middleware.PasswordChangeRequiredMiddleware). Set per environment (passwords never travel).
    must_change_password = models.BooleanField('יש להחליף סיסמה בכניסה הבאה', default=False,
        help_text='סיסמה זמנית שמנהל קבע: בכניסה הבאה המשתמש יתבקש לבחור סיסמה משלו לפני שימשיך באתר.')
    trip_code = models.CharField('אות הצלם בסימון מסעות', max_length=4, blank=True,
        help_text='האות שמופיעה בתחילת סימון מסע של הצלם. ריק = בלי אות (בעל האתר).')
    class Meta: verbose_name = 'פרופיל'; verbose_name_plural = 'פרופילים'
    def __str__(self): return self.user.get_full_name() or self.user.username


def given_name_for(user, lang):
    """The name to greet someone by (first name only): the Hebrew first name on
    their account in Hebrew mode, their profile's English first name in English
    mode -- each mode falling back to whichever language is actually set, since
    a user is not required to have both."""
    profile = getattr(user, 'profile', None)
    he_first = (user.first_name or '').strip()
    en_first = (profile.first_name_en.strip() if profile and profile.first_name_en else '')
    return (en_first or he_first) if lang == 'en' else (he_first or en_first)


def full_name_for(user, lang):
    """The full name to credit someone by (e.g. a photographer credit): same
    language preference and fallback as given_name_for, but first+last together."""
    profile = getattr(user, 'profile', None)
    he_full = user.get_full_name().strip()
    en_full = ''
    if profile:
        en_full = f'{profile.first_name_en} {profile.last_name_en}'.strip()
    return (en_full or he_full) if lang == 'en' else (he_full or en_full)


class DiveTrip(models.Model):
    class Kind(models.TextChoices):
        DIVE = 'dive', 'מסע צלילה'
        THEMATIC = 'thematic', 'אוסף נושאי'
    code = models.CharField('קוד מסע', max_length=40, unique=True, default=uuid.uuid4)
    kind = models.CharField('סוג המסע', max_length=20, choices=Kind.choices, default=Kind.DIVE,
        help_text='מסע צלילה רגיל, לעומת אוסף נושאי של מינים (למשל מינים מהגרים לספסיאניים) שאינו בהכרח צלילה בודדת.')
    title = models.CharField('שם המסע', max_length=400)
    source_sort = models.CharField('מיון במקור', max_length=100, blank=True)
    year = models.PositiveSmallIntegerField('שנה', null=True, blank=True, validators=[MinValueValidator(1900)])
    month = models.PositiveSmallIntegerField('חודש', null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(12)])
    start_day = models.PositiveSmallIntegerField('יום התחלה', null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(31)])
    duration_days = models.PositiveSmallIntegerField('מספר ימים', null=True, blank=True, validators=[MinValueValidator(1)])
    country_name = models.CharField('מדינה כפי שנרשמה במקור', max_length=180, blank=True)
    region_name = models.CharField('אזור כפי שנרשם במקור', max_length=180, blank=True)
    sea_name = models.CharField('ים כפי שנרשם במקור', max_length=180, blank=True)
    country = models.ForeignKey(Country, null=True, blank=True, on_delete=models.PROTECT, verbose_name='מדינה', related_name='dive_trips')
    region = models.ForeignKey(Region, null=True, blank=True, on_delete=models.PROTECT, verbose_name='אזור', related_name='dive_trips')
    reserve = models.CharField('שמורה / אתר (טקסט חופשי)', max_length=180, blank=True)
    # Reuses the existing Site table (already has the full country/region/sea hierarchy)
    # instead of a separate Reserve lookup table. The admin's cascading filter only lets you
    # pick a site that belongs to the trip's own region -- see divetrip_admin.js.
    site = models.ForeignKey(Site, null=True, blank=True, on_delete=models.PROTECT, verbose_name='שמורה / אתר', related_name='dive_trips')
    species_count = models.PositiveIntegerField('מספר מינים שנצפו במסע', null=True, blank=True, help_text='מספר מדווח לכל המסע; אינו מספר הסרטונים באתר. השאר ריק אם אינו ידוע.')
    source_metadata = models.JSONField(default=dict, blank=True)
    description_he = models.TextField('תיאור בעברית', blank=True)
    description_en = models.TextField('תיאור באנגלית', blank=True)
    link = models.URLField('קישור', blank=True)
    articles = models.ManyToManyField('Article', blank=True, related_name='trips', verbose_name='מאמרים',
        help_text='בחירה מתוך טבלת המאמרים (מאמר מועלה פעם אחת בניהול ← מאמרים).')
    # The Mac folder holding this trip's videos as uploaded to YouTube (see local_videos.py).
    # A series of small trips (or samplings) documented separately and summed up at the end -- often with one video of
    # the species from all of them -- points at its summary trip. One level only: a summary trip has no summary trip of
    # its own, and a trip that has one cannot be a summary. The summary trip's species are its own observations plus
    # those of all its trips (trip_family).
    summary_trip = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='sub_trips',
        verbose_name='מסע מסכם', help_text='המסע שמסכם סדרת מסעות שזה אחד מהם. אפשר לבחור רק מסע שאין לו מסע מסכם בעצמו.')
    # The spotter who found the animals on this trip (spotters.py): credited on every observation of the trip that does
    # not name a spotter of its own (Sample.credited_spotter).
    spotter = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='spotted_trips',
        verbose_name='ספוטר', help_text='רשות. מקבל קרדיט בכל תצפיות המסע שלא צוין בהן ספוטר אחר.')
    local_video_folder = models.CharField('תיקיית הסרטונים במק', max_length=500, blank=True, validators=[validate_local_video_folder],
        help_text='נתיב מלא לתיקייה במק שבה שמורים הסרטונים של המסע כפי שהועלו ל-YouTube, למשל /Users/boazliebes/Movies/Anilao 2025. '
                  'משמש לצפייה בסרטונים ללא אינטרנט.')

    class Meta:
        db_table = 'dive_trips'
        ordering = ['-year', '-month', 'title']
        verbose_name = 'מסע צלילה'
        verbose_name_plural = 'מסעות צלילה'

    def __str__(self): return f'{self.title} [{self.code}]'

    def trip_family(self):
        """This trip and the trips it sums up (summary_trip) -- whose observations count as its own."""
        return [self, *self.sub_trips.all()] if self.pk else [self]

    def series_end_date(self):
        """The last day of this trip or of any trip it sums up."""
        ends = [t.end_date() for t in self.trip_family()]
        ends = [e for e in ends if e]
        return max(ends) if ends else None

    @property
    def display_species_count(self):
        """Number of distinct species actually visible on the public site when this trip's
        collection is opened (published, non-deleted, real samples only). Always computed
        live from the gallery data -- the self-reported species_count field above is kept
        only as a reference value from the source spreadsheet and is never shown on the site."""
        return Sample.objects.filter(
            trip__in=self.trip_family(), kind='species', status='published', deleted_at__isnull=True, species__isnull=False,
            species_other='', site_other='',
        ).order_by().values('species_id').distinct().count()

    # A trip has no sea of its own: the sea is its region's sea (Region.sea is the single
    # source of truth). A trip without a region (e.g. a thematic collection not tied to one
    # place) is simply in no sea.
    @property
    def sea(self):
        return self.region.sea if self.region_id else None

    @property
    def sea_id(self):
        return self.region.sea_id if self.region_id else None

    def start_date(self):
        """The trip's first day as far as it is known (the 1st of its month / of January), None without a year."""
        if not self.year: return None
        try: return date(self.year, self.month or 1, self.start_day or 1)
        except ValueError: return None

    def end_date(self):
        """The trip's last day as far as it is known: start day + duration, else the end of its month / year."""
        if not self.year: return None
        if self.month and self.start_day:
            start = self.start_date()
            return start + timedelta(days=(self.duration_days or 1) - 1) if start else None
        if self.month: return date(self.year, self.month, calendar.monthrange(self.year, self.month)[1])
        return date(self.year, 12, 31)

    def clean(self):
        # A trip may lie in the future: it is then being planned (Sample.Kind.PLANNED). Observations with media
        # cannot be added to it before it starts (Sample.clean).
        super().clean()
        if self.summary_trip_id:
            if self.pk and self.summary_trip_id == self.pk:
                raise ValidationError({'summary_trip': 'מסע אינו יכול לסכם את עצמו.'})
            if self.summary_trip.summary_trip_id:
                raise ValidationError({'summary_trip': 'המסע שנבחר שייך בעצמו למסע מסכם. יש לבחור מסע שאין לו מסע מסכם.'})
            if self.pk and self.sub_trips.exists():
                raise ValidationError({'summary_trip': 'המסע הזה הוא מסע מסכם של מסעות אחרים, ולכן אין לו מסע מסכם משלו.'})
        if self.start_day:
            if not self.year or not self.month: raise ValidationError({'start_day':'יום התחלה מחייב שנה וחודש.'})
            try: date(self.year, self.month, self.start_day)
            except ValueError: raise ValidationError({'start_day':'תאריך התחלה לא תקין.'})


# The non-real "trips" that hold every order / family / genus observation (photos for a taxon
# page, not a dive): a taxon-level observation always belongs to the one of its kind (see
# Sample.save), which also names its image file -- genera-<genus>.jpg, families-<family>.jpg,
# orders-<order>.jpg (Sample.canonical_image_name: trip code + name).
TAXON_LIBRARY_TRIPS = {
    'genus': ('Genera', 'ספריית זיהוי לפי סוג', 'Identification library by genus'),
    'family': ('Families', 'ספריית זיהוי לפי משפחה', 'Identification library by family'),
    'order': ('Orders', 'ספריית זיהוי לפי סדרה', 'Identification library by order'),
}


# not real dives: kept out of the trip lists, the trip pickers and the trips pages
LIBRARY_TRIP_CODES = tuple(code for code, _, _ in TAXON_LIBRARY_TRIPS.values())


def taxon_library_trip(kind):
    """The library trip of a taxon-level kind ('genus' / 'family' / 'order'), created when missing."""
    code, title, _ = TAXON_LIBRARY_TRIPS[kind]
    trip, _ = DiveTrip.objects.get_or_create(code=code, defaults={'title': title, 'kind': DiveTrip.Kind.THEMATIC})
    return trip


class SampleKind(Named):
    """Bilingual reference table describing the values Sample.kind can hold. Sample.kind stays
    a plain CharField (not a real FK here) on purpose: it is compared to plain strings and the
    Kind.* constants in ~25 places across views/forms/admin/management commands/tests and the
    public gallery API, so converting it to a ForeignKey would touch all of those. This table
    exists to give each kind an admin-editable, bilingual label."""
    code = models.SlugField('קוד', max_length=20, unique=True)
    class Meta(Named.Meta):
        verbose_name = 'סוג דגימה'
        verbose_name_plural = 'סוגי דגימה'


class CodedReference(Named):
    """Reference table of short abbreviations used on samples: `code` is the abbreviation as
    shown after/within the name ("cf.", "juv."), `name`/`name_en` explain it. Admin-editable, so
    new values are added there."""
    code = models.CharField('קיצור', max_length=8, unique=True)
    class Meta(Named.Meta):
        abstract = True
        ordering = ['code']
    def __str__(self): return f'{self.code} — {self.name}' if self.name else self.code


class IdentificationQualifier(CodedReference):
    """Open-nomenclature qualifiers for an observation's identification: cf. ("compare with"),
    aff. ("close to")... shown between the genus and the species. See Sample.identification_qualifier."""
    class Meta(CodedReference.Meta):
        verbose_name = 'סימון זהות לא ודאית'
        verbose_name_plural = 'סימוני זהות לא ודאית (cf., aff.)'


class LifeStage(CodedReference):
    """Life stage of the observed animal: juv. (juvenile)... shown after the name. See Sample.life_stage."""
    class Meta(CodedReference.Meta):
        verbose_name = 'שלב חיים'
        verbose_name_plural = 'שלבי חיים (juv.)'


# English fallback labels for Sample.Kind, used both to seed/refresh SampleKind (the
# admin-editable bilingual reference table -- see build_taxonomy_tables) and, in views.py,
# as a fallback for the observations listing's English mode when that table is empty
# (e.g. a fresh install that hasn't run the management command yet).
KIND_EN_NAMES = {
    'species': 'Species',
    'collection': 'Collection (dive trip)',
    'genus': 'Genus',
    'family': 'Family',
    'order': 'Order',
    'planned': 'Dive trip planning',
}



class Sample(models.Model):
    class Kind(models.TextChoices):
        SPECIES = 'species', 'מין יחיד'
        COLLECTION = 'collection', 'אוסף מינים / מסע צלילה'
        GENUS = 'genus', 'סוג'
        FAMILY = 'family', 'משפחה'
        ORDER = 'order', 'סדרה'
        # A dive trip being planned (planned_trips.py): a trip with a future date, no media, shown only in the forum
        # and on the dive trips page; it closes when its date has passed and can be turned into a COLLECTION.
        PLANNED = 'planned', 'תכנון מסע צלילות'
    kind = models.CharField('סוג הסרטון', max_length=20, choices=Kind.choices, default=Kind.SPECIES)
    # Required for every kind except an order/family/genus observation (see clean()): those describe a
    # taxon, not a dive, and may have no trip.
    trip = models.ForeignKey(DiveTrip, verbose_name='מסע צלילה', on_delete=models.PROTECT, related_name='samples', null=True, blank=True)
    title = models.CharField('כותרת הגלריה', max_length=240, blank=True)
    title_en = models.CharField('כותרת הגלריה באנגלית', max_length=240, blank=True,
        help_text='מוצגת כשהאתר באנגלית; כשהשדה ריק מוצגת במקומה כותרת באנגלית שנבנית מהמקום ומהתאריך של המסע.')
    gallery_order = models.PositiveIntegerField(default=0)
    source_metadata = models.JSONField(default=dict, blank=True)

    class Status(models.TextChoices):
        PENDING = 'pending', 'ממתינה לאישור'
        PUBLISHED = 'published', 'מפורסמת'
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='observations', verbose_name='יוצר')
    # Who found the animal, when it is not the trip's spotter (or the trip names none) -- see credited_spotter.
    spotter = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='spotted_observations',
        verbose_name='ספוטר', help_text='רשות. כשהשדה ריק מוצג הספוטר של מסע הצלילה, אם צוין בו. מי שצילם מצא בעצמו? בחרו את הצלם, ואז לא יוצג ספוטר.')
    # The observation's taxonomic identification, one field per level. Which of them apply
    # depends on `kind` (see Sample.sync_taxonomy): an ORDER sample has only an order, a FAMILY
    # sample an order+family, a GENUS sample also a genus, a SPECIES sample all four. Higher
    # levels always agree with the lower ones (a genus fixes its family, a family its order).
    # Names are stored as text -- like Species.order/family/genus -- because order and family
    # names are not unique in the taxonomy tables (sub-orders / sub-families).
    order = models.CharField('סדרה', max_length=150, blank=True)
    family = models.CharField('משפחה', max_length=150, blank=True)
    genus = models.CharField('סוג', max_length=150, blank=True)
    species = models.ForeignKey(Species, null=True, blank=True, on_delete=models.PROTECT, verbose_name='מין')
    # Open-nomenclature qualifier shown between genus and species ("Genus cf. species") and a
    # life-stage note shown after the name ("Genus species juv.") -- facts about THIS
    # observation, so they live on the sample rather than on the catalog species. Both hold the
    # abbreviation (the `code`) of a row of the admin-editable reference tables
    # IdentificationQualifier / LifeStage -- new values are added there -- and are checked
    # against them (Sample.sync_taxonomy). Plain strings rather than ForeignKeys for the same
    # reason as Sample.kind (see SampleKind).
    identification_qualifier = models.CharField('סימון זהות לא ודאית', max_length=8, blank=True)
    life_stage = models.CharField('שלב חיים', max_length=8, blank=True)
    # A remark on this one observation (e.g. why its identification is uncertain), shown with it on the
    # species page. Written by a manager; scientific names in it are set in italics on the page.
    note_he = models.TextField('הערה לתצפית (עברית)', blank=True,
        help_text='מוצגת ליד התצפית בעמוד המין. שמות מדעיים מוצגים בנטוי אוטומטית.')
    note_en = models.TextField('הערה לתצפית (אנגלית)', blank=True)
    site = models.ForeignKey(Site, null=True, blank=True, on_delete=models.PROTECT, verbose_name='אתר צלילה')
    # Only for a SPECIES-kind sample whose species is not (yet) in the species table.
    species_other = models.CharField('מין אחר', max_length=200, blank=True)
    # A genuinely distinct, undescribed species is sometimes only recorded as "Genus sp."
    # in the species catalog (Species), with no way to tell two visibly distinct "sp."
    # forms of one genus apart there. When the photographer has found two (or more) such
    # forms, they mark this observation with a letter (A, B, C...) so it isn't folded
    # together with the other form's observations in the gallery (SpeciesArea is keyed by
    # species+country+sea+this field -- see SpeciesArea.undetermined_variant) -- entered
    # per-observation, not on the catalog itself, since the letters are only meaningful as
    # the photographer's own bookkeeping, not a real taxonomic split of the species (see
    # split_undetermined_variant for how it's recognised from typed/filename text).
    undetermined_variant = models.CharField('סימון מין לא מזוהה (sp.) — א׳/ב׳/A/B וכו׳', max_length=10, blank=True,
        help_text='כשיש כמה מינים שונים מאותו סוג שכולם רשומים כ"sp." ברשימת המינים הרשמית, אפשר לסמן כאן אות '
                   '(A, B, C…) כדי שהאתר לא יאחד את התצפית הזו עם תצפיות של הצורה האחרת מאותו סוג בגלריה.')
    site_other = models.CharField('אתר צלילה אחר', max_length=200, blank=True)
    day = models.PositiveSmallIntegerField('יום', null=True, blank=True, validators=[MinValueValidator(1),MaxValueValidator(31)])
    depth = models.DecimalField('עומק במטרים', max_digits=6, decimal_places=1, null=True, blank=True, validators=[MinValueValidator(0)])
    transfer_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    video_url = models.URLField('קישור YouTube', blank=True, validators=[youtube_id])
    # An optional English version of the same video (English titles / narration): the English view shows it in place of
    # video_url wherever the observation's video plays (video_url_for); the Hebrew view keeps video_url.
    video_url_en = models.URLField('קישור YouTube לגרסה האנגלית (רשות)', blank=True, validators=[youtube_id],
        help_text='גרסה של אותו סרטון עם כיתוב או קריינות באנגלית. בתצוגה האנגלית של האתר יוצג הסרטון הזה במקום הקישור הרגיל; בתצוגה העברית — הקישור הרגיל.')
    # The file name of this observation's video inside its trip's local_video_folder (see local_videos.py).
    local_video_file = models.CharField('שם קובץ הסרטון במק', max_length=255, blank=True, validators=[validate_local_video_file],
        help_text='שם הקובץ בלבד (למשל Phyllidia ocellata.mp4), בתוך תיקיית הסרטונים של מסע הצלילה.')
    # The same file's copy in the shared Google Drive folder (copy_to_drive / fill_drive_video_ids): plays on the live site.
    drive_video_id = models.CharField('מזהה הסרטון ב-Google Drive', max_length=100, blank=True, validators=[validate_drive_video_id],
        help_text='מזהה הקובץ בתיקיית Videos המשותפת ב-Google Drive. מתמלא אוטומטית (fill_drive_video_ids).')
    image = models.ImageField('תמונה חלופית (רשות)', upload_to='observations/', blank=True)
    # "תמונה קיימת בגלריה": this observation shows the image of ANOTHER observation (the file's
    # one owner) instead of a file of its own. Each stored photo has exactly one owner -- the
    # sample whose own image it is (gallery_source empty); every other sample showing it points
    # at that owner here. image/image_hash are then kept as a mirror of the owner's (see clean()
    # and save()), so everything that displays sample.image keeps working unchanged. Only one of
    # the two is ever set by hand: an uploaded alternate image, or a gallery image.
    gallery_source = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='gallery_references',
        verbose_name='תמונה קיימת בגלריה', help_text='התצפית מציגה את התמונה של תצפית אחרת, בלי להעתיק את הקובץ.')
    # SHA-256 of the image's bytes (recomputed in clean() whenever an image is present) -- lets
    # clean() detect "this exact photo/video was already entered as a different sample" without
    # caring what storage path/filename it ended up under (uploads that don't go through the
    # content-hash-named storage convention used elsewhere, e.g. a plain admin upload, still get
    # caught).
    image_hash = models.CharField(max_length=64, blank=True, default='', editable=False, db_index=True)
    status = models.CharField('מצב פרסום', choices=Status.choices, default=Status.PENDING, max_length=20)
    # Ratings and views of the observation's photo and video (ratings.py). Kept up to date by ratings.py with
    # queryset.update() -- never through save(), so they never touch updated_at, the activity log or a transfer
    # preview. Per environment: the live site's and the Mac's are separate and never transfer (not in
    # table_transfer.TABLES). The photographer's own stars (the owner rating his observation) are kept apart from
    # the audience's; the audience rating is a Bayesian average of MediaRating rows (ratings.bayesian).
    photographer_image_rating = models.PositiveSmallIntegerField('דירוג הצלם לתמונה', null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)])
    photographer_video_rating = models.PositiveSmallIntegerField('דירוג הצלם לסרטון', null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)])
    audience_image_rating = models.FloatField('דירוג הקהל לתמונה (ממוצע משוקלל)', null=True, blank=True)
    audience_video_rating = models.FloatField('דירוג הקהל לסרטון (ממוצע משוקלל)', null=True, blank=True)
    image_views = models.PositiveIntegerField('מספר צפיות בתמונה', default=0)
    video_views = models.PositiveIntegerField('מספר צפיות בסרטון', default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    source_id = models.CharField('מזהה מקור לייבוא', max_length=200, blank=True)
    class Meta:
        ordering = ['-created_at']
        db_table = 'samples'
        verbose_name = 'דגימה / תצפית'; verbose_name_plural = 'Samples — דגימות ותצפיות'
    def __str__(self): return f'{self.taxon_name} · {self.trip.year if self.trip_id and self.trip.year else ""}'
    def gallery_title(self, lang='he'):
        """The gallery title in this language -- or, when only the other language's one is filled in,
        that one ('' when neither is)."""
        first, second = (self.title_en, self.title) if lang == 'en' else (self.title, self.title_en)
        return (first or '').strip() or (second or '').strip()
    @property
    def taxon_name(self):
        """The name that identifies this observation, taken from the field that matches its
        kind: the title of a collection, the order / family / genus of a taxon-level sample, the
        species (or the not-yet-catalogued 'other' species) of a species sample. This is also
        the identifying part of the image's file name."""
        if self.kind in (self.Kind.COLLECTION, self.Kind.PLANNED): return self.title
        if self.kind == self.Kind.ORDER: return self.order
        if self.kind == self.Kind.FAMILY: return self.family
        if self.kind == self.Kind.GENUS: return self.genus
        return str(self.species) if self.species_id else self.species_other
    def taxon_parts(self, lang='he'):
        """(name, author, life stage) -- the three pieces taxon_full_name joins; the author is
        only ever non-empty for a catalogued species (for an undescribed "sp." one: the source of its
        number, Species.author_text)."""
        if self.kind == self.Kind.SPECIES and self.species_id:
            sp = self.species
            if self.identification_qualifier and sp.genus and sp.species:
                name = f'{sp.genus} {self.identification_qualifier} {sp.species}'
            else:
                name = sp.scientific_name
            return name, sp.author_text(lang), self.life_stage
        return self.taxon_name, '', self.life_stage if self.kind not in (self.Kind.COLLECTION, self.Kind.PLANNED) else ''
    def _taxon_text(self, with_author):
        name, author, stage = self.taxon_parts()
        return ' '.join(p for p in (name, author if with_author else '', stage) if p)
    @property
    def taxon_full_name(self):
        """Read-only full name for display: genus, the open-nomenclature qualifier, the epithet,
        the author and the life stage -- e.g. "Chromodoris cf. strigata Rudman, 1982 juv.".
        Taxon-level samples show just their taxon name."""
        return self._taxon_text(True)
    @property
    def taxon_label(self):
        """taxon_full_name without the author -- the heading used in lists."""
        return self._taxon_text(False)
    @property
    def photographer_name(self):
        """The photographer of an observation is always its creator (owner) -- a trip has no
        photographer of its own. Photos by someone else are uploaded under that person's own
        account (a guest photographer is simply an inactive user) on a separate trip."""
        return full_name_for(self.owner, 'he') or 'שם הצלם לא צוין'
    def photographer_display_name(self, lang='he', registered_users=None):
        """Language-aware version of photographer_name (see seaslugs_i18n.photographer_name,
        the template filter that calls this): the owner's full name in the page's language,
        preferring the Profile's English name in English mode -- the same way the nav greeting
        does (see full_name_for). `registered_users` is accepted only so older callers keep
        working."""
        return full_name_for(self.owner, lang) or 'שם הצלם לא צוין'
    @property
    def credited_spotter(self):
        """The spotter credited beside the photographer: the observation's own, else its trip's, else None. Never the
        photographer himself -- naming him as the spotter says he found the animal on his own (spotters.py)."""
        source = self if self.spotter_id else self.trip if self.trip_id else None
        if source is None or not source.spotter_id or source.spotter_id == self.owner_id: return None
        return source.spotter
    def video_url_for(self, lang):
        """The observation's YouTube link in `lang`: the English version in the English view when there is one."""
        return self.video_url_en if lang == 'en' and self.video_url and self.video_url_en else self.video_url
    def show_language_video(self, lang):
        """For a page in `lang`: this object's video_url becomes the link of that language (in memory only -- the page
        renders it; never saved), so every place on the page that plays or links the video uses the right version."""
        self.video_url = self.video_url_for(lang)
        return self
    @property
    def thumbnail(self):
        return self.image.url if self.image else (f'https://i.ytimg.com/vi/{youtube_id(self.video_url)}/hqdefault.jpg' if self.video_url else '')
    def canonical_image_name(self, extra_used_names=()):
        """Human-meaningful, cross-environment-stable storage filename for this sample's
        image: the trip's own code (an admin-managed, human-chosen string -- see
        DiveTrip.code -- kept in sync between environments by table-transfer) plus an
        identifying part that depends on kind -- the species' genus+species binomial for
        an ordinary SPECIES-kind sample, the gallery title for a COLLECTION-kind one, and
        the free-text species_other identification for every other kind (GENUS/FAMILY/
        ORDER). Unlike an upload-time random UUID or a hash of the image's own bytes, this
        stays legible when browsing the media folder directly, and -- because every part
        of it is itself kept in sync across environments -- resolves to the very same name
        in both environments once the sample itself has been transferred, which is also
        what lets the image-manager's environment comparison work by filename alone.

        extra_used_names: names already claimed by other rows in the same in-progress
        batch (not yet saved, so a plain database query wouldn't see them) -- passed by
        image_manager.py's bulk upload action to keep two new samples in one batch from
        being assigned the same name."""
        if self.kind == self.Kind.SPECIES and self.species_id:
            identity = f'{self.species.genus} {self.species.species}'.strip() or self.species.scientific_name
        else:
            # taxon_name already picks the field that matches the kind: the collection's
            # title, the order / family / genus of a taxon-level sample, or the free-text
            # not-yet-catalogued species.
            identity = self.taxon_name
        # an order / family / genus observation is always named after its library trip
        # (genera- / families- / orders-), even before save() has moved it there
        trip_code = TAXON_LIBRARY_TRIPS[self.kind][0] if self.kind in TAXON_LIBRARY_TRIPS else self.trip.code if self.trip_id else 'notrip'
        base = slugify(f'{trip_code} {identity}', allow_unicode=True) or f'sample-{self.pk or "new"}'
        candidate = base; n = 2
        qs = Sample.objects.exclude(pk=self.pk) if self.pk else Sample.objects.all()
        while candidate in extra_used_names or qs.filter(image=f'observations/{candidate}.jpg').exists():
            candidate = f'{base}-{n}'; n += 1
        return f'observations/{candidate}.jpg'
    def sync_taxonomy(self, strict=False):
        """Make order/family/genus/species consistent with the sample's kind and with each other.

        Which fields apply depends on `kind`: ORDER keeps only the order; FAMILY the family (and
        its order); GENUS also the genus; SPECIES the species too (a catalogued species fixes its
        genus, family and order); COLLECTION none of them. Fields that do not apply are cleared;
        higher levels that are blank are filled in from the lower ones through the taxonomy
        tables (a genus knows its family, a family its order).

        Returns {field: message} for what is inconsistent or missing. strict=False (used by
        save()) only normalises and fills in; strict=True (used by clean()) also reports
        conflicts -- e.g. a family that does not belong to the chosen order -- and a missing
        identification for the kind. Names that are not in the taxonomy tables are accepted as
        typed (there is nothing to check them against)."""
        errors = {}
        K = self.Kind
        for field in ('order', 'family', 'genus', 'species_other'):
            setattr(self, field, ' '.join((getattr(self, field) or '').split()))
        if self.kind in (K.COLLECTION, K.PLANNED):
            self.order = self.family = self.genus = ''
            self.species = None; self.species_other = ''
            self.identification_qualifier = self.life_stage = ''
            return errors
        if self.kind != K.SPECIES:
            self.species = None; self.species_other = ''; self.identification_qualifier = ''
        if self.kind in (K.ORDER, K.FAMILY): self.genus = ''
        if self.kind == K.ORDER: self.family = ''
        if self.kind == K.SPECIES and self.species_id:
            sp = self.species
            self.species_other = ''
            # The catalogued species gives the genus; family and order come from the taxonomy
            # tables through that genus (below) -- the species' own free-text family/order are
            # only a fallback, since its `order` can be a different classification level
            # ("Doridida") than TaxonOrder's names ("Nudibranchia").
            self.genus, self.family, self.order = sp.genus or '', '', ''
        if self.genus and self.kind in (K.GENUS, K.SPECIES):
            tg = TaxonGenus.objects.select_related('family__order').filter(name=self.genus).first()
            if tg and tg.family_id:
                if not self.family: self.family = tg.family.name
                elif self.family != tg.family.name and self.kind == K.GENUS:
                    errors['family'] = f'הסוג {self.genus} שייך למשפחה {tg.family.name}, לא ל{self.family}.'
                if tg.family.order_id and self.family == tg.family.name:
                    if not self.order: self.order = tg.family.order.name
                    elif self.order != tg.family.order.name and self.kind == K.GENUS:
                        errors['order'] = f'הסוג {self.genus} שייך לסדרה {tg.family.order.name}, לא ל{self.order}.'
        if self.kind == K.SPECIES and self.species_id:
            self.family = self.family or self.species.family or ''
            self.order = self.order or self.species.order or ''
        if self.family and self.kind != K.COLLECTION:
            orders = {f.order.name for f in TaxonFamily.objects.select_related('order').filter(name=self.family) if f.order_id}
            if orders:
                if not self.order and len(orders) == 1: self.order = next(iter(orders))
                elif self.order and self.order not in orders and self.kind in (K.FAMILY, K.GENUS):
                    errors['order'] = f'המשפחה {self.family} שייכת לסדרה {" / ".join(sorted(orders))}, לא ל{self.order}.'
        if strict:
            for field, table in (('identification_qualifier', IdentificationQualifier), ('life_stage', LifeStage)):
                value = getattr(self, field)
                if value and not table.objects.filter(code=value).exists():
                    errors[field] = f'הערך "{value}" אינו קיים בטבלת העזר. אפשר להוסיף אותו שם.'
            if self.kind == K.ORDER and not self.order: errors['order'] = 'יש לבחור סדרה.'
            if self.kind == K.FAMILY and not self.family: errors['family'] = 'יש לבחור משפחה.'
            if self.kind == K.GENUS and not self.genus: errors['genus'] = 'יש לבחור סוג.'
            if self.kind == K.SPECIES and not self.species_id and not self.species_other: errors['species'] = 'יש לבחור מין או לפרט אחר.'
        return errors
    def publication_reasons(self):
        reasons = []
        if self.deleted_at: reasons.append('התצפית מסומנת כמחוקה.')
        try: self.full_clean(validate_constraints=False)
        except ValidationError as exc: reasons.extend(exc.messages)
        # species_other only ever holds a SPECIES-kind sample's not-yet-catalogued species
        # (taxon-level samples keep their identification in order/family/genus).
        if self.species_other: reasons.append('יש להחליף את ערך המין ״אחר״ בערך מטבלת המינים לפני פרסום (או להוסיף מין חדש דרך הפעולה הייעודית).')
        if self.site_other: reasons.append('יש להחליף את ערך אתר הצלילה ״אחר״ בערך מטבלת אתרי הצלילה לפני פרסום.')
        if not reasons and self.status == self.Status.PENDING: reasons.append('הנתונים הושלמו; נדרש אישור מנהל.')
        return reasons
    def clean(self):
        super().clean()
        errors = {}
        # The stored values before this edit, so the duplicate-media checks below only fire
        # when a photo/video is actually being newly entered/replaced -- not on every unrelated
        # re-save of a sample whose media hasn't changed (which would otherwise wrongly relitigate
        # legacy rows that predate this check, e.g. two samples that intentionally share one photo
        # showing two different species).
        original = Sample.objects.filter(pk=self.pk).values('image', 'video_url').first() if self.pk else None
        # An order/family/genus observation may have no media of its own: its page and gallery card
        # then borrow the picture of one of the observations a level below.
        if self.kind == self.Kind.PLANNED:
            errors.update(self.planned_errors())
        elif not self.video_url and not self.image and self.kind not in (self.Kind.ORDER, self.Kind.FAMILY, self.Kind.GENUS):
            errors['video_url'] = 'יש לספק קישור YouTube או להעלות תמונה, או את שניהם.'
        if self.video_url_en and not self.video_url:
            errors['video_url_en'] = 'גרסה אנגלית של הסרטון היא תוספת לקישור ה-YouTube הרגיל: יש למלא קודם את הקישור הרגיל.'
        elif self.video_url_en and self.video_url:
            try:
                if youtube_id(self.video_url_en) == youtube_id(self.video_url):
                    errors['video_url_en'] = 'הגרסה האנגלית זהה לקישור הרגיל. יש להזין סרטון אחר, או להשאיר ריק.'
            except ValidationError:
                pass
        if self.kind in (self.Kind.SPECIES, self.Kind.COLLECTION) and self.trip_id and self.trip.start_date() and self.trip.start_date() > date.today():
            errors['trip'] = ('המסע עדיין לא התקיים, ולכן אי אפשר להוסיף לו תצפית עם מדיה. '
                              'לתכנון מסע בחרו את הסוג "תכנון מסע צלילות".')
        if self.kind == self.Kind.COLLECTION:
            if self.species_id or self.species_other: errors['species'] = 'סרטון אוסף אינו משויך למין יחיד. נקה את בחירת המין.'
            if not self.title.strip(): errors['title'] = 'יש להזין כותרת לסרטון האוסף.'
        taxon_level = self.kind in (self.Kind.ORDER, self.Kind.FAMILY, self.Kind.GENUS)
        if taxon_level:
            pass    # an order / family / genus observation always goes to its library trip (save()), which has no year
        elif not self.trip_id: errors['trip'] = 'יש לבחור מסע צלילה.'
        elif not self.trip.year: errors['trip'] = 'למסע הנבחר אין שנה מוגדרת. יש להשלים שנה במסע הצלילה לפני פרסום.'
        self.site_other = self.site_other.strip()
        if self.kind == self.Kind.SPECIES and self.species_id and (self.species_other or '').strip():
            errors['species_other'] = 'יש לבחור מין מהרשימה או לפרט אחר, לא את שניהם.'
        # Normalise the taxonomy fields to the sample's kind (fields that don't apply are
        # cleared, higher levels are filled in from the lower ones) and report conflicts.
        for field, message in self.sync_taxonomy(strict=True).items(): errors.setdefault(field, message)
        # A single trip may not carry two non-deleted SPECIES-kind samples for the exact same
        # catalogued species -- species_other (an unresolved, free-text identification) is
        # deliberately excluded, since matching that reliably would mean fuzzy text comparison
        # rather than a real FK. This is deliberately a hard block ONLY when editing an
        # EXISTING sample (self.pk is set) into a collision with a different one -- silently
        # overwriting a different observation than the one being edited would be surprising.
        # A brand-new observation (self.pk is None) never reaches this error at all: the web
        # observation form (views.edit) checks for the very same collision itself, earlier,
        # and folds the submission into the existing sample (updating its image/video) instead
        # of ever calling full_clean() on a second, colliding new instance.
        self.undetermined_variant = (self.undetermined_variant or '').strip()
        # (The observation form lifts the block when the editor is changing the species into a collision and has
        # chosen what to do with the observation that is already there -- see SampleForm.species_change.)
        if self.pk and self.kind == self.Kind.SPECIES and self.species_id and self.trip_id and not getattr(self, '_allow_species_collision', False):
            duplicate = Sample.objects.exclude(pk=self.pk).filter(
                kind=self.Kind.SPECIES, species_id=self.species_id, trip_id=self.trip_id, deleted_at__isnull=True,
                undetermined_variant=self.undetermined_variant,
            ).first()
            if duplicate:
                errors['species'] = f'מין זה כבר נקלט למסע זה בתצפית קיימת ({duplicate}). אי אפשר לקלוט אותו מין פעמיים באותו מסע.'
        if self.site_id and self.site_other: errors['site_other'] = 'יש לבחור אתר צלילה מהרשימה או לפרט אחר, לא את שניהם.'
        if self.site_id and self.trip_id and self.trip.region_id and self.site.region_id != self.trip.region_id:
            errors['site'] = 'אתר הצלילה אינו שייך לאזור המסע שנבחר.'
        if self.day and not (self.trip_id and self.trip.month): errors['day'] = 'יום מחייב שהוגדר חודש במסע הצלילה.'
        if self.day and self.trip_id and self.trip.year and self.trip.month:
            try: date(self.trip.year, self.trip.month, self.day)
            except ValueError: errors['day'] = 'תאריך לא תקין.'
        if self.gallery_source_id:
            # A gallery image: always the ORIGINAL owner's photo (a reference to a reference
            # resolves to its owner), mirrored into image/image_hash; no duplicate check --
            # sharing the owner's file is the whole point of the field.
            source = self.gallery_source
            while source.gallery_source_id and source.gallery_source_id != source.pk: source = source.gallery_source
            if source.pk == self.pk: errors['gallery_source'] = 'תצפית אינה יכולה להציג את התמונה של עצמה.'
            elif source.deleted_at or not source.image: errors['gallery_source'] = 'לתצפית שנבחרה אין תמונה פעילה בגלריה.'
            else:
                self.gallery_source = source
                digest = source.image_hash
                if not digest:
                    try:
                        with source.image.open('rb') as handle: digest = hashlib.sha256(handle.read()).hexdigest()
                    except (FileNotFoundError, OSError): digest = ''
                self.image = source.image.name; self.image_hash = digest
        elif self.image:
            # The content-hash storage naming convention used everywhere an image actually
            # gets uploaded (the observation edit form, the folder importer, the image
            # manager's re-upload flow -- see media_transfer.py/folder_import.py) sets
            # self.image to that not-yet-written path and calls clean() before the file is
            # actually saved to storage, so self.image.read() would raise FileNotFoundError
            # in that window. The hash is already spelled out in the filename in that case,
            # so read it straight from there instead of touching the file.
            hash_from_name = re.fullmatch(r'observations/transfer/([0-9a-f]{64})\.jpg', self.image.name)
            if hash_from_name:
                digest = hash_from_name.group(1)
            else:
                try:
                    self.image.seek(0)
                    digest = hashlib.sha256(self.image.read()).hexdigest()
                    self.image.seek(0)
                except (FileNotFoundError, OSError):
                    digest = None
            if digest:
                self.image_hash = digest
                image_changed = not original or original['image'] != self.image.name
                if image_changed:
                    # One photo, one owner: the same bytes (or the same stored file) may not be
                    # this sample's OWN image while another active sample already has them --
                    # to show an existing photo, use the gallery-image field instead.
                    others = Sample.objects.exclude(pk=self.pk).filter(deleted_at__isnull=True).exclude(gallery_source_id=self.pk) if self.pk else Sample.objects.filter(deleted_at__isnull=True)
                    # An image transfer of a photo shared by several observations brings them all
                    # together; the ones arriving with it are relinked to the owner's file in the
                    # same step, so they are not a duplicate of it.
                    shared = getattr(self, '_image_shared_with', ())
                    if shared: others = others.exclude(transfer_id__in=shared)
                    duplicate = others.filter(models.Q(image_hash=digest) | models.Q(image=self.image.name)).first()
                    if duplicate: errors['image'] = (f'התמונה הזו כבר קיימת בתצפית אחרת ({duplicate}). לא ניתן להעלות את אותה תמונה פעמיים — '
                                                     'כדי להציג אותה גם כאן, בחרו אותה בשדה "תמונה קיימת בגלריה".')
        else:
            self.image_hash = ''
        if self.video_url:
            video_changed = not original or original['video_url'] != self.video_url
            if video_changed:
                try: video_id = youtube_id(self.video_url)
                except ValidationError: video_id = None
                if video_id:
                    duplicate = None
                    others = Sample.objects.exclude(pk=self.pk).filter(deleted_at__isnull=True).exclude(video_url='')
                    for other in others:
                        try: other_video_id = youtube_id(other.video_url)
                        except ValidationError: continue
                        if other_video_id == video_id: duplicate = other; break
                    if duplicate: errors['video_url'] = f'הסרטון הזה כבר קיים בתצפית אחרת ({duplicate}). לא ניתן להשתמש באותו סרטון פעמיים.'
        if errors: raise ValidationError(errors)
    def save(self, *args, **kwargs):
        if kwargs.get('update_fields') is None:
            self.sync_taxonomy()
            if self.kind in TAXON_LIBRARY_TRIPS and not (self.trip_id and self.trip.code == TAXON_LIBRARY_TRIPS[self.kind][0]):
                self.trip = taxon_library_trip(self.kind)   # an order / family / genus observation lives in its library trip
        if self.gallery_source_id and kwargs.get('update_fields') is None:
            # keep the mirror exact even for a save that skipped clean() (transfers, scripts)
            source = Sample.objects.filter(pk=self.gallery_source_id).values('image', 'image_hash').first()
            if source:
                if source['image'] != (self.image.name or ''): self.image_hash = source['image_hash']
                self.image = source['image']; self.image_hash = source['image_hash'] or self.image_hash
        super().save(*args, **kwargs)
        if self.pk and not self.gallery_source_id:
            # This sample owns its photo: every observation showing it as a gallery image follows
            # its current file (a new photo, or none).
            Sample.objects.filter(gallery_source_id=self.pk).exclude(image=self.image.name or '').update(
                image=self.image.name or '', image_hash=self.image_hash)
        # The taxonomy rows this sample can define (see defining.py: a species defines its genus,
        # a genus-kind observation its family, a family-kind observation its order rows) keep a
        # defining sample that fits: one this save made unfit (deleted, unpublished, moved to
        # another taxon) is replaced by the first that fits, and an empty one is filled. An
        # order / family / genus page shows its own-kind observation directly (defining.display_sample).
        if kwargs.get('update_fields') is None or 'deleted_at' in (kwargs.get('update_fields') or ()):
            from .defining import rows_affected_by, repair
            for row in rows_affected_by(self):
                if not isinstance(row, SpeciesArea): repair(row)
    def planned_errors(self):
        """What a dive-trip planning observation (Kind.PLANNED) needs: a title, a trip with a year and a month, and no
        media -- a trip that took place, with a photo or a video, is a COLLECTION."""
        errors = {}
        if self.video_url or self.image or self.gallery_source_id:
            errors['video_url'] = ('לתכנון מסע אין מדיה. אחרי המסע אפשר להפוך אותו למסע צלילה רגיל: '
                                   'בחרו את הסוג "אוסף מינים / מסע צלילה" והוסיפו סרטון או תמונה.')
        if not (self.title or '').strip(): errors['title'] = 'יש להזין כותרת לתכנון המסע.'
        if self.trip_id and not (self.trip.year and self.trip.month):
            errors['trip'] = 'למסע מתוכנן יש להגדיר שנה וחודש.'
        # one planning per trip: its page is /planning/<trip code>/
        if self.trip_id and Sample.objects.filter(kind=self.Kind.PLANNED, trip_id=self.trip_id, deleted_at__isnull=True).exclude(pk=self.pk).exists():
            errors['trip'] = 'למסע הזה כבר יש תכנון. אפשר להוסיף תגובות בדיון שלו בפורום.'
        # That the trip has not ended yet is checked when a member saves the planning (SampleForm.clean), not here:
        # a planning that closed must still travel through the table transfer.
        return errors
    @property
    def planning_open(self):
        """A dive-trip planning observation whose trip has not ended yet (planned_trips.py) -- for a summary trip, until
        the last of its trips ends. False for every other kind."""
        if self.kind != self.Kind.PLANNED or not self.trip_id: return False
        end = self.trip.series_end_date()
        return bool(end and end >= date.today())
    def is_complete(self):
        """Everything publishing needs: a trip with a year (not needed by an order / family / genus
        observation), a catalogued species for a species observation, and no "other" free-text values."""
        taxon_level = self.kind in (self.Kind.ORDER, self.Kind.FAMILY, self.Kind.GENUS)
        other = bool(self.species_other) or bool(self.site_other)
        return bool((taxon_level or self.trip_id and self.trip.year) and (self.species_id if self.kind == self.Kind.SPECIES else True) and not other)
    def gallery_identity(self):
        """(species, country, sea, undetermined variant) of the SpeciesArea this observation belongs to, or None when
        it is not a species observation of a trip with a country and a sea."""
        if self.kind == self.Kind.SPECIES and self.species_id and self.trip_id and self.trip.country_id and self.trip.sea_id:
            return (self.species_id, self.trip.country_id, self.trip.sea_id, self.undetermined_variant)
        return None
    def save_reviewed(self, actor=None, approve=False):
        self.full_clean(validate_constraints=False)
        # Where this observation was (in the database) before this save: a change of species, variant or trip moves
        # it to another SpeciesArea, and the one it leaves must not keep it as its defining sample.
        previous = Sample.objects.select_related('trip').filter(pk=self.pk).first() if self.pk else None
        previous_identity = previous.gallery_identity() if previous else None
        with transaction.atomic():
            # Acquire SQLite's write lock before checking first occurrence.
            if self.species_id:
                Species.objects.filter(pk=self.species_id).update(scientific_name=models.F('scientific_name'))
            complete = self.is_complete()
            if approve and not complete:
                raise ValidationError('לפני אישור יש להשלים את שנת המסע ולהחליף ערכי ״אחר״ בערכים מטבלאות העזר.')
            # A species observation and a dive-trip planning (no media to check) publish themselves when complete.
            self.status = 'published' if complete and (approve or self.kind in (self.Kind.SPECIES, self.Kind.PLANNED)) else 'pending'
            self.approved_by = actor if approve else None
            self.approved_at = timezone.now() if approve else None
            self.save()
            if self.status == self.Status.PUBLISHED and self.kind == self.Kind.SPECIES and self.species_id and self.trip.country_id and self.trip.sea_id:
                # update_or_create (not get_or_create) so an area that already exists but has
                # no defining sample yet -- e.g. after the previous one was deleted and no
                # replacement existed at that moment -- self-heals as soon as a valid sample
                # for it is published again.
                SpeciesArea.objects.update_or_create(
                    species_id=self.species_id, country_id=self.trip.country_id, sea_id=self.trip.sea_id,
                    undetermined_variant=self.undetermined_variant,
                    defaults={'defining_sample': SpeciesArea.pick_defining_sample(
                        self.species_id, self.trip.country_id, self.trip.sea_id, self.undetermined_variant)},
                )
            if self.kind == self.Kind.PLANNED and self.status == self.Status.PUBLISHED and self.trip.sub_trips.exists():
                # planning a series of trips opens a planning (a discussion) for each of its trips (planned_trips.py)
                from .planned_trips import sync_sub_plannings
                sync_sub_plannings(self.trip)
            if previous_identity and (previous_identity != self.gallery_identity() or self.status != self.Status.PUBLISHED):
                # the area it left (or stopped being published in) hands its card to another observation, or to none
                SpeciesArea.objects.filter(
                    species_id=previous_identity[0], country_id=previous_identity[1], sea_id=previous_identity[2],
                    undetermined_variant=previous_identity[3], defining_sample_id=self.pk,
                ).update(defining_sample=SpeciesArea.pick_defining_sample(*previous_identity))
                # a card left with no observation leads to the new one for good (SpeciesRedirect)
                from .species_redirects import record_move
                record_move(previous_identity, self)
    def soft_delete(self, actor):
        self.deleted_at = timezone.now(); self.deleted_by = actor
        self.save(update_fields=['deleted_at','deleted_by','updated_at'])
        self.hand_over_gallery_image()
        if self.kind == self.Kind.SPECIES and self.species_id and self.trip_id and self.trip.country_id and self.trip.sea_id:
            # If this sample was defining its species in the gallery, replace it with another
            # published sample of the same species+area if one exists, else clear the field --
            # pick_defining_sample already excludes this sample now that it is marked deleted.
            SpeciesArea.objects.filter(
                species_id=self.species_id, country_id=self.trip.country_id, sea_id=self.trip.sea_id,
                undetermined_variant=self.undetermined_variant, defining_sample_id=self.pk,
            ).update(defining_sample=SpeciesArea.pick_defining_sample(
                self.species_id, self.trip.country_id, self.trip.sea_id, self.undetermined_variant))


    def hand_over_gallery_image(self):
        """Observations that show this (now deleted) observation's photo -- a trip's collection showing one of its
        species' photos -- take the photo of another active observation of the same trip, else keep none of it: a
        reference to a deleted observation's photo leaves them with no media, and the table transfer then refuses
        them ("give a YouTube link or upload a photo")."""
        users = Sample.objects.filter(gallery_source_id=self.pk, deleted_at__isnull=True)
        if not users.exists():
            return
        other = (Sample.objects.filter(trip_id=self.trip_id, deleted_at__isnull=True, gallery_source__isnull=True,
                                       kind=self.Kind.SPECIES)
                 .exclude(pk=self.pk).exclude(image='').order_by('gallery_order', 'pk').first()) if self.trip_id else None
        if other is not None:
            users.update(gallery_source=other, image=other.image.name, image_hash=other.image_hash)
        else:
            users.update(gallery_source=None)


class SpeciesArea(models.Model):
    """Links a Species to a country+sea it has been observed in, together with the
    sample that defines how it is presented in the gallery (photo/thumbnail).

    A species+country+sea can be split into more than one row when the photographer has
    marked some of its observations there with an undetermined_variant letter (see
    Sample.undetermined_variant): each letter (and the unmarked '' case) gets its own row,
    its own gallery card and its own public page, since the letters mark forms the
    photographer has deliberately chosen not to fold together even though the catalog
    only has one "Genus sp." entry for all of them."""
    species = models.ForeignKey(Species, on_delete=models.CASCADE, related_name='areas', verbose_name='מין')
    country = models.ForeignKey(Country, on_delete=models.PROTECT, verbose_name='מדינה')
    sea = models.ForeignKey(Sea, on_delete=models.PROTECT, verbose_name='ים')
    undetermined_variant = models.CharField('סימון מין לא מזוהה (sp.) — א׳/ב׳/A/B וכו׳', max_length=10, blank=True,
        help_text='מועתק מתצפיות (Sample.undetermined_variant) שסומנו באותה אות -- שורה נפרדת לכל אות, כדי שלא '
                   'תתמזג עם תצפיות של צורה אחרת מאותו סוג באותו אזור.')
    defining_sample = models.ForeignKey(Sample, null=True, blank=True, on_delete=models.SET_NULL, related_name='+', verbose_name='דגימה מגדירה',
        help_text='הדגימה שתמונתה או שרטון היוטיוב שלה יוצגו בכרטיס המין בגלריה. ניתן לבחור דגימה אחרת מבין דגימות המין באזור זה.')
    # The observation a manager chose as the main one ("הפוך לתצפית הראשית" on the species page). While it is
    # still a valid observation of this area with a photo or video, pick_defining_sample keeps returning it, so a
    # later save, publish, transfer or rebuild does not replace the manager's choice with the automatic one.
    chosen_sample = models.ForeignKey(Sample, null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
        verbose_name='תצפית ראשית שנבחרה',
        help_text='נבחרה בידי מנהל בעמוד המין. כל עוד היא תצפית תקפה של האזור עם תמונה או סרטון, היא הדגימה המגדירה.')
    # Identifies this species+area's own dedicated public page (species name is not unique
    # on its own across areas -- the same species observed in two areas gets two pages).
    # Generated once from species+country+sea(+variant) and left alone after that so
    # published URLs stay stable; blank it out in admin to force a fresh one (e.g. after a
    # rename).
    slug = models.SlugField('כתובת בעמוד', max_length=220, unique=True, null=True, blank=True,
        help_text='נוצר אוטומטית משם המין+המדינה+הים בשמירה הראשונה. השאר ריק ליצירה אוטומטית, או הזן ידנית לדריסה.')
    # A remark shown on this species+area's page only (e.g. an uncertain identification at this site). Plain
    # text: scientific names in it are set in italics on the page, and "ראו מאמר" / "see article" links to the
    # species' article (see views.species_note_html).
    note_he = models.TextField('הערה בעמוד (עברית)', blank=True,
        help_text='מוצגת בעמוד המין באזור זה בלבד. "ראו מאמר" הופך לקישור למאמר של המין.')
    note_en = models.TextField('הערה בעמוד (אנגלית)', blank=True,
        help_text='Shown on this page only. "see article" becomes a link to the species\' article.')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['species','country','sea','undetermined_variant'], name='unique_species_area')]
        verbose_name = 'מין באזור'; verbose_name_plural = 'מינים באזורים'
    def __str__(self):
        label = f'{self.species} {self.undetermined_variant}'.strip()
        return f'{label} · {self.country} · {self.sea}'
    @property
    def display_name(self):
        """The card's name as its defining observation is identified: with its cf./aff. and life stage ("Phyllidia cf.
        alyta juv."), as on the photo label, and the undetermined-variant letter -- the gallery (catalog.js title),
        genus / family / order pages and the species page heading."""
        sp, d = self.species, self.defining_sample
        q = d.identification_qualifier if d is not None and d.species_id == self.species_id else ''
        base = f'{sp.genus} {q} {sp.species}' if q and sp.genus and sp.species else sp.scientific_name
        stage = d.life_stage if d is not None and d.species_id == self.species_id else ''
        return ' '.join(x for x in (base, self.undetermined_variant, stage) if x)
    def _generate_slug(self):
        country_part = self.country.name_en or self.country.name
        sea_part = self.sea.name_en or self.sea.name
        base = slugify(f'{self.species.scientific_name} {self.undetermined_variant} {country_part} {sea_part}') or 'area'
        candidate = base
        n = 2
        qs = SpeciesArea.objects.exclude(pk=self.pk) if self.pk else SpeciesArea.objects.all()
        while qs.filter(slug=candidate).exists():
            candidate = f'{base}-{n}'
            n += 1
        return candidate
    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._generate_slug()
        super().save(*args, **kwargs)

    @staticmethod
    def pick_defining_sample(species_id, country_id, sea_id, undetermined_variant='', chosen_id=None):
        """Best sample to represent this species(+variant) in this country+sea: the manager's
        chosen main observation (SpeciesArea.chosen_sample) while it is still a valid one with a
        photo or video; otherwise one with a video always comes first (the page then opens with
        it, as the card's play mark promises) -- with a photo too, if there is one -- then one
        with a photo only. Only among published/non-deleted samples, tie-broken by whichever was
        created first.
        chosen_id is passed by rebuild(), which has already deleted the area rows."""
        # A trip's sea is its region's sea (DiveTrip.sea).
        sea_match = models.Q(trip__region__sea_id=sea_id)
        candidates = list(Sample.objects.filter(
            models.Q(kind=Sample.Kind.SPECIES, species_id=species_id, status=Sample.Status.PUBLISHED,
                     deleted_at__isnull=True, trip__country_id=country_id, undetermined_variant=undetermined_variant) & sea_match,
        ).order_by('created_at', 'pk'))
        if not candidates:
            return None
        if chosen_id is None:
            chosen_id = SpeciesArea.objects.filter(
                species_id=species_id, country_id=country_id, sea_id=sea_id, undetermined_variant=undetermined_variant,
            ).values_list('chosen_sample_id', flat=True).first()
        if chosen_id:
            chosen = next((c for c in candidates if c.pk == chosen_id and (c.image or c.video_url)), None)
            if chosen:
                return chosen
        # a stable sort: the creation order decides between equals
        return sorted(candidates, key=lambda c: (not c.video_url, not c.image))[0]

    @staticmethod
    def next_candidate(species_id, country_id, sea, exclude_pk, undetermined_variant=''):
        """Describes what would take over as the defining sample for this species+area if
        the sample identified by exclude_pk stopped being it: the most recently created
        OTHER published, non-deleted sample of the species(+variant) there that has media
        (one with a video before one with a photo only), if one exists; otherwise whether some other (media-less)
        sample of the species(+variant) exists there at all, or none at all. Used both to
        preview the outcome on the observation form (species_area_status) and to actually
        carry it out when releasing a sample from its species (views.observation_action) --
        the two must agree, so both go through this one method."""
        sea_match = models.Q(trip__region__sea=sea)
        others = Sample.objects.filter(
            models.Q(kind=Sample.Kind.SPECIES, species_id=species_id, status=Sample.Status.PUBLISHED,
                     deleted_at__isnull=True, trip__country_id=country_id, undetermined_variant=undetermined_variant) & sea_match,
        ).exclude(pk=exclude_pk)
        with_media = (others.exclude(video_url='').order_by('-created_at', '-pk').first()
                      or others.exclude(image='').order_by('-created_at', '-pk').first())
        if with_media:
            return {'kind': 'with_media', 'sample': with_media}
        if others.exists():
            return {'kind': 'without_media'}
        return {'kind': 'single'}

    @staticmethod
    def rebuild():
        """Delete every SpeciesArea row and regenerate it from scratch from the samples
        that currently exist: one row per species+country+sea+undetermined_variant with at
        least one published sample, each pointing at pick_defining_sample's choice. Safe to
        re-run at any time -- only this table is touched, Sample data is never changed."""
        from .activity import suppressed
        with transaction.atomic(), suppressed():   # recreated cards are not new species (activity log)
            # The hand-written notes are not derived from the samples: keep them for the rows that come back.
            notes = {(a.species_id, a.country_id, a.sea_id, a.undetermined_variant): (a.note_he, a.note_en)
                     for a in SpeciesArea.objects.exclude(note_he='', note_en='')}
            # So is the manager's chosen main observation.
            chosen = {(a.species_id, a.country_id, a.sea_id, a.undetermined_variant): a.chosen_sample_id
                      for a in SpeciesArea.objects.filter(chosen_sample__isnull=False)}
            SpeciesArea.objects.all().delete()
            # A trip's sea is its region's sea (DiveTrip.sea), so a trip without a region
            # contributes no species area.
            keys = Sample.objects.filter(
                kind=Sample.Kind.SPECIES, status=Sample.Status.PUBLISHED, deleted_at__isnull=True,
                species__isnull=False, species_other='', site_other='',
                trip__country__isnull=False, trip__region__isnull=False,
            ).order_by().values_list('species_id', 'trip__country_id', 'trip__region__sea_id', 'undetermined_variant').distinct()
            # .order_by() clears Sample's default ordering (Meta.ordering = ['-created_at']);
            # without it Django silently adds created_at to the SELECT DISTINCT columns to
            # support that ordering, which defeats the intended (species,country,sea,variant)
            # dedup and can raise a UNIQUE-constraint IntegrityError below when two samples
            # for the same species+area have different created_at timestamps.
            count = 0
            for species_id, country_id, sea_id, variant in keys:
                key = (species_id, country_id, sea_id, variant)
                defining = SpeciesArea.pick_defining_sample(species_id, country_id, sea_id, variant, chosen_id=chosen.get(key, 0))
                if defining:
                    note_he, note_en = notes.get(key, ('', ''))
                    SpeciesArea.objects.create(species_id=species_id, country_id=country_id, sea_id=sea_id,
                                                undetermined_variant=variant, defining_sample=defining,
                                                chosen_sample_id=chosen.get(key), note_he=note_he, note_en=note_en)
                    count += 1
        return count


# --- a trip that moves (country / region) or a region whose sea changes moves its observations' gallery areas -----
# Sample.save_reviewed() keeps SpeciesArea in step when an OBSERVATION changes; a trip or region edit changes the
# area of every observation under it without saving them. Before such a save the old (species, country, sea,
# variant) keys are remembered; after it, each new key gets its area (created when missing) and each old key that
# lost its observations gives up its defining sample -- so it disappears from every page (gallery_data.area_is_live).
def _area_keys(samples):
    return set(samples.filter(kind=Sample.Kind.SPECIES, status=Sample.Status.PUBLISHED, deleted_at__isnull=True,
                              species__isnull=False, trip__country__isnull=False, trip__region__isnull=False)
               .order_by().values_list('species_id', 'trip__country_id', 'trip__region__sea_id', 'undetermined_variant').distinct())


def resync_species_areas(keys):
    for species_id, country_id, sea_id, variant in keys:
        defining = SpeciesArea.pick_defining_sample(species_id, country_id, sea_id, variant)
        lookup = dict(species_id=species_id, country_id=country_id, sea_id=sea_id, undetermined_variant=variant)
        if defining:
            SpeciesArea.objects.update_or_create(**lookup, defaults={'defining_sample': defining})
        else:
            SpeciesArea.objects.filter(**lookup).update(defining_sample=None)


def _trip_samples(sender, instance):
    if sender is DiveTrip: return Sample.objects.filter(trip_id=instance.pk)
    return Sample.objects.filter(trip__region_id=instance.pk)


def _remember_area_keys(sender, instance, **kwargs):
    instance._old_area_keys = _area_keys(_trip_samples(sender, instance)) if instance.pk else set()


def _resync_area_keys(sender, instance, raw=False, **kwargs):
    if raw: return
    old = getattr(instance, '_old_area_keys', set())
    new = _area_keys(_trip_samples(sender, instance))
    if old != new: resync_species_areas(old | new)


for _model in (DiveTrip, Region):
    models.signals.pre_save.connect(_remember_area_keys, sender=_model, dispatch_uid='remember_area_keys_%s' % _model.__name__)
    models.signals.post_save.connect(_resync_area_keys, sender=_model, dispatch_uid='resync_area_keys_%s' % _model.__name__)


# --- uploaded files that are replaced or cleared must not stay on disk ---------------------------
# The public observation form already deletes the old file itself; the Django admin ("לסלק" ticked,
# or a new file chosen) only drops the reference and leaves the old PDF behind as an orphan. This
# removes it for every save path. The file is kept when another row still points at the same name.
_REPLACEABLE_FILES = ((Article, ('pdf_he', 'pdf_en', 'thumb_he', 'thumb_en')), (TaxonGenus, ('identification_file', 'identification_file_en', 'identification_thumb', 'identification_thumb_en')))


def _delete_replaced_files(sender, instance, update_fields=None, **kwargs):
    if not instance.pk:
        return
    previous = sender.objects.filter(pk=instance.pk).first()
    if previous is None:
        return
    for field in dict(_REPLACEABLE_FILES)[sender]:
        if update_fields is not None and field not in update_fields:
            continue
        old = getattr(previous, field)
        if not old or old.name == (getattr(instance, field).name or ''):
            continue
        if sender.objects.filter(**{field: old.name}).exclude(pk=instance.pk).exists():
            continue
        try:
            old.storage.delete(old.name)
        except OSError:
            pass


class ArticleBlock(models.Model):
    """One section of an article written on the site, in both languages, in the article's order (position).
    Text uses a light markup: **bold**, *italics*, [text](link); scientific names of catalog species are set in
    italics on their own. A table is one row per line with its cells separated by |, the first line its header;
    a list is one item per line."""
    class Kind(models.TextChoices):
        HEADING = 'heading', 'כותרת פרק'
        SUBHEADING = 'subheading', 'כותרת משנה בפרק'
        PARAGRAPH = 'paragraph', 'פסקה'
        FIGURE = 'figure', 'איור (תמונה של תצפית)'
        TABLE = 'table', 'טבלה'
        LIST = 'list', 'רשימה'
        NOTICE = 'notice', 'תיבת הערה'
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name='blocks', verbose_name='מאמר')
    position = models.PositiveIntegerField('סדר', default=0, help_text='הקטעים מוצגים לפי המספר (10, 20, 30… — כך אפשר להכניס קטע באמצע).')
    kind = models.CharField('סוג הקטע', max_length=12, choices=Kind.choices, default=Kind.PARAGRAPH)
    title_he = models.CharField('כותרת (עברית)', max_length=300, blank=True, help_text='לתיבת הערה.')
    title_en = models.CharField('כותרת (אנגלית)', max_length=300, blank=True)
    text_he = models.TextField('טקסט (עברית)', blank=True,
        help_text='**מודגש**, *נטוי*, [טקסט](קישור). טבלה: שורה לכל שורה, תאים מופרדים ב־|, השורה הראשונה כותרת — או טבלה שהועתקה מ־Excel והודבקה כמו שהיא. רשימה: שורה לכל פריט. באיור: הכיתוב.')
    text_en = models.TextField('טקסט (אנגלית)', blank=True)
    sample = models.ForeignKey('Sample', null=True, blank=True, on_delete=models.SET_NULL, related_name='+', verbose_name='תצפית (לאיור)',
        help_text='באיור: התצפית שתמונתה מוצגת.')
    # Two consecutive figures marked so share one row (article_render.render_blocks); on a phone one under the other.
    side_by_side = models.BooleanField('לצד האיור הסמוך', default=False,
        help_text='באיור: מוצג בשורה אחת עם האיור הסמוך שגם הוא מסומן כך (שניים בשורה; בטלפון אחד מתחת לשני).')
    class Meta:
        ordering = ['position', 'pk']
        verbose_name = 'קטע במאמר'; verbose_name_plural = 'קטעי המאמר'
    def __str__(self): return f'{self.get_kind_display()} {self.position}'


class ArticleReference(models.Model):
    """An entry of an article's numbered list of references (the same in both languages)."""
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name='references', verbose_name='מאמר')
    position = models.PositiveIntegerField('סדר', default=0)
    text = models.TextField('מקור', help_text='**מודגש**, *נטוי*, [טקסט](קישור).')
    url = models.URLField('קישור (DOI וכד׳)', max_length=500, blank=True)
    class Meta:
        ordering = ['position', 'pk']
        verbose_name = 'מקור'; verbose_name_plural = 'מקורות וקישורים'
    def __str__(self): return self.text[:60]


class SpeciesRedirect(models.Model):
    """A species card's old address that leads for good (301) to the card its observations moved to -- made by the
    site itself whenever a species change in place leaves a card with no observation (species_redirects.record_move):
    the edit form, the species-change tool (/admin/species-change/), the samples table transfer and the collision
    merge all go through Sample.save_reviewed() or call it. Each environment records its own when the change reaches
    it, so nothing has to travel for it. Older approved aliases stay in data/historical_species_redirects.json."""
    old_slug = models.SlugField('כתובת ישנה', max_length=220, unique=True)
    current_slug = models.SlugField('כתובת נוכחית', max_length=220)
    sample_transfer_id = models.UUIDField('מזהה העברה של התצפית')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        ordering = ['-updated_at']
        verbose_name = 'הפניה מכתובת כרטיס ישנה'; verbose_name_plural = 'הפניות מכתובות כרטיסים ישנות'
    def __str__(self): return f'{self.old_slug} → {self.current_slug}'


class SpeciesChange(models.Model):
    """One change of an observation's species made with the species-change tool (species_change.py): what it was,
    what it became, the card addresses and what happened to the photo -- the tool's log, and the list of what to
    bring to the other environment. Per environment; never transferred."""
    sample = models.ForeignKey('Sample', on_delete=models.SET_NULL, null=True, blank=True, related_name='species_changes')
    sample_transfer_id = models.UUIDField()
    old_name = models.CharField(max_length=250)
    new_name = models.CharField(max_length=250)
    old_slug = models.CharField(max_length=220, blank=True)
    new_slug = models.CharField(max_length=220, blank=True)
    new_species = models.BooleanField(default=False)
    photo = models.CharField(max_length=10, blank=True)       # 'new' (uploaded), 'kept' (renamed) or '' (none)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    class Meta:
        ordering = ['-created_at']
    def __str__(self): return f'{self.old_name} → {self.new_name}'


class SpeciesPublicationName(models.Model):
    """The name under which a species appears in a publication of the library (an edition of an identification guide,
    a paper), with its pages -- e.g. the site's Marionia sp. 6 (named by the 2nd edition of Gosliner, Valdés &
    Behrens) appears in the 3rd edition as Marioniopsis sp. 11, pp. 282-283. The publication is then linked to the
    species (Species.articles, guide_citations.py) and its link shows the name: "Appears in it as ...".
    Travels with the article transfer."""
    species = models.ForeignKey('Species', on_delete=models.CASCADE, related_name='publication_names', verbose_name='מין')
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name='species_names', verbose_name='פרסום')
    name = models.CharField('השם בפרסום', max_length=200)
    pages = models.CharField('עמודים', max_length=40, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['species', 'article'], name='unique_species_publication_name')]
        ordering = ['article__slug']
        verbose_name = 'שם המין בפרסום'; verbose_name_plural = 'שם המין בפרסומים (למשל במהדורה השלישית)'
    def __str__(self): return f'{self.species} = {self.name} ({self.article})'


def _delete_article_files(sender, instance, **kwargs):
    """A deleted article (in the admin or from the article-files page) takes its PDFs and previews with it,
    unless another article still points at the same file."""
    for field in ('pdf_he', 'pdf_en', 'thumb_he', 'thumb_en'):
        file = getattr(instance, field)
        if file and not Article.objects.filter(**{field: file.name}).exclude(pk=instance.pk).exists():
            try:
                file.storage.delete(file.name)
            except OSError:
                pass


models.signals.post_delete.connect(_delete_article_files, sender=Article, dispatch_uid='delete_article_files')


for _model, _fields in _REPLACEABLE_FILES:
    models.signals.pre_save.connect(_delete_replaced_files, sender=_model, dispatch_uid='delete_replaced_files_%s' % _model.__name__)


# --- the activity log, news posts and the visit counter (see activity.py and the /news/ page) -------------------
class ActivityEvent(models.Model):
    """One line of the site's activity log, written automatically (activity.py) wherever the change happens -- the
    observation form, the admin, a table transfer or a script. Each environment keeps its own log (it never travels
    between the Mac and the live site): on the live site an observation appears in the log when it arrives there.
    Public kinds are shown on the /news/ page; signup and login are seen by managers only, and so is a failed e-mail
    (mail_failed: name is the subject, detail the recipient and the error -- mail_failures.py)."""
    class Kind(models.TextChoices):
        OBSERVATION_ADDED = 'observation_added', 'תצפית חדשה'
        VIDEO_ADDED = 'video_added', 'סרטון חדש'
        SPECIES_NEW = 'species_new', 'מין חדש באזור'
        OBSERVATION_UPDATED = 'observation_updated', 'עדכון תצפית'
        SPECIES_CHANGED = 'species_changed', 'שינוי בהגדרת המין'
        SIGNUP = 'signup', 'הרשמה'
        LOGIN = 'login', 'כניסה'
        MAIL_FAILED = 'mail_failed', 'שליחת מייל נכשלה'
    PUBLIC_KINDS = ('observation_added', 'video_added', 'species_new', 'observation_updated', 'species_changed')
    kind = models.CharField('סוג', max_length=30, choices=Kind.choices, db_index=True)
    created_at = models.DateTimeField('זמן', default=timezone.now, db_index=True)
    public = models.BooleanField('מוצג בדף החדשות', default=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                             verbose_name='משתמש / צלם')
    sample = models.ForeignKey('Sample', null=True, blank=True, on_delete=models.SET_NULL, related_name='+', verbose_name='תצפית')
    sample_transfer_id = models.UUIDField(null=True, blank=True, db_index=True)
    species = models.ForeignKey(Species, null=True, blank=True, on_delete=models.SET_NULL, related_name='+', verbose_name='מין')
    species_area = models.ForeignKey('SpeciesArea', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    country = models.ForeignKey(Country, null=True, blank=True, on_delete=models.SET_NULL, related_name='+', verbose_name='מדינה')
    sea = models.ForeignKey(Sea, null=True, blank=True, on_delete=models.SET_NULL, related_name='+', verbose_name='ים')
    name = models.CharField('שם (בזמן האירוע)', max_length=300, blank=True)
    old_name = models.CharField('שם קודם', max_length=300, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    count = models.PositiveIntegerField('מספר עדכונים', default=1)
    class Meta:
        ordering = ['-created_at', '-pk']
        verbose_name = 'אירוע ביומן הפעילות'; verbose_name_plural = 'יומן פעילות'
    def __str__(self): return f'{self.get_kind_display()} · {self.name} · {self.created_at:%Y-%m-%d %H:%M}'


class NewsPost(models.Model):
    """A message the manager writes for the /news/ page: site developments, instructions, a planned dive trip or
    general news. Written in the admin of the site it should appear on (it does not travel between environments)."""
    class Kind(models.TextChoices):
        NEWS = 'news', 'חדשות'
        DEVELOPMENT = 'development', 'פיתוח באתר'
        INSTRUCTIONS = 'instructions', 'הוראות והדרכה'
        TRIP = 'trip', 'מסע צלילה מתוכנן'
    kind = models.CharField('סוג', max_length=20, choices=Kind.choices, default=Kind.NEWS)
    title_he = models.CharField('כותרת (עברית)', max_length=200)
    title_en = models.CharField('כותרת (אנגלית)', max_length=200, blank=True)
    body_he = models.TextField('תוכן (עברית)', blank=True, help_text='**מודגש**, [טקסט](קישור), - רשימה, שורה ריקה = פסקה חדשה.')
    body_en = models.TextField('תוכן (אנגלית)', blank=True)
    published_on = models.DateField('תאריך פרסום', default=date.today)
    trip_start = models.DateField('תחילת המסע', null=True, blank=True, help_text='למסע מתוכנן: מוצג ברשימת המסעות המתוכננים עד סיומו.')
    trip_end = models.DateField('סיום המסע', null=True, blank=True)
    pinned = models.BooleanField('נעוץ בראש הדף', default=False)
    is_published = models.BooleanField('מפורסם', default=True)
    class Meta:
        ordering = ['-pinned', '-published_on', '-pk']
        verbose_name = 'הודעה בדף החדשות'; verbose_name_plural = 'הודעות בדף החדשות'
    def __str__(self): return self.title_he
    def title(self, lang): return (self.title_en or self.title_he) if lang == 'en' else (self.title_he or self.title_en)
    def body(self, lang): return (self.body_en or self.body_he) if lang == 'en' else (self.body_he or self.body_en)
    def clean(self):
        super().clean()
        if self.trip_start and self.trip_end and self.trip_end < self.trip_start:
            raise ValidationError({'trip_end': 'סיום המסע לפני תחילתו.'})


class DailyPageView(models.Model):
    """Page views of one public page on one day (the visit counter, activity.VisitCounterMiddleware)."""
    day = models.DateField(db_index=True)
    path = models.CharField(max_length=300)
    views = models.PositiveIntegerField(default=0)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['day', 'path'], name='unique_daily_page_view')]
        verbose_name = 'צפיות בדף ביום'; verbose_name_plural = 'צפיות בדפים'


class DailyVisitor(models.Model):
    """One anonymous visitor on one day: a salted hash of the day, IP and browser -- not reversible to an address and
    different every day, so visitors are counted per day without being followed."""
    day = models.DateField(db_index=True)
    key = models.CharField(max_length=64)
    # Where the visitor came from -- the two-letter country code only, '' when unknown (geo.country_of) -- and how
    # many pages they viewed that day: the /news/ page's visitors by country.
    country = models.CharField('מדינה', max_length=2, blank=True, default='')
    views = models.PositiveIntegerField('צפיות', default=0)
    # The time of the visitor's latest page that day (the /news/ page's last visit per country); empty on older rows.
    last_seen = models.DateTimeField('כניסה אחרונה', null=True, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['day', 'key'], name='unique_daily_visitor')]
        verbose_name = 'מבקר ביום'; verbose_name_plural = 'מבקרים'


from . import activity  # noqa: E402,F401  (connects the activity-log signals)


class ForumMessage(models.Model):
    """One message in the observations forum (/forum/, forum.py): criticism, remarks, planning and discussion about one
    observation -- a species observation, a dive-trip collection, and so on. Every message belongs to an observation.

    The discussion's manager is the observation's owner (its photographer). A message is either for everyone -- then
    anyone, signed in or not, can read it -- or for the discussion's manager only: then only its writer, the discussion's
    manager and the site managers see it. Writing needs an account.
    Messages travel between the Mac and the live site with the table transfer (forum_transfer.py), matched by
    `transfer_id`; the observation by its own transfer_id and the writer by username."""
    observation = models.ForeignKey('Sample', on_delete=models.CASCADE, related_name='forum_messages', verbose_name='תצפית')
    created_at = models.DateTimeField('תאריך ושעה', default=timezone.now, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='forum_messages', verbose_name='משתמש')
    manager_only = models.BooleanField('רק למנהל הדיון', default=False,
                                       help_text='ההודעה גלויה רק לכותב, לבעל התצפית (מנהל הדיון) ולמנהלי האתר.')
    subject = models.CharField('נושא', max_length=200, blank=True)
    text = models.TextField('טקסט')
    deleted_at = models.DateTimeField('נמחקה', null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                                   verbose_name='נמחקה על ידי')
    # The same in both environments: the table transfer's key (forum_transfer.py).
    transfer_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    class Meta:
        ordering = ['-created_at', '-pk']
        verbose_name = 'הודעה בפורום'; verbose_name_plural = 'פורום תצפיות'
    def __str__(self): return f'{self.subject or self.text[:50]} · {self.created_at:%Y-%m-%d %H:%M}'
    @property
    def discussion_manager(self):
        """The observation's owner."""
        return self.observation.owner


class IdentificationIssue(models.Model):
    """A row in the identification-issues table (/admin/identification-issues/, identification_issues.py): a report or
    an error found in how an observation's species was identified or classified -- the manager's worklist and the basis
    for checking and researching identification and classification problems.

    Kinds (`kind`) and the fields each one uses besides the observation / species and the notes:
    - duplicate: two observations, or the same photo, identified as different species -> `second_observation` /
      `second_species`.
    - range: a species observed in an area outside its known range -> `native_range` (the range, else in the notes).
    - misidentified: the species was identified wrongly -> `corrected_species`.
    - worms_name: the genus or species name changed in WoRMS -> `corrected_name`.
    - classification: a classification that differs from WoRMS because of other research -> `research_link`.
    - book_edition: a name to update by the 3rd edition of Gosliner, Valdés & Behrens (2026) -- an undescribed
      species ("Genus sp. N") whose number or genus changed since the 2nd edition (2018) -> `corrected_name`.
      The site's order of authority: WoRMS first, then the 3rd edition, then the 2nd edition or other publications.
    - other: a report from a member or anything else.
    The manager adds, edits and removes rows and marks a priority; `opened_on` / `fixed_on` date the issue (marking it
    fixed fills `fixed_on` with today when it is empty). Every reference is kept loose (SET_NULL): a deleted or merged
    observation / species leaves the issue in place. The table travels between the Mac and the live site with the table
    transfer (table `identissues`, identification_issue_transfer.py), matched by `transfer_id`."""
    class Kind(models.TextChoices):
        DUPLICATE = 'duplicate', 'תצפיות או תמונות זהות שהוגדרו כמינים שונים'
        RANGE = 'range', 'מין מחוץ לאזור התפוצה שלו'
        MISIDENTIFIED = 'misidentified', 'הגדרה שגויה של המין'
        WORMS_NAME = 'worms_name', 'תיקון שם הסוג או המין לפי WoRMS'
        CLASSIFICATION = 'classification', 'מיון מנוגד ל-WoRMS על פי מחקרים אחרים'
        BOOK_EDITION = 'book_edition', 'עדכון שם לפי המהדורה השלישית של Gosliner et al.'
        OTHER = 'other', 'פנייה / אחר'
    class Status(models.TextChoices):
        OPEN = 'open', 'פתוחה'
        CHECKING = 'checking', 'בבדיקה'
        DECIDED = 'decided', 'הוחלט — ממתין לתיקון'
        FIXED = 'fixed', 'טופלה'
        REJECTED = 'rejected', 'נדחתה (אינה שגיאה)'
    class Priority(models.IntegerChoices):
        HIGH = 1, 'גבוהה'
        MEDIUM = 2, 'בינונית'
        LOW = 3, 'נמוכה'
    kind = models.CharField('סוג התקלה', max_length=20, choices=Kind.choices)
    status = models.CharField('מצב', max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    priority = models.PositiveSmallIntegerField('עדיפות', choices=Priority.choices, default=Priority.MEDIUM)
    opened_on = models.DateField('תאריך פתיחה', default=timezone.localdate)
    fixed_on = models.DateField('תאריך תיקון', null=True, blank=True)
    observation = models.ForeignKey('Sample', null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='identification_issues', verbose_name='תצפית')
    species = models.ForeignKey('Species', null=True, blank=True, on_delete=models.SET_NULL, related_name='+', verbose_name='מין')
    second_observation = models.ForeignKey('Sample', null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                                           verbose_name='תצפית שנייה')
    second_species = models.ForeignKey('Species', null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                                       verbose_name='מין שני')
    corrected_species = models.ForeignKey('Species', null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                                          verbose_name='מין מתוקן')
    corrected_name = models.CharField('שם סוג / מין מתוקן', max_length=200, blank=True)
    native_range = models.CharField('אזור התפוצה', max_length=300, blank=True)
    research_link = models.URLField('קישור למחקר', max_length=500, blank=True)
    reporter = models.CharField('מקור הפנייה', max_length=200, blank=True, help_text='מי דיווח או איך התגלתה התקלה.')
    notes = models.TextField('הערות', blank=True)
    # The work on an issue (identification_issues.py): first it is reviewed against the most authoritative sources and
    # other observations -- Claude's recommendation, then the owner's decision and the work it needs (state "decided");
    # then, by priority, the media and the observations are fixed, the site updated, each action marked done, and the
    # issue is closed as handled ("fixed").
    recommendation = models.TextField('המלצה (לאחר בחינה)', blank=True,
        help_text='בחינת הזיהוי מול המקורות המוסמכים, תצפיות אחרות וספרים — והמלצה לתיקון.')
    decision = models.TextField('החלטה', blank=True, help_text='מה הוחלט לעשות, אחרי הבחינה.')
    class Action(models.TextChoices):
        NONE = '', '—'
        NEEDED = 'needed', 'נדרש'
        DONE = 'done', 'בוצע'
    action_video = models.CharField('עריכת סרטון YouTube', max_length=6, choices=Action.choices, blank=True, default='')
    action_photo = models.CharField('עריכת התמונה (כיתוב)', max_length=6, choices=Action.choices, blank=True, default='')
    action_observation = models.CharField('עדכון התצפית באתר (מין / פרטים)', max_length=6, choices=Action.choices, blank=True, default='')
    action_delete = models.CharField('מחיקת תצפית', max_length=6, choices=Action.choices, blank=True, default='')
    action_catalog = models.CharField('תיקון בקטלוג (שם, מחבר, טקסטים)', max_length=6, choices=Action.choices, blank=True, default='')
    ACTION_FIELDS = ('action_video', 'action_photo', 'action_observation', 'action_delete', 'action_catalog')
    @property
    def actions(self):
        """[(label, state)] of the work this issue needs, in order."""
        return [(self._meta.get_field(f).verbose_name, getattr(self, f)) for f in self.ACTION_FIELDS if getattr(self, f)]
    @property
    def actions_pending(self):
        return [label for label, state in self.actions if state == self.Action.NEEDED]
    created_at = models.DateTimeField('נוצרה', default=timezone.now)
    updated_at = models.DateTimeField('עודכנה', default=timezone.now)
    # The same in both environments: the table transfer's key (identification_issue_transfer.py).
    transfer_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    class Meta:
        db_table = 'identification_issues'
        ordering = ['priority', 'pk']
        verbose_name = 'בעיית זיהוי'; verbose_name_plural = 'בעיות זיהוי'
    def __str__(self):
        name = self.species.scientific_name if self.species_id else (self.observation.taxon_name if self.observation_id else '')
        return f'{self.get_kind_display()} · {name}' if name else self.get_kind_display()
    @property
    def is_active(self):
        return self.status in (self.Status.OPEN, self.Status.CHECKING, self.Status.DECIDED)
    def clean(self):
        errors = {}
        if self.kind == self.Kind.DUPLICATE and not (self.second_observation_id or self.second_species_id):
            errors['second_observation'] = 'בתקלה מסוג "תצפיות זהות" יש לציין תצפית שנייה או מין שני.'
        if self.observation_id and self.observation_id == self.second_observation_id:
            errors['second_observation'] = 'התצפית השנייה זהה לתצפית הראשונה.'
        if self.fixed_on and self.opened_on and self.fixed_on < self.opened_on:
            errors['fixed_on'] = 'תאריך התיקון מוקדם מתאריך הפתיחה.'
        if self.status == self.Status.FIXED and self.actions_pending:
            errors['status'] = 'לפני סימון "טופלה" יש לסמן כבוצעו: ' + ', '.join(self.actions_pending) + '.'
        if errors:
            raise ValidationError(errors)
    def save(self, *args, **kwargs):
        # The species follows the observation when only the observation was given (so a list sorted or searched by
        # species keeps the name the observation had when the issue was opened).
        if self.observation_id and not self.species_id and self.observation.species_id:
            self.species_id = self.observation.species_id
        if self.second_observation_id and not self.second_species_id and self.second_observation.species_id:
            self.second_species_id = self.second_observation.species_id
        if self.status == self.Status.FIXED and not self.fixed_on:
            self.fixed_on = timezone.localdate()
        super().save(*args, **kwargs)


class DiscussionTopic(models.Model):
    """A row in the "topics for discussion" table (/admin/discussion-topics/, discussion_topics.py): a taxonomic question
    on which the sources disagree -- above all where the 3rd edition of Gosliner, Valdés & Behrens (2026) departs from
    WoRMS -- with each source's treatment, the site's current treatment and the decision taken.

    The site's order of authority is WoRMS first, then the 3rd edition, then the 2nd edition (2018) or other
    publications; a topic records a disagreement and the reasoning, it changes nothing in the catalogue by itself.
    The table travels between the Mac and the live site with the table transfer (table `discussions`,
    discussion_topic_transfer.py), matched by `transfer_id`."""
    class Rank(models.TextChoices):
        ORDER = 'order', 'סדרה ומעלה'
        FAMILY = 'family', 'משפחה'
        GENUS = 'genus', 'סוג'
        SPECIES = 'species', 'מין'
        OTHER = 'other', 'אחר'
    class Status(models.TextChoices):
        OPEN = 'open', 'פתוח לדיון'
        DECIDED = 'decided', 'הוחלט'
        CLOSED = 'closed', 'נסגר'
    topic = models.CharField('נושא', max_length=200)
    rank = models.CharField('דרגה', max_length=10, choices=Rank.choices, default=Rank.OTHER)
    status = models.CharField('מצב', max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    priority = models.PositiveSmallIntegerField('עדיפות', choices=IdentificationIssue.Priority.choices,
                                                default=IdentificationIssue.Priority.MEDIUM)
    opened_on = models.DateField('תאריך פתיחה', default=timezone.localdate)
    book_treatment = models.TextField('במהדורה השלישית (Gosliner et al. 2026)', blank=True)
    worms_treatment = models.TextField('ב-WoRMS', blank=True)
    site_treatment = models.TextField('באתר כיום', blank=True)
    decision = models.TextField('החלטה', blank=True)
    sources = models.TextField('מקורות', blank=True)
    worms_link = models.URLField('קישור ל-WoRMS', max_length=500, blank=True)
    notes = models.TextField('הערות', blank=True)
    created_at = models.DateTimeField('נוצר', default=timezone.now)
    updated_at = models.DateTimeField('עודכן', default=timezone.now)
    # The same in both environments: the table transfer's key (discussion_topic_transfer.py).
    transfer_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    class Meta:
        db_table = 'discussion_topics'
        ordering = ['priority', 'topic', 'pk']
        verbose_name = 'נושא לדיון'; verbose_name_plural = 'נושאים לדיון'
    def __str__(self):
        return self.topic
    @property
    def is_open(self):
        return self.status == self.Status.OPEN


# --- the macro diving partners list (views.partners) and the "Macro diver" group ---------------------------------------
# A member is listed when they ticked "interested in finding macro diving partners" (Profile.macro_diver) and "show my
# profile to members", and belong to the "Macro diver" group. The tick and the group follow each other both ways: the
# profile form adds / removes the group, and a manager who removes someone from the group in the admin (or adds them)
# unticks (ticks) their profile -- so removing a member from the group takes them off the list.
MACRO_DIVER_GROUP = 'Macro diver'


def _sync_macro_diver(sender, instance, action, reverse, model, pk_set, **kwargs):
    from django.contrib.auth.models import Group
    if action not in ('post_add', 'post_remove', 'pre_clear'):
        return
    if not reverse:          # user.groups.add/remove/clear(...): instance is the user, pk_set group ids
        group = Group.objects.filter(name=MACRO_DIVER_GROUP).first()
        if group is None:
            return
        if action == 'pre_clear':
            if instance.groups.filter(pk=group.pk).exists():
                Profile.objects.filter(user=instance).update(macro_diver=False)
            return
        if group.pk not in (pk_set or ()):
            return
        users = [instance.pk]
    else:                    # group.user_set.add/remove/clear(...): instance is the group, pk_set user ids
        if instance.name != MACRO_DIVER_GROUP:
            return
        users = list(instance.user_set.values_list('pk', flat=True)) if action == 'pre_clear' else list(pk_set or ())
    on = action == 'post_add'
    for user_id in users:
        profile, _ = Profile.objects.get_or_create(user_id=user_id)
        if profile.macro_diver != on:
            Profile.objects.filter(pk=profile.pk).update(macro_diver=on)


def _connect_macro_diver_sync():
    from django.contrib.auth.models import User
    models.signals.m2m_changed.connect(_sync_macro_diver, sender=User.groups.through, dispatch_uid='sync_macro_diver')


_connect_macro_diver_sync()


class MediaRating(models.Model):
    """One visitor's stars (1-5) for an observation's photo or video (ratings.py). A signed-in member is his user;
    a guest is the random id in his browser's rating cookie (ratings.RATER_COOKIE). The observation's photographer
    rating his own observation is not a row here: it is Sample.photographer_*_rating. Per environment (never
    transferred)."""
    class Media(models.TextChoices):
        IMAGE = 'image', 'תמונה'
        VIDEO = 'video', 'סרטון'
    sample = models.ForeignKey(Sample, on_delete=models.CASCADE, related_name='ratings', verbose_name='תצפית')
    media = models.CharField('מדיה', max_length=5, choices=Media.choices)
    stars = models.PositiveSmallIntegerField('כוכבים', validators=[MinValueValidator(1), MaxValueValidator(5)])
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name='media_ratings', verbose_name='משתמש')
    visitor = models.CharField('מזהה אורח', max_length=32, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'דירוג מדיה'; verbose_name_plural = 'דירוגי מדיה'
        constraints = [
            models.UniqueConstraint(fields=['sample', 'media', 'user'], condition=models.Q(user__isnull=False), name='unique_media_rating_user'),
            models.UniqueConstraint(fields=['sample', 'media', 'visitor'], condition=~models.Q(visitor=''), name='unique_media_rating_visitor'),
            models.CheckConstraint(condition=models.Q(user__isnull=False, visitor='') | models.Q(user__isnull=True) & ~models.Q(visitor=''),
                                   name='media_rating_one_rater'),
        ]

    def __str__(self): return f'{self.sample_id} {self.media} {self.stars}'
