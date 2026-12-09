"""Owner's decision (09/12/2026), issues #50-#86 (kind worms_name): catalogue rows under a name WoRMS no longer accepts,
none with an observation (not even a deleted one). Where the accepted name already has a row, the old row is deleted
(the "merge duplicates into the WoRMS accepted name" rule) after its names in publications and article links move to the
accepted row; Samla rubropurpurata, whose accepted name has no row, is renamed in place to Launsina rubropurpurata
(Gosliner & Willan, 1991) -- Flabellinidae, Fionoidea (WoRMS 1892894; the genus Launsina, 2026). No observation, card,
address or photo label changes. The issues are fixed. Safe in both environments, done once."""
from datetime import date

from django.db import migrations

# (issue number, issue transfer id, the old name, the accepted name)
MERGES = [
    (50, '5f3cd838-e08e-5370-a78e-028aeae2eb46', 'Berthelinia pseudochloris', 'Edenttellina pseudochloris'),
    (51, '658d3507-9706-58e9-a9cf-3cdc46bf0f55', 'Dermatobranchus rubidus', 'Armina rubida'),
    (52, '638c0030-b745-5e49-802e-43b365389c4d', 'Discodoris coerulescens', 'Tayuva coerulescens'),
    (53, 'ed0c3728-4cee-553c-92e8-d3209066c124', 'Eubranchus virginalis', 'Eubranchopsis virginalis'),
    (54, '21a5aeac-46f6-5903-b362-45500251babc', 'Goniobranchus pruna', 'Chromodoris pruna'),
    (55, '81503792-ce16-5d10-9074-bee6491a42ba', 'Goniodoris felis', 'Pelagella felis'),
    (56, 'bfff9407-f53a-5f9b-b6cb-96b80c972409', 'Goniodoris joubini', 'Pelagella joubini'),
    (57, '2e1d04e6-515b-5c3a-ae56-7d1171033d3a', 'Halgerda elegans', 'Halgerda willeyi'),
    (58, '470255d7-63d4-55b9-a7ad-5509fdb6165f', 'Marionia elongoviridis', 'Marioniopsis elongoviridis'),
    (59, 'b4caa400-43eb-5fd5-b7df-17c208cf8d2e', 'Marionia hawaiiensis', 'Marioniopsis hawaiiensis'),
    (60, 'fb23c573-250b-5f29-b43f-bc1271c831d6', 'Marionia levis', 'Marioniopsis levis'),
    (61, '06179239-8f60-5a30-81bc-70f5f4d51c1f', 'Maxacteon flammeus', 'Punctacteon flammeus'),
    (62, '46312244-1964-529d-91bc-b029e4feb4c4', 'Nembrotha yonowae', 'Nembrotha cristata'),
    (63, 'da7811c1-c063-5038-acf3-442069832f17', 'Okenia hallucigenia', 'Ceratodoris hallucigenia'),
    (64, 'ce7817a6-14e7-5497-a3e4-ab8bcb5e20ce', 'Okenia japonica', 'Bermudella japonica'),
    (65, 'd10ba9f1-9980-5422-9584-3e36ed3f9eb6', 'Okenia kendi', 'Ceratodoris kendi'),
    (66, '875e341e-8814-522b-8dde-842e010a8a60', 'Okenia kondoi', 'Ceratodoris kondoi'),
    (67, '7a2049da-9d90-5d1d-aaf7-1781d483d444', 'Okenia lambat', 'Ceratodoris lambat'),
    (68, '46dabc63-cd27-5253-b44c-241e5513a594', 'Okenia liklik', 'Naisdoris liklik'),
    (69, '68f6ec14-aef4-5442-aa39-17153356b0fa', 'Okenia pilosa', 'Ceratodoris pilosa'),
    (70, 'b70f343d-54b9-547d-b4b5-a468fd06c134', 'Okenia plana', 'Ceratodoris plana'),
    (71, 'c8c1ca15-a9a7-5850-bbe7-d61e8f57b5ae', 'Okenia purpurata', 'Bermudella purpurata'),
    (72, 'a989f976-65cc-51f2-9f1b-b4b4e3379755', 'Okenia purpureolineata', 'Bermudella purpureolineata'),
    (73, '15c1235f-d734-5b6b-b890-15f7f4821447', 'Okenia stellata', 'Ceratodoris stellata'),
    (74, 'a4204260-5158-5ae7-9cea-3a555944d1ce', 'Okenia virginiae', 'Ceratodoris virginiae'),
    (75, 'f21833d6-c76f-54fb-9c2f-5fc4f84d2053', 'Philine orca', 'Hermania orca'),
    (76, '7e26dcff-e070-56d3-8d96-a29ba8d0bb04', 'Philine rubrata', 'Hermania rubrata'),
    (77, '4f3a3fca-2b20-5419-95c5-1300f1f5ed1d', 'Phyllidiella striata', 'Phyllidiopsis striata'),
    (78, '1207fd6c-f88b-5885-8440-eda76c009a69', 'Phyllidiopsis monacha', 'Phyllidia monacha'),
    (79, '0b3610d8-62dc-5123-8bcd-f5d56d157132', 'Phyllidiopsis pipeki', 'Phyllidiopsis krempfi'),
    (81, '22a75373-291a-59e8-b47e-25dc622abbaf', 'Scaphander japonicus', 'Nipponoscaphander japonicus'),
    (82, '4c62291e-b62a-5fd4-ab3b-145a0eca65e6', 'Smaragdinella fragilis', 'Smaragdinella sieboldi'),
    (83, 'cfb5b5ed-4285-5634-a002-3269ba5f1451', 'Tenellia acinosa', 'Trinchesia acinosa'),
    (84, 'c86b837f-3955-5169-a15d-a8c582b768be', 'Thordisa albomacula', 'Avaldesia albomacula'),
    (85, '65058e47-2528-556f-a329-33aafd791285', 'Thordisa tahala', 'Avaldesia tahala'),
    (86, '640885f0-8340-58ee-b901-a2f612944336', 'Tenellia sibogae', 'Phestilla sibogae'),
]
RENAME = (80, '426e9167-78e8-5e92-9aa7-ed42a5657161', 'Samla rubropurpurata', 'Launsina rubropurpurata')
DECISION_MERGE = 'הוחלט ובוצע במיגרציה 0146 (09/12/2026): לשם הישן לא היו תצפיות; השורה נמחקה והשם המקובל {accepted} נשאר בקטלוג.'
DECISION_RENAME = ('הוחלט ובוצע במיגרציה 0146 (09/12/2026): השורה שונתה לשם המקובל Launsina rubropurpurata (Gosliner & Willan, '
                   '1991), משפחה Flabellinidae (WoRMS 1892894).')


