"""Reviewed, additive reference-table transfer. Never uses source database PKs."""
import hashlib
import json
import sqlite3
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from .models import Country, Sea, Region, Site, Species, Sample, DiveTrip, SpeciesArea, IdentificationQualifier, LifeStage, youtube_id
from django.contrib.auth import get_user_model
from .account_transfer import ACCOUNT_TABLES, account_row, account_plan
from .models import TaxonOrder, TaxonFamily, TaxonGenus
from .taxon_transfer import TAXON_TABLES, taxon_plan
from .models import ForumMessage
from .forum_transfer import FORUM_FIELDS, forum_plan, forum_row
from .models import IdentificationIssue
from .identification_issue_transfer import ISSUE_FIELDS, issue_plan, issue_row
from .models import DiscussionTopic
from .discussion_topic_transfer import TOPIC_FIELDS, topic_plan, topic_row

# Ordered to match the actual transfer dependency chain (see TABLE-TRANSFER.md): each table
# only ever references ones earlier in this dict, so exporting/importing in this order (as
# both the table-transfer page and the releases page now show it) never hits a missing
# reference. Samples must go after everything they can reference, and speciesareas must go
# last of all -- it references a Sample (defining_sample) on top of species/country/sea, so
# it can only be imported once the environment's own Samples are already in place.
TABLES = {'groups': ACCOUNT_TABLES['groups'], 'users': ACCOUNT_TABLES['users'],
          'countries': (Country,['name','name_en']), 'seas': (Sea,['name','name_en']),
          'regions': (Region,['name','name_en','country','sea']), 'sites': (Site,['name','name_en','region']),
          'profiles': ACCOUNT_TABLES['profiles'],
          'orders': TAXON_TABLES['orders'][::2], 'families': TAXON_TABLES['families'][::2], 'genera': TAXON_TABLES['genera'][::2],
          'species': (Species, ['scientific_name','name_he','name_en','source_id','genus','species','author','order','family','superfamily','accepted_genus','accepted_species','common_name','transliteration','language','formatted_author','distribution','phylogenetic_order','full_species_name_with_order','reference_author','is_migrant','habitat','food','first_observed_year','last_observed_year','size_from','size_to','size_max','description_he','description_en','link','reference_link',
                                'habitat_en','food_en','identification_he','identification_en','similar_species_he','similar_species_en',
                                'native_range_he','native_range_en','depth_min','depth_max','introduction_route_he','introduction_route_en',
                                'med_status_he','med_status_en','first_record_place_he','first_record_place_en',
                                'last_record_place_he','last_record_place_en','sources','name_source','original_genus']),
          'trips': (DiveTrip, ['code','title','source_sort','year','month','start_day','duration_days','country','region','site','country_name','region_name','reserve','sea_name','species_count','source_metadata','kind','description_he','description_en','link','local_video_folder','summary_trip','spotter']),
          'qualifiers': (IdentificationQualifier,['code','name','name_en']), 'lifestages': (LifeStage,['code','name','name_en']),
          'samples': (Sample, ['title','title_en','kind','trip','owner','order','family','genus','species','identification_qualifier','life_stage','site','species_other','undetermined_variant','site_other','day','depth','video_url','video_url_en','status','source_id','gallery_order','source_metadata','transfer_id','image','gallery_source','note_he','note_en','local_video_file','drive_video_id','spotter']),
          'speciesareas': (SpeciesArea, ['species','country','sea','undetermined_variant','defining_sample','note_he','note_en','chosen_sample']),
          # the observations forum's conversations (forum_transfer.py): after Users and Samples, which they refer to
          'forum': (ForumMessage, FORUM_FIELDS),
          # the identification-issues worklist (identification_issue_transfer.py): after Samples and species
          'identissues': (IdentificationIssue, ISSUE_FIELDS),
          # the topics for discussion (discussion_topic_transfer.py): no references
          'discussions': (DiscussionTopic, TOPIC_FIELDS)}
