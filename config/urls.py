from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import path, include
from .views import gallery_file, health, analytics_exclude, analytics_include, robots_txt
from observations.sitemaps import SITEMAPS
from observations.catalog_cache import cached_sitemap
from observations.page_cache import cached_public_page
from observations.transfer_views import transfer
from observations.release_views import releases
from observations.image_manager import manager as image_manager, image_file
from observations.local_video_views import local_videos
from observations.video_check_views import video_check
from observations.missing_descriptions import missing_descriptions
from observations.identification_issues import identification_issues, identification_issue_new, identification_issue_edit, identification_issue_delete
from observations.book_links import book_find, book_pdf, book_page, book_page_image
from observations.discussion_topics import discussion_topics, discussion_topic_new, discussion_topic_edit, discussion_topic_delete
from observations.drive_video_views import drive_videos
from observations.drive_backup_views import drive_backup
from observations.species_change import species_change
from observations.video_import import video_import

from observations.folder_import import folder_import
from observations.news import news, news_slideshow
from observations.forum import forum, forum_new, forum_delete, forum_trip
from observations.article_edit import article_edit
from observations.planned_trips import planning_list, planning_page
from observations.trip_page import trip_page
from observations.support import support_page, support_thank_you
from contributions.views import paypal_ipn, support_admin
from observations.views import site_image, species_page, genus_page, genus_identification, genus_identification_preview, order_page, family_page, divetrip_locations
from observations.articles import article_list, article_page, article_pdf, article_thumb, species_article, genus_article, family_article, order_article
from observations.db_replace import db_replace, db_replace_download
from observations.article_files import article_files, identification_files, article_file_open, article_file_delete, unused_article_delete, article_transfer_file, article_delete, identification_transfer_file