def _fix(issue, text, accepted_id=None):
    if text not in issue.decision:
        issue.decision = (issue.decision.strip() + '\n' + text).strip()
    issue.status = 'fixed'
    issue.action_catalog = 'done'
    if accepted_id: issue.corrected_species_id = accepted_id
    if not issue.fixed_on: issue.fixed_on = date.today()
    issue.save()


def forwards(apps, schema_editor):
    Species = apps.get_model('observations', 'Species')
    Sample = apps.get_model('observations', 'Sample')
    Issue = apps.get_model('observations', 'IdentificationIssue')
    Names = apps.get_model('observations', 'SpeciesPublicationName')
    for number, issue_id, old_name, accepted_name in MERGES:
        old = Species.objects.filter(scientific_name=old_name).first()
        accepted = Species.objects.filter(scientific_name=accepted_name).first()
        if accepted is None:
            continue
        if old is not None:
            if Sample.objects.filter(species=old).exists():
                continue                                   # an observation came meanwhile: leave it to the owner
            for row in Names.objects.filter(species=old):
                if not Names.objects.filter(species=accepted, article_id=row.article_id).exists():
                    Names.objects.filter(pk=row.pk).update(species=accepted)
            for article in old.articles.all():
                accepted.articles.add(article)
            Issue.objects.filter(species=old).update(species=accepted)
            old.delete()
        issue = Issue.objects.filter(transfer_id=issue_id, status__in=('open', 'checking', 'decided')).first()
        if issue is not None:
            _fix(issue, DECISION_MERGE.format(accepted=accepted_name), accepted.pk)
    number, issue_id, old_name, new_name = RENAME
    row = Species.objects.filter(scientific_name=old_name).first()
    if row is not None and not Species.objects.filter(scientific_name=new_name).exists():
        Species.objects.filter(pk=row.pk).update(
            scientific_name=new_name, genus='Launsina', accepted_genus='Launsina', family='Flabellinidae',
            superfamily='Fionoidea', author='(Gosliner & Willan, 1991)', formatted_author='(Gosliner & Willan, 1991)',
            reference_link='https://www.marinespecies.org/aphia.php?p=taxdetails&id=1892894')
    issue = Issue.objects.filter(transfer_id=issue_id, status__in=('open', 'checking', 'decided')).first()
    renamed = Species.objects.filter(scientific_name=new_name).first()
    if issue is not None and renamed is not None:
        _fix(issue, DECISION_RENAME, renamed.pk)


class Migration(migrations.Migration):
    dependencies = [('observations', '0145_book_edition_numbers_closed')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