# Fields a file exported before they existed may lack: the target then keeps its own values.
NOTE_FIELDS = ('note_he', 'note_en')
# The manager's chosen main observation, added later still: a row without it keeps the target's choice.
AREA_CHOICE_FIELDS = ('chosen_sample',)
# The trip's Mac video folder (local_videos.py), added later: a trip row without it keeps the target's value.
TRIP_LOCAL_FIELDS = ('local_video_folder',)
# The trip's summary trip (DiveTrip.summary_trip, by its code), added later still: a trip row without it keeps the
# target's value. A summary trip that is new in the same file is linked after all the rows are saved.
# The trip's spotter (DiveTrip.spotter, by username) was added after it, with the same rule.
TRIP_LATER_FIELDS = TRIP_LOCAL_FIELDS + ('summary_trip', 'spotter')


def reference(obj):
    if obj is None: return None
    if isinstance(obj, Region): return {'name':obj.name,'country':obj.country.name}
    if isinstance(obj, Site): return {'name':obj.name,'region':obj.region.name,'country':obj.region.country.name}
    if isinstance(obj, Species): return obj.scientific_name
    if isinstance(obj, Sample): return str(obj.transfer_id)
    return obj.name


def row(obj, fields):
    if any(isinstance(obj, model) for model, _ in ACCOUNT_TABLES.values()):
        return account_row(obj, fields)
    if isinstance(obj, ForumMessage):
        return forum_row(obj, fields)
    if isinstance(obj, IdentificationIssue):
        return issue_row(obj, fields)
    if isinstance(obj, DiscussionTopic):
        return topic_row(obj, fields)
    if isinstance(obj, Sample):
        from .sample_transfer import sample_row
        return sample_row(obj, fields, include_deleted=True)
    result = {}
    for f in fields:
        if f in ('country','sea','region','site') or (isinstance(obj, SpeciesArea) and f in ('species','defining_sample','chosen_sample')):
            # Species' OWN 'species' field (the epithet, a plain string) shares a name with
            # SpeciesArea's 'species' FK -- only treat it as a reference on SpeciesArea itself.
            result[f] = reference(getattr(obj,f))
        elif isinstance(obj, DiveTrip) and f == 'summary_trip':
            # the summary trip by its code ('_pending_summary': one that arrives in the same file, linked after saving)
            result[f] = getattr(obj, '_pending_summary', None) or (obj.summary_trip.code if obj.summary_trip_id else None)
        elif isinstance(obj, DiveTrip) and f == 'spotter':
            result[f] = obj.spotter.get_username() if obj.spotter_id else None
        elif f == 'defining_sample':
            # Taxon rows (orders/families/genera): the sample's fixed transfer id, '' for none.
            sample = obj.defining_sample
            result[f] = str(sample.transfer_id) if sample else ''
        else:
            value = getattr(obj,f)
            # Decimal isn't JSON-native -- the real export endpoint (transfer_views.py)
            # serializes with plain json.dumps, which crashes on a raw Decimal. Stored as
            # a string, same convention as sample_transfer.sample_row's 'depth' handling.
            result[f] = str(value) if isinstance(value, Decimal) else value
    return result


def export_table(table):
    if table not in TABLES: raise ValidationError('טבלה לא נתמכת.')
    model,fields=TABLES[table]
    return {'format':'seaslugs-reference-v1','table':table,'exported_at':timezone.now().isoformat(),
            'rows':[row(obj,fields) for obj in model.objects.all().order_by('pk')]}


def fingerprint():
    # Includes dependencies so a changed country/region also invalidates a preview.
    value={name:[row(obj, fields) for obj in model.objects.order_by('pk')] for name,(model,fields) in TABLES.items()}
    value['sample_lifecycle']=list(Sample.objects.order_by('pk').values('id','deleted_at','image','updated_at'))
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()


def unique(model, **lookup):
    items=list(model.objects.filter(**lookup)[:2])
    if len(items)>1: raise ValidationError('התאמה כפולה בטבלת היעד; יש לפתור אותה לפני הייבוא.')
    return items[0] if items else None


