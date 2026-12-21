"""/admin/species-change/ -- the routine change of an observation's species, in one place (managers only).

The owner often finds, after checking a book, that an observation is another species ("Sagaminopteron
nigropunctatum" is in fact the 3rd edition's "Sagaminopteron sp. 3"). The tool does the whole change in place -- the
same observation row and transfer id, as the rules require -- and says what is left for the other environment:

1. find the observation by species name and / or dive trip (place, photographer, date) and pick it;
2. type the new name; a name not in the catalogue is added on the spot (its genus must be known; an author for a
   described species, or for an undescribed "sp. N" the source of its number, e.g. "NSSI-3 Gosliner, Valdés &
   Behrens, 2026", with the pages it is on there);
3. optionally cf. / aff. and a variant letter (only for several undescribed forms not in any book);
4. a new photo with the updated label, or the current one kept under the new species' file name;
5. save: one backup, one transaction; Sample.save_reviewed() moves the observation to its card and, when the old card
   is left empty, records its address as leading to the new card for good (SpeciesRedirect, species_redirects.py) --
   no 404, ever;
6. the log below lists every change with the steps for the other environment. There, the same change arrives with the
   ordinary table transfer (species if the name is new, then samples, then speciesareas) and the photo with the image
   tool; the samples transfer records the same redirect on its own (table_transfer.apply).

A conflict -- the trip already has an observation of the new species -- is not resolved here: the edit form offers
the merge / remove choice for it."""
from django import forms
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse

from .forms import SampleForm, SpeciesQuickForm
from .models import (Article, DiveTrip, IdentificationQualifier, Sample, Species, SpeciesArea, SpeciesChange, SpeciesPublicationName,
                     SpeciesRedirect, TaxonGenus, split_undetermined_variant)