urlpatterns = [
    path('admin/images/folder/',folder_import,name='folder-import'),
    path('admin/images/',image_manager,name='image-manager'),
    path('admin/images/file/',image_file,name='image-file'),
    path('admin/releases/', releases, name='releases'),
    path('admin/support/', support_admin, name='support-admin'),
    path('admin/article-files/', article_files, name='article-files'),
    path('admin/identification-files/', identification_files, name='identification-files'),
    path('admin/article-files/open/', article_file_open, name='article-file-open'),
    path('admin/article-files/delete/', article_file_delete, name='article-file-delete'),
    path('admin/article-files/delete-articles/', unused_article_delete, name='unused-article-delete'),
    path('admin/article-files/transfer-file/', article_transfer_file, name='article-transfer-file'),
    path('admin/article-files/delete-chosen-articles/', article_delete, name='article-delete'),
    path('admin/article-files/identification-file/', identification_transfer_file, name='identification-transfer-file'),
    path('admin/table-transfer/', transfer, name='table-transfer'),
    path('admin/local-videos/import/', video_import, name='video-import'),
    path('admin/local-videos/', local_videos, name='local-videos'),
    path('admin/video-check/', video_check, name='video-check'),
    path('admin/missing-descriptions/', missing_descriptions, name='missing-descriptions'),
    path('admin/identification-issues/', identification_issues, name='identification-issues'),
    path('admin/identification-issues/new/', identification_issue_new, name='identification-issue-new'),
    path('admin/identification-issues/<int:pk>/edit/', identification_issue_edit, name='identification-issue-edit'),
    path('admin/identification-issues/<int:pk>/delete/', identification_issue_delete, name='identification-issue-delete'),
    path('admin/book/<str:edition>/<str:lang>/find/', book_find, name='book-find'),
    path('admin/book/<str:edition>/<str:lang>/', book_pdf, name='book-pdf'),
    path('admin/book/<str:edition>/<str:lang>/<int:page>/', book_page, name='book-page'),
    path('admin/book/<str:edition>/<str:lang>/<int:page>/image.jpg', book_page_image, name='book-page-image'),
    path('admin/discussion-topics/', discussion_topics, name='discussion-topics'),
    path('admin/discussion-topics/new/', discussion_topic_new, name='discussion-topic-new'),
    path('admin/discussion-topics/<int:pk>/edit/', discussion_topic_edit, name='discussion-topic-edit'),
    path('admin/discussion-topics/<int:pk>/delete/', discussion_topic_delete, name='discussion-topic-delete'),
    path('admin/drive-videos/', drive_videos, name='drive-videos'),
    path('admin/drive-backup/', drive_backup, name='drive-backup'),
    path('admin/species-change/', species_change, name='species-change'),
    path('admin/db-replace/', db_replace, name='db-replace'),
    path('admin/db-replace/download/', db_replace_download, name='db-replace-download'),
    path('admin/observations/divetrip-locations/', divetrip_locations, name='divetrip-locations'),
    path('observations/', include('observations.urls')),
    path('healthz', health, name='health'),
    path('analytics/exclude/', analytics_exclude, name='analytics-exclude'),
    path('analytics/include/', analytics_include, name='analytics-include'),
    path('site-image/<slug:key>.jpg', site_image, name='site-image'),
    path('webhooks/paypal/', paypal_ipn, name='paypal-ipn'),
    path('support/', support_page, name='support'),
    path('support/thank-you/', support_thank_you, name='support-thank-you'),
    path('news/', news, name='news'),
    path('news/slideshow/', news_slideshow, name='news-slideshow'),
    path('planning/', planning_list, name='planning-list'),
    path('planning/<str:code>/', planning_page, name='planning-page'),
    path('forum/', forum, name='forum'),
    path('forum/new/', forum_new, name='forum-new'),
    path('forum/trip/<str:code>/', forum_trip, name='forum-trip'),
    path('forum/<int:pk>/delete/', forum_delete, name='forum-delete'),
    path('articles/', article_list, name='article-list'),
    path('articles/<slug:slug>/', article_page, name='article-page'),
    path('articles/<slug:slug>/edit/', article_edit, name='article-edit'),
    path('articles/<slug:slug>/<str:lang>.pdf', article_pdf, name='article-pdf'),
    path('articles/<slug:slug>/<str:lang>.jpg', article_thumb, name='article-thumb'),
    # species / genus / order / family pages: a short-lived copy for anonymous visitors (observations/page_cache.py)
    path('species/<slug:slug>/', cached_public_page(species_page), name='species-page'),
    path('species/<slug:slug>/article.pdf', species_article, name='species-article'),
    path('genus/<str:name>/', cached_public_page(genus_page), name='genus-page'),
    path('trip/<str:code>/', trip_page, name='trip-page'),
    path('order/<int:pk>/', cached_public_page(order_page), name='order-page'),
    path('family/<str:name>/', cached_public_page(family_page), name='family-page'),
    path('genus/<str:name>/article.pdf', genus_article, name='genus-article'),
    path('genus/<str:name>/identification/', genus_identification, name='genus-identification'),
    path('genus/<str:name>/identification/<str:lang>/', genus_identification, name='genus-identification-lang'),
    path('genus/<str:name>/identification/<str:lang>/preview.jpg', genus_identification_preview, name='genus-identification-preview'),
    path('family/<str:name>/article.pdf', family_article, name='family-article'),
    path('order/<int:pk>/article.pdf', order_article, name='order-article'),
    # Must come before the catch-all gallery-file pattern below, or that route (which only
    # knows about the static dist/ files) would swallow this request first.
    # kept a few minutes, emptied by any catalogue save (observations/catalog_cache.cached_sitemap)
    path('sitemap.xml', cached_sitemap(sitemap), {'sitemaps': SITEMAPS}, name='sitemap'),
    path('robots.txt', robots_txt, name='robots'),
    path('admin/', admin.site.urls),
    path('', gallery_file, name='gallery'),
    path('<str:filename>', gallery_file, name='gallery-file'),
]

if settings.DEBUG:
    # Local dev only -- production never serves MEDIA_ROOT directly (Sample.image and
    # SiteImage.image are only ever meant to be reached through the access-controlled
    # observation-photo/site-image views), but Django's own admin and form widgets (e.g.
    # ClearableFileInput's "Currently: <a>" link on the image field) link straight to
    # image.url, which is MEDIA_URL + name -- so without this, following that link 404s.
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