def related(field,value,required=True):
    if value is None:
        if required: raise ValidationError(f'חסר ערך מקושר ({field}).')
        return None
    if field=='region':
        if not isinstance(value,dict) or set(value)!= {'name','country'} or not all(isinstance(v,str) for v in value.values()): raise ValidationError('מפתח אזור לא תקין.')
        obj=unique(Region,name=value['name'],country__name=value['country'])
    elif field=='site':
        if not isinstance(value,dict) or set(value)!= {'name','region','country'} or not all(isinstance(v,str) for v in value.values()): raise ValidationError('מפתח אתר לא תקין.')
        obj=unique(Site,name=value['name'],region__name=value['region'],region__country__name=value['country'])
    elif field=='species':
        if not isinstance(value,str): raise ValidationError('מפתח קשר לא תקין.')
        obj=unique(Species,scientific_name=value)
    elif field=='defining_sample':
        # Returns early (skipping the generic "missing reference" hard-fail below): the
        # sample this points at may simply not have reached this environment yet (its own
        # image is still transferred separately, one at a time) -- that must not block the
        # whole species+area from appearing over one photo that hasn't arrived. plan()
        # recomputes a locally-available fallback for this field specifically when it comes
        # back None, instead of treating None here as an error like every other reference.
        if not isinstance(value,str): raise ValidationError('מפתח קשר לא תקין.')
        return unique(Sample,transfer_id=value)
    else:
        if not isinstance(value,str): raise ValidationError('מפתח קשר לא תקין.')
        obj=unique({'country':Country,'sea':Sea}[field],name=value)
    if obj is None: raise ValidationError(f'חסר ערך מקושר ({field}: {value}). יש להעביר קודם את טבלת העזר שלו.')
    return obj