class SpeciesChangeForm(forms.Form):
    new_name = forms.CharField(max_length=200, label='השם החדש',
                               help_text='שם מלא, למשל Sagaminopteron sp. 3 או Elysia marginata, בלי מחבר.')
    qualifier = forms.ChoiceField(required=False, label='סימון זהות לא ודאית')
    variant = forms.CharField(required=False, max_length=10, label='אות למין לא מזוהה',
                              help_text='רק כשיש באתר כמה מינים שלא נמצאו באף ספר (sp. A, sp. B). אחרת להשאיר ריק.')
    author = forms.CharField(required=False, max_length=200, label='מחבר ושנה (למין חדש בקטלוג)',
                             help_text='למין מתואר, למשל Carlson & Hoff, 1973. ל-sp. ממוספר להשאיר ריק ולבחור מקור.')
    name_source = forms.ChoiceField(required=False, label='מקור המספר (למין sp. חדש בקטלוג)')
    pages = forms.CharField(required=False, max_length=40, label='עמודים במקור', help_text='למשל 432 או 432-433.')
    image = forms.ImageField(required=False, label='תמונה עם הכיתוב המעודכן',
                             help_text='אם לא מעלים — התמונה הנוכחית נשארת ונשמרת בשם הקובץ של המין החדש (וצריך לשנות את הכיתוב בה).')

    def __init__(self, sample, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.sample = sample
        self.fields['qualifier'].choices = [('', '—')] + [(q.code, q.code) for q in IdentificationQualifier.objects.order_by('code')]
        refs = (Article.objects.exclude(short_ref='').order_by('short_ref').values_list('short_ref', flat=True).distinct())
        self.fields['name_source'].choices = [('', '—')] + [(r, r) for r in refs]
        self.new_species = None        # the SpeciesQuickForm data for a name the catalogue lacks

    def clean(self):
        data = super().clean()
        name = ' '.join((data.get('new_name') or '').split())
        if not name:
            return data
        text, letter = split_undetermined_variant(name)
        variant = (data.get('variant') or '').strip() or letter
        species = Species.find_by_name(text)
        if species is None:
            genus, _, epithet = text.partition(' ')
            if not TaxonGenus.objects.filter(name__iexact=genus).exclude(family=None).exists():
                self.add_error('new_name', 'הסוג לא מוכר בקטלוג — יש להוסיף את המין דרך "הוספת מין חדש" בטופס התצפית.')
                return data
            quick = SpeciesQuickForm({'genus': genus, 'species': epithet, 'author': data.get('author', '')})
            if not quick.is_valid():
                for errors in quick.errors.values():
                    for error in errors: self.add_error('new_name' if 'author' not in error else 'author', error)
                return data
            if data.get('pages') and not data.get('name_source'):
                self.add_error('name_source', 'לעמודים יש לבחור את המקור.')
            self.new_species = quick
        sample = self.sample
        if species is not None and (species.pk, variant) == (sample.species_id, sample.undetermined_variant) \
                and (data.get('qualifier') or '') == sample.identification_qualifier:
            self.add_error('new_name', 'זה כבר המין של התצפית.')
        if species is not None and sample.trip_id:
            other = Sample.objects.filter(kind=Sample.Kind.SPECIES, species=species, trip_id=sample.trip_id,
                                          undetermined_variant=variant, deleted_at__isnull=True).exclude(pk=sample.pk).first()
            if other is not None:
                self.add_error('new_name', f'במסע הזה כבר יש תצפית של המין ({other}, #{other.pk}). '
                                           'לאיחוד או להסרה יש להשתמש בטופס עריכת התצפית.')
        if data.get('image'):
            try:
                probe = SampleForm(); probe.cleaned_data = {'image': data['image']}
                data['image_content'] = probe.clean_image()
            except ValidationError as exc:
                self.add_error('image', exc)
        data.update(species=species, variant=variant, text=text)
        return data


def _area_slug(sample):
    identity = sample.gallery_identity()
    if not identity:
        return ''
    keys = ('species_id', 'country_id', 'sea_id', 'undetermined_variant')
    area = SpeciesArea.objects.filter(**dict(zip(keys, identity))).first()
    return area.slug if area and area.slug else ''


def log_form_change(sample, old_name, old_slug, photo, user=None):
    """A species change made in the observation edit form (views.edit), or folded into another observation there,
    goes into the same log as the tool's, with its steps for the other environment. `new_species`: the species has no
    other observation -- probably just added to the catalogue, so the species table is worth transferring."""
    if sample is None or not sample.species_id:
        return None
    others = Sample.objects.filter(species_id=sample.species_id, deleted_at__isnull=True).exclude(pk=sample.pk).exists()
    return SpeciesChange.objects.create(
        sample=sample, sample_transfer_id=sample.transfer_id, old_name=old_name, new_name=sample.taxon_label,
        old_slug=old_slug, new_slug=_area_slug(sample), new_species=not others, photo=photo, created_by=user)


def apply_change(sample, data, user=None, new_species_form=None):
    """Change `sample`'s species in place (see the module docstring). Returns the SpeciesChange log row."""
    from .media_transfer import delete_image_if_unused, save_images
    from .table_transfer import create_backup
    create_backup()
    old_name, old_slug = sample.taxon_label, _area_slug(sample)
    old_image = sample.image.name if sample.image and not sample.gallery_source_id else ''
    written = ''
    try:
        with transaction.atomic():
            species, created = data.get('species'), False
            if species is None:
                species = new_species_form.save(); created = True
                source = data.get('name_source') or ''
                if source:
                    Species.objects.filter(pk=species.pk).update(name_source=source)
                    article = Article.objects.filter(short_ref=source).first()
                    if article is not None:
                        SpeciesPublicationName.objects.get_or_create(
                            species=species, article=article,
                            defaults={'name': species.scientific_name, 'pages': (data.get('pages') or '').strip()})
                        article.species.add(species)
                species.refresh_from_db()
            sample.species = species
            sample.identification_qualifier = data.get('qualifier') or ''
            sample.undetermined_variant = data.get('variant') or ''
            sample.genus = species.genus or sample.genus
            sample.family = species.family or sample.family
            sample.order = species.order or sample.order
            raw, photo = None, ''
            if data.get('image_content') is not None:
                raw, photo = data['image_content'].read(), 'new'
            elif old_image:
                with sample.image.open('rb') as handle: raw = handle.read()
                photo = 'kept'
            if raw is not None:
                name = sample.canonical_image_name()
                if photo == 'new' or name != old_image:
                    save_images({name: raw}); written = name
                sample.image = name; sample.gallery_source = None
            sample.save_reviewed()
            log = SpeciesChange.objects.create(
                sample=sample, sample_transfer_id=sample.transfer_id, old_name=old_name, new_name=sample.taxon_label,
                old_slug=old_slug, new_slug=_area_slug(sample), new_species=created, photo=photo, created_by=user)
    except Exception:
        if written and written != old_image: delete_image_if_unused(written)
        raise
    if old_image and old_image != sample.image.name:
        delete_image_if_unused(old_image)
    return log


@staff_member_required
def species_change(request):
    if not request.user.is_superuser: raise PermissionDenied
    sample, form = None, None
    number = request.POST.get('sample') or request.GET.get('sample') or ''
    if number.strip().lstrip('#').isdigit():
        sample = Sample.objects.select_related('species', 'trip').filter(
            pk=int(number.strip().lstrip('#')), deleted_at__isnull=True).first()
        if sample is None:
            messages.error(request, f'אין תצפית פעילה במספר {number}.')
        elif sample.kind != Sample.Kind.SPECIES:
            messages.error(request, 'הכלי מיועד לתצפיות של מין.'); sample = None
    if sample is not None:
        form = SpeciesChangeForm(sample, request.POST or None, request.FILES or None) if request.method == 'POST' \
            else SpeciesChangeForm(sample, initial={'qualifier': sample.identification_qualifier})
        if request.method == 'POST' and form.is_valid():
            try:
                log = apply_change(sample, form.cleaned_data, request.user, form.new_species)
            except ValidationError as exc:
                for message in exc.messages: form.add_error(None, message)
            else:
                messages.success(request, f'#{sample.pk}: {log.old_name} → {log.new_name}.')
                return redirect(f'{reverse("species-change")}#change-{log.pk}')
    # finding the observation: by species name and / or dive trip, never by its number
    query = ' '.join((request.GET.get('q') or '').split())
    trip_code = (request.GET.get('trip') or '').strip()
    found = None
    if sample is None and (query or trip_code):
        found = (Sample.objects.filter(kind=Sample.Kind.SPECIES, deleted_at__isnull=True, species__isnull=False)
                 .select_related('species', 'trip', 'trip__country', 'trip__region', 'site', 'owner')
                 .order_by('species__scientific_name', '-trip__year', '-trip__month', 'trip__code'))
        for word in query.split():
            found = found.filter(species__scientific_name__icontains=word)
        if trip_code:
            found = found.filter(trip__code=trip_code)
        found = list(found[:80])
    trips = (DiveTrip.objects.filter(samples__kind=Sample.Kind.SPECIES, samples__deleted_at__isnull=True).distinct()
             .select_related('country', 'region').order_by('-year', '-month', 'title'))
    observed = (Species.objects.filter(sample__kind=Sample.Kind.SPECIES, sample__deleted_at__isnull=True).distinct()
                .order_by('scientific_name').values_list('scientific_name', flat=True))
    redirects = {r.old_slug: r for r in SpeciesRedirect.objects.all()}
    changes = list(SpeciesChange.objects.select_related('sample__trip')[:50])
    for change in changes:
        change.redirect = redirects.get(change.old_slug)
    return render(request, 'observations/species_change.html', {
        'found': found, 'q': query, 'trip_code': trip_code, 'trips': trips, 'observed': list(observed),
        'sample': sample, 'form': form, 'card': _area_slug(sample) if sample else '',
        'changes': changes, 'redirects': list(redirects.values())[:100],
        'species_options': list(Species.objects.order_by('scientific_name').values_list('scientific_name', flat=True))})
