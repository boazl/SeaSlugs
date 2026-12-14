"""Side-by-side figures in an article written on the site.

Rule: two consecutive figures marked side_by_side ("לצד האיור הסמוך") share one row (<div class="figure-row">), each
keeping its own number and caption; on a phone they stack. A marked figure without a marked neighbour, and the third
of three marked in a row, stay full width. The flag comes from <figure class="pair"> in the imported HTML pages, is
set in the admin's section rows, and travels with the article transfer (a file from before the flag reads as False)."""
import json
from pathlib import Path
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile

from .article_import import import_article, read
from .article_render import pair_figures
from .models import Article, ArticleBlock, Sample
from .test_articles import ArticleFixture

FIG = '<figure{cls}><img src="x.jpg" alt="x"><figcaption>{word} {n}. {text}</figcaption></figure>'


def page(lang, classes):
    word = 'איור' if lang == 'he' else 'Figure'
    figures = ''.join(FIG.format(cls=f' class="{c}"' if c else '', word=word, n=i, text=f'{lang} caption {i}')
                      for i, c in enumerate(classes, 1))
    return (f'<html><body><article class="article-body"><h1>{lang} title</h1><h2>{lang} heading</h2>'
            f'<p>{lang} text.</p>{figures}<p>{lang} after.</p></article></body></html>')


class PairFiguresTests(ArticleFixture):
    def setUp(self):
        super().setUp()
        self.samples = list(Sample.objects.filter(species__isnull=False).order_by('pk'))
        for i, s in enumerate(self.samples):
            s.image.save(f'p{i}.jpg', ContentFile(b'\xff\xd8\xff jpeg'), save=False)
            Sample.objects.filter(pk=s.pk).update(image=s.image.name)
            s.refresh_from_db()

    def make(self, classes, slug='pair'):
        figures = [self.samples[i % len(self.samples)] for i in range(len(classes))]
        return import_article(Article(slug=slug), page('he', classes), page('en', classes), figures)

    def html(self, slug='pair', lang='he'):
        return self.page(f'/articles/{slug}/' + ('?lang=en' if lang == 'en' else ''))

    def test_the_import_reads_pair_figures(self):
        self.assertEqual(read(page('he', ['', 'pair', 'pair']))['pairs'], [False, True, True])
        article = self.make(['', 'pair', 'pair'])
        self.assertEqual(list(article.blocks.filter(kind='figure').values_list('side_by_side', flat=True)), [False, True, True])
        self.assertFalse(article.blocks.exclude(kind='figure').filter(side_by_side=True).exists())

    def test_two_marked_figures_share_one_row_in_both_languages(self):
        self.make(['', 'pair', 'pair'])
        for lang, word in (('he', 'איור'), ('en', 'Figure')):
            html = self.html(lang=lang)
            self.assertEqual(html.count('<div class="figure-row">'), 1)
            row = html.split('<div class="figure-row">')[1].split('</div>')[0]
            self.assertIn('id="figure-2"', row)
            self.assertIn('id="figure-3"', row)
            self.assertNotIn('id="figure-1"', row)
            self.assertIn(f'<span class="figure-number">{word} 3.</span>', row)
            self.assertIn('.figure-row{display:flex', html)

    def test_a_lone_marked_figure_and_the_third_of_three_stay_full_width(self):
        self.make(['pair', '', 'pair'], slug='lone')
        self.assertNotIn('<div class="figure-row">', self.html('lone'))
        self.make(['pair', 'pair', 'pair'], slug='three')
        html = self.html('three')
        self.assertEqual(html.count('<div class="figure-row">'), 1)
        self.assertNotIn('id="figure-3"', html.split('<div class="figure-row">')[1].split('</div>')[0])

    def test_pair_figures_keeps_the_figures_for_the_observations_list(self):
        out = [('a', None, None), ('f1', 's1', 1), ('f2', 's2', 2), ('b', None, None)]
        paired = pair_figures(out, {1, 2})
        self.assertEqual([h for h, _s, _n in paired], ['a', '<div class="figure-row">', 'f1', 'f2', '</div>', 'b'])
        self.assertEqual([n for _h, _s, n in paired if n], [1, 2])

    def test_the_admin_section_row_has_the_flag(self):
        article = self.make(['pair', 'pair'])
        self.client.force_login(self.owner)
        response = self.client.get(f'/admin/observations/article/{article.pk}/change/')
        self.assertContains(response, 'side_by_side')
        self.assertContains(response, 'לצד האיור הסמוך')

    def test_the_transfer_carries_the_flag_and_reads_old_files_as_false(self):
        self.make(['', 'pair', 'pair'])
        self.client.force_login(self.owner)
        details = self.client.get('/admin/article-files/transfer-file/', {'article': 'pair', 'part': 'details'}).content
        data = json.loads(details)
        self.assertEqual([b['side_by_side'] for b in data['article']['content']['blocks'] if b['kind'] == 'figure'],
                         [False, True, True])
        for blob, expected in ((details, [False, True, True]), (None, [False, False, False])):
            if blob is None:      # a file written before the flag existed
                for b in data['article']['content']['blocks']:
                    b.pop('side_by_side')
                blob = json.dumps(data).encode()
            Article.objects.filter(slug='pair').delete()
            with patch('observations.table_transfer.create_backup', return_value=Path('t.sqlite3')):
                response = self.client.post('/admin/article-files/', {'action': 'upload_articles',
                                            'files': [SimpleUploadedFile('pair.article.json', blob)]}, follow=True)
            self.assertContains(response, 'הועברו 1 מאמרים')
            self.assertEqual(list(ArticleBlock.objects.filter(article__slug='pair', kind='figure')
                                  .values_list('side_by_side', flat=True)), expected)