def plan(document):
    if not isinstance(document,dict) or document.get('format')!='seaslugs-reference-v1' or document.get('table') not in TABLES or not isinstance(document.get('rows'),list): raise ValidationError('קובץ העברה לא תקין או גרסה לא נתמכת.')
    if len(document['rows'])>10000: raise ValidationError('עד 10,000 רשומות בהעברה.')
    if document['table'] in ACCOUNT_TABLES:
        return account_plan(document)
    if document['table'] in TAXON_TABLES:
        return taxon_plan(document)
    if document['table'] == 'forum':
        return forum_plan(document)
    if document['table'] == 'identissues':
        return issue_plan(document)
    if document['table'] == 'discussions':
        return topic_plan(document)
    if document['table'] == 'samples':
        from .sample_transfer import sample_plan
        return sample_plan(document, TABLES['samples'][1])
    model,fields=TABLES[document['table']]
    result=[]; seen=set(); targets=set()
    if model is Species and document['rows'] and all(isinstance(r,dict) and {'scientific_name','name_he','name_en','source_id'}<=set(r)<=set(fields) and set(r)==set(document['rows'][0]) for r in document['rows']):
        fields=[f for f in fields if f in document['rows'][0]]
    for number,incoming in enumerate(document['rows'],1):
        # A species-area row from a file exported before the page notes existed has no note fields: the target keeps its own.
        older_area_row = (model is SpeciesArea and isinstance(incoming,dict) and set(incoming) < set(fields)
                          and set(fields)-set(incoming) <= set(NOTE_FIELDS)|set(AREA_CHOICE_FIELDS))
        # A trip row from a file exported before the Mac video folder / the summary trip existed: the target keeps its own.
        older_trip_row = (model is DiveTrip and isinstance(incoming,dict) and set(incoming) < set(fields)
                          and set(fields)-set(incoming) <= set(TRIP_LATER_FIELDS))
        if not isinstance(incoming,dict) or (set(incoming)!=set(fields) and not older_area_row and not older_trip_row): raise ValidationError(f'שדות לא תואמים בשורה {number}; יש לעדכן את הקוד בשתי הסביבות.')
        values={}
        pending_summary = None
        for f,v in incoming.items():
            if f in ('country','sea','region','site'): values[f]=related(f,v,required=not (model is DiveTrip))
            elif model is SpeciesArea and f == 'chosen_sample':
                # Like defining_sample, a chosen observation that hasn't reached this environment yet is simply None.
                if v is not None and not isinstance(v,str): raise ValidationError('מפתח קשר לא תקין.')
                values[f]=unique(Sample,transfer_id=v) if v else None
            elif model is SpeciesArea and f in ('species','defining_sample'):
                # Same name collision as in row() above -- only SpeciesArea's own 'species'
                # and 'defining_sample' fields are references; Species.species (the
                # epithet) is a plain string handled by the generic branch below.
                values[f]=related(f,v,required=f!='defining_sample')
            elif model is DiveTrip and f in ('year','month','start_day','duration_days','species_count'):
                if v is not None and type(v) is not int: raise ValidationError('נדרש מספר שלם: '+f)
                values[f] = v
            elif model is DiveTrip and f == 'summary_trip':
                if v is not None and not isinstance(v,str): raise ValidationError('מפתח מסע מסכם לא תקין.')
                values[f] = None
                if v:
                    target = unique(DiveTrip, code=v)
                    if target is not None and target.code != incoming.get('code'): values[f] = target
                    elif any(isinstance(r, dict) and r.get('code') == v for r in document['rows']): pending_summary = v
                    else: raise ValidationError(f'המסע המסכם {v} חסר ביעד ואינו בקובץ.')
            elif model is DiveTrip and f == 'spotter':
                if v is not None and not isinstance(v,str): raise ValidationError('מפתח ספוטר לא תקין.')
                values[f] = unique(get_user_model(), username=v) if v else None
                if v and values[f] is None: raise ValidationError(f'הספוטר {v} אינו קיים ביעד. יש להעביר קודם את טבלת המשתמשים.')
            elif model is DiveTrip and f == 'source_metadata':
                if not isinstance(v,dict): raise ValidationError('מידע מקור לא תקין.')
                values[f] = v
            elif model is Species and f == 'is_migrant':
                if not isinstance(v,bool): raise ValidationError('נדרש ערך בוליאני: is_migrant.')
                values[f] = v
            elif model is Species and f in ('first_observed_year','last_observed_year','depth_min','depth_max'):
                if v is not None and type(v) is not int: raise ValidationError('נדרש מספר שלם: '+f)
                values[f] = v
            elif model is Species and f in ('size_from','size_to','size_max'):
                if v is not None:
                    if not isinstance(v,str): raise ValidationError('נדרש ערך גודל תקין: '+f)
                    try: v = Decimal(v)
                    except InvalidOperation: raise ValidationError('נדרש ערך גודל תקין: '+f)
                values[f] = v
            elif not isinstance(v,str): raise ValidationError(f'ערך לא תקין בשורה {number}.')
            else: values[f]=v.strip()
        if model is SpeciesArea and values.get('defining_sample') is None:
            # Either the source genuinely has no defining sample, or the one it pointed at
            # (by transfer_id) hasn't reached this environment yet -- recompute the best
            # sample this environment already has for this species+area, exactly like a
            # plain samples-table transfer and a normal publish both already self-heal this
            # (see apply()'s own 'samples' branch and Sample.save_reviewed()), rather than
            # leaving the row with no photo at all.
            values['defining_sample'] = SpeciesArea.pick_defining_sample(
                values['species'].pk, values['country'].pk, values['sea'].pk, values['undetermined_variant'])
        if model is Species:
            source=unique(model,source_id=values['source_id']) if values['source_id'] else None
            named=unique(model,scientific_name=values['scientific_name'])
            if source and named and source.pk!=named.pk: raise ValidationError('מזהה המקור והשם המדעי מצביעים על מינים שונים.')
            obj=source or named
            if obj and obj.source_id and values['source_id']!=obj.source_id: raise ValidationError('מזהי מקור שונים עבור אותו מין; נדרשת התאמה ידנית.')
            identity=values['source_id'] or values['scientific_name']
        elif model is DiveTrip:
            obj=unique(model,code=values['code'])
            identity=values['code']
        elif model is SpeciesArea:
            lookup={'species':values['species'],'country':values['country'],'sea':values['sea'],'undetermined_variant':values['undetermined_variant']}
            obj=unique(model,**lookup)
            identity=json.dumps({'species':values['species'].scientific_name,'country':values['country'].name,
                                  'sea':values['sea'].name,'undetermined_variant':values['undetermined_variant']},sort_keys=True)
        else:
            # reference tables of sample markers are keyed by their abbreviation, the rest by name
            lookup={'code':values['code']} if model in (IdentificationQualifier,LifeStage) else {'name':values['name']}
            if model is Region:lookup['country']=values['country']
            if model is Site:lookup['region']=values['region']
            obj=unique(model,**lookup)
            # A site's parent can change. Match a unique same-name site in the
            # same country; never guess across countries or duplicate names.
            if obj is None and model is Site:
                matches = list(Site.objects.filter(name=values['name'], region__country=values['region'].country)[:2])
                if len(matches) == 1: obj = matches[0]
                elif matches: raise ValidationError('כמה אתרים באותו שם; יש לפתור את השיוך ידנית לפני הייבוא.')
            identity=json.dumps({k:str(v) for k,v in lookup.items()},sort_keys=True)
        if identity in seen or (obj and obj.pk in targets): raise ValidationError('הקובץ מכיל רשומות כפולות לאותו יעד.')
        seen.add(identity)
        if obj: targets.add(obj.pk)
        before=row(obj,fields) if obj else {}
        candidate=model(pk=obj.pk if obj else None,**values)
        if model is Region and obj:
            candidate.trip_code = obj.trip_code
        if model is DiveTrip and obj:
            for field in TRIP_LATER_FIELDS:
                if field not in values: setattr(candidate, field, getattr(obj, field))
        if pending_summary:
            candidate._pending_summary = pending_summary
        if model is Species and obj:
            for field in TABLES['species'][1]:
                if field not in values: setattr(candidate,field,getattr(obj,field))
        if model is SpeciesArea and obj:
            # slug isn't a transferred field (it's generated once from species+country+sea
            # and then deliberately left alone so a published species page's URL stays
            # stable) -- carry the existing one over rather than letting a plain update
            # reset it to '' and have save() mint a fresh one.
            candidate.slug = obj.slug
            for field in NOTE_FIELDS + AREA_CHOICE_FIELDS:
                if field not in values: setattr(candidate, field, getattr(obj, field))
        if obj: candidate._state.adding = False
        candidate.full_clean()
        after=row(candidate,fields)
        changes=[{'field':str(model._meta.get_field(f).verbose_name),'before':before.get(f,''),'after':after[f]} for f in fields if before.get(f)!=after[f]]
        result.append({'object':candidate,'label':str(candidate),'action':'new' if obj is None else 'update' if changes else 'same','changes':changes})
    if document.get('sync_missing'):
        if model not in (Region, Site): raise ValidationError('סנכרון מחיקות זמין רק לאזורים ולאתרי צלילה.')
        if not result: raise ValidationError('לא ניתן לסנכרן קובץ ריק; הפעולה עלולה למחוק את כל הטבלה.')
        kept = {item['object'].pk for item in result if item['object'].pk}
        candidates = [item['object'] for item in result]
        for old in model.objects.exclude(pk__in=kept):
            # Collapse pre-existing duplicate sites only when the file has one clear
            # same-name destination in the same country. Other removals require zero links.
            matches = [c for c in candidates if model is Site and c.name == old.name
                       and c.region.country_id == old.region.country_id]
            refs = reference_counts(old)
            target = matches[0] if len(matches) == 1 else None
            action = 'merge' if target else 'blocked' if refs else 'delete'
            result.append({'object': old, 'target': target, 'label': str(old), 'action': action,
                'reason': 'יש רשומות מקושרות ואין יעד חד־משמעי. נדרש שיוך ידני לפני מחיקה.' if action == 'blocked' else '',
                'changes': [{'field': 'סנכרון', 'before': reference(old),
                    'after': reference(target) if target else 'מחיקה — הרשומה אינה בקובץ'},
                    {'field': 'רשומות מקושרות', 'before': refs or 'אין', 'after': 'יועברו ליעד' if target else 'אין'}]})
    return result


def reference_counts(obj):
    """Show every reverse FK/M2M link, including protected records, before deletion."""
    return {f'{rel.related_model._meta.verbose_name_plural} ({rel.field.name})': count
            for rel in obj._meta.related_objects
            if (count := rel.related_model.objects.filter(**{rel.field.name: obj}).distinct().count())}


def merge_location(old, target):
    """Move references before deleting a duplicate; no related observations are deleted."""
    for rel in old._meta.related_objects:
        rows = rel.related_model.objects.filter(**{rel.field.name: old})
        if rel.many_to_many:
            for owner in rows:
                manager = getattr(owner, rel.field.name)
                manager.add(target)
                manager.remove(old)
        else:
            rows.update(**{rel.field.name: target})
    old.delete()


def backups_dir():
    return Path(getattr(settings, 'BACKUPS_DIR', None) or Path(settings.DATA_DIR) / 'backups')


def create_backup():
    # Backup the SQLite database, never overwrite either database file.
    root=backups_dir();root.mkdir(parents=True,exist_ok=True)
    backup=root/f'table-transfer-{timezone.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}.sqlite3'
    with sqlite3.connect(str(settings.DATABASES['default']['NAME'])) as source, sqlite3.connect(backup) as target:source.backup(target)
    backup.chmod(0o600)
    prune_backups(root)
    return backup


# Automatic backups (create_backup) are pruned after each new one: every one from the last BACKUP_KEEP_DAYS days is
# kept, and always at least the newest BACKUP_KEEP_LATEST of them. Backups saved by hand under other names
# (db-before-0086-…, before-article-import-…) are never touched.
BACKUP_PREFIX = 'table-transfer-'
BACKUP_KEEP_DAYS = 7
BACKUP_KEEP_LATEST = 5


def automatic_backups(root=None):
    root = Path(root or backups_dir())
    if not root.is_dir(): return []
    files = [p for p in root.glob(BACKUP_PREFIX + '*.sqlite3') if p.is_file() and not p.is_symlink()]
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def prune_backups(root=None, now=None):
    """Delete automatic backups older than BACKUP_KEEP_DAYS, keeping the newest BACKUP_KEEP_LATEST. Returns the deleted."""
    import time
    limit = (now or time.time()) - BACKUP_KEEP_DAYS * 86400
    deleted = []
    for path in automatic_backups(root)[BACKUP_KEEP_LATEST:]:
        if path.stat().st_mtime < limit:
            path.unlink(missing_ok=True); deleted.append(path)
    return deleted


def backups_summary(root=None):
    """(count, total bytes) of every SQLite backup in the backups folder, automatic ones and hand-made ones."""
    root = Path(root or backups_dir())
    files = [p for p in root.glob('*.sqlite3') if p.is_file() and not p.is_symlink()] if root.is_dir() else []
    auto = automatic_backups(root)
    return {'count': len(files), 'bytes': sum(p.stat().st_size for p in files), 'automatic': len(auto),
            'keep_days': BACKUP_KEEP_DAYS, 'keep_latest': BACKUP_KEEP_LATEST}


def apply(document, expected, actor=None, backup=None):
    backup = backup or create_backup()
    stale_files = []
    with transaction.atomic():
        # A write statement obtains SQLite's reservation before re-reading preview state.
        Species.objects.filter(pk=-1).update(scientific_name=F('scientific_name'))
        if fingerprint()!=expected:raise ValidationError('הנתונים השתנו מאז התצוגה המקדימה. יש ליצור תצוגה חדשה.')
        items=plan(document)
        if any(i['action'] == 'blocked' for i in items):
            raise ValidationError('הסנכרון נחסם: יש רשומות להסרה שעדיין מקושרות. יש לתקן את השיוכים ולבדוק מחדש.')
        if document['table'] == 'users':
            for item in items:
                user = item['object']
                if actor and user.pk == actor.pk and not (user.is_active and user.is_staff and user.is_superuser):
                    raise ValidationError('לא ניתן להסיר את גישת המנהל שמבצע את ההעברה. יש לבצע שינוי זה דרך מנהל אחר.')
        previous_identities = {}
        if document['table'] == 'samples':
            from .sample_transfer import free_transfer_ids
            free_transfer_ids([item['object'] for item in items if item['action'] in ('new','update')])
            # where each updated observation was before (a species changed at the source moves it to another card)
            for item in items:
                if item['action'] == 'update' and item['object'].pk:
                    before = Sample.objects.select_related('trip').filter(pk=item['object'].pk).first()
                    if before is not None: previous_identities[item['object'].pk] = before.gallery_identity()
        for item in items:
            if item['action'] in ('new','update'):
                item['object'].save()
                if isinstance(item['object'], Site):
                    site = item['object']
                    # A moved site and its trips must agree on region/country.
                    DiveTrip.objects.filter(site=site).update(region=site.region, country=site.region.country)
                for field, values in item.get('many', {}).items():
                    getattr(item['object'],field).set(values)
        for item in items:
            # a summary trip that was new in this same file: linked now that it is saved
            pending = getattr(item.get('object'), '_pending_summary', None) if item['action'] in ('new', 'update', 'same') else None
            if pending:
                trip = DiveTrip.objects.get(pk=item['object'].pk)
                trip.summary_trip = DiveTrip.objects.get(code=pending)
                trip.full_clean(); trip.save()
        for item in items:
            if item['action'] == 'merge':
                merge_location(item['object'], item['target'])
                if isinstance(item['target'], Site):
                    site = item['target']
                    DiveTrip.objects.filter(site=site).update(region=site.region, country=site.region.country)
            elif item['action'] == 'soft_delete':
                # an observation deleted at the source: deleted here too, its media with it (the files go after the commit)
                sample = item['object']
                if sample.image and not sample.gallery_source_id and not sample.gallery_references.filter(deleted_at__isnull=True).exists():
                    stale_files.append(sample.image.name)
                    clear_media = True
                else: clear_media = False
                sample.soft_delete(actor)
                if clear_media:
                    sample.image = ''; sample.image_hash = ''; sample.video_url = ''; sample.gallery_source = None
                    sample.save(update_fields=['image', 'image_hash', 'video_url', 'gallery_source', 'updated_at'])
            elif item['action'] == 'purge':
                # a deleted observation removed for good (its file only if no other observation still shows it)
                if item['object'].image: stale_files.append(item['object'].image.name)
                item['object'].delete()
            elif item['action'] == 'delete':
                # Recheck after merging/saving; PROTECT remains the final safety net.
                if reference_counts(item['object']): raise ValidationError('נוצר קשר חדש לרשומה להסרה; יש לבדוק שוב.')
                item['object'].delete()
        if document['table'] == 'samples':
            # A gallery image whose owning sample arrived in this same file: link it now that
            # both rows are saved (the plan couldn't resolve a sample that didn't exist yet).
            for item in items:
                pending = getattr(item['object'], '_pending_gallery', None) if item['action'] in ('new', 'update', 'same') else None
                if pending:
                    source = Sample.objects.filter(transfer_id=pending, deleted_at__isnull=True).first()
                    if source:
                        sample = Sample.objects.get(pk=item['object'].pk)
                        sample.gallery_source = source.gallery_source or source; sample.save()
            # Mirror Sample.save_reviewed()'s own side effect: a transferred sample that is
            # already published must register itself in SpeciesArea exactly like one saved
            # through the site normally would, otherwise imported species silently never
            # appear in the public gallery even though the Sample row exists. Recomputing via
            # pick_defining_sample (not just filling in a missing row) also self-heals an area
            # left without a defining sample, e.g. after the sample that used to define it was
            # deleted in an environment this transfer hasn't reached yet.
            for item in items:
                if item['action'] not in ('new', 'update'):
                    continue
                sample = item['object']
                if (sample.status == Sample.Status.PUBLISHED and sample.kind == Sample.Kind.SPECIES
                        and sample.species_id and sample.trip_id
                        and sample.trip.country_id and sample.trip.sea_id):
                    SpeciesArea.objects.update_or_create(
                        species_id=sample.species_id, country_id=sample.trip.country_id, sea_id=sample.trip.sea_id,
                        undetermined_variant=sample.undetermined_variant,
                        defaults={'defining_sample': SpeciesArea.pick_defining_sample(
                            sample.species_id, sample.trip.country_id, sample.trip.sea_id, sample.undetermined_variant)},
                    )
                previous = previous_identities.get(sample.pk)
                if previous and previous != sample.gallery_identity():
                    # the card it left hands over its defining sample; emptied, its address leads to the new card
                    SpeciesArea.objects.filter(
                        species_id=previous[0], country_id=previous[1], sea_id=previous[2],
                        undetermined_variant=previous[3], defining_sample_id=sample.pk,
                    ).update(defining_sample=SpeciesArea.pick_defining_sample(*previous))
                    from .species_redirects import record_move
                    record_move(previous, sample)
    if stale_files:
        from .media_transfer import delete_image_if_unused
        for name in stale_files: delete_image_if_unused(name)
    return items,backup.name


def apply_location_sync(regions, sites, expected):
    """Atomic two-file sync: import region destinations, reconcile sites, then remove regions.

    One backup covers the complete operation; a blocked removal rolls every stage back.
    """
    if regions.get('table') != 'regions' or sites.get('table') != 'sites':
        raise ValidationError('נדרשים קובץ אזורים וקובץ אתרים.')
    backup = create_backup()
    with transaction.atomic():
        initial = dict(regions, sync_missing=False)
        apply(initial, expected, backup=backup)
        site_items, _ = apply(dict(sites, sync_missing=True), fingerprint(), backup=backup)
        region_items, _ = apply(dict(regions, sync_missing=True), fingerprint(), backup=backup)
    return {'sites': site_items, 'regions': region_items}, backup
