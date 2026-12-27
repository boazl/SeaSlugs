"""Template filters backing the hand-rolled bilingual UI on the observations
listing and species pages (see observations/i18n.py for the language-detection
side). `t` translates a small, fixed set of Hebrew UI strings written directly
in those templates; `loc` picks the right name off a Country/Region/Site
(or any other model with a name/name_en pair); `get_item` is a plain dict
lookup for the per-item label maps the views build (kind/status)."""
import re

from django import template

register = template.Library()


@register.filter
def with_lang(url, lang):
    """Keep the visitor's language across an internal link: '/x/' -> '/x/?lang=en' on an English
    page, unchanged on a Hebrew one (the default). Used by every navigation link that would
    otherwise drop the language."""
    if lang != 'en' or not url or 'lang=' in str(url):
        return url
    base, sep, fragment = str(url).partition('#')
    return f"{base}{'&' if '?' in base else '?'}lang=en{sep}{fragment}"

# Hebrew UI string -> English equivalent. Only entries actually used by the two
# bilingual templates need to be here; `t` falls back to the Hebrew original for
# anything missing, so a forgotten entry degrades gracefully instead of breaking.
TRANSLATIONS = {
    # observations listing
    'תצפיות': 'Observations',
    'דגימות המינים וסרטוני האוסף שלך. מנהל יכול לראות גם רשומות של משתמשים אחרים.':
        'Species samples and videos from your collection. A manager can also see other users’ records.',
    'סוג הרשומה': 'Record type',
    'סטטוס': 'Status',
    'מדינה': 'Country',
    'אתר': 'Site',
    'כל המדינות': 'All countries',
    'כל האזורים': 'All regions',
    'כל האתרים': 'All sites',
    'כל השנים': 'All years',
    'אזור': 'Region',
    'שנה': 'Year',
    'סדרה': 'Order',
    'תת-סדרה': 'Sub-order',
    'חזרה לתת-סדרה': 'Back to sub-order',
    'על-משפחה': 'Superfamily',
    'חזרה לעל-משפחה': 'Back to superfamily',
    'תתי-סדרות': 'Sub-orders',
    'על-משפחות': 'Superfamilies',
    'קבוצות טקסונומיות': 'Taxonomic groups',
    'עריכת התת-סדרה': 'Edit sub-order',
    'עריכת העל-משפחה': 'Edit superfamily',
    'משפחה': 'Family',
    'סוג (Genus)': 'Genus',
    'צלם': 'Photographer',
    'משתמש': 'User',
    'רק שלי': 'Only mine',
    'מיון': 'Sort',
    'הכל': 'All',
    'הקלידו לחיפוש': 'Type to search',
    'סינון': 'Filter',
    'איפוס סינון': 'Reset filters',
    'צילום:': 'Photo:',
    'ספוטר:': 'Spotter:',
    'ספוטר': 'Spotter',
    'כל המינים שנמצאו בעזרת הספוטר': 'All the species found with this spotter',
    # ratings of an observation's photo / video (_media_rating.html, ratings.py)
    'הדירוג שלך:': 'Your rating:',
    'דירוג הצלם:': "Photographer's rating:",
    'כוכבים': 'stars',
    'לחיצה נוספת על אותו כוכב מבטלת את הדירוג': 'Click the same star again to clear your rating',
    'צפייה בסרטון': 'Watch the video',
    'צפייה בתמונה': 'View the photo',
    'הגדלת התמונה': 'Enlarge photo',
    'סגירה': 'Close',
    'תצפיות נוספות': 'More observations',
    'המין באזורים נוספים': 'This species in other areas',
    'קהילה ותצפיות': 'Community & observations',
    'SeaSlugs — גלריה': 'SeaSlugs — Gallery',
    'ניהול האתר': 'Site admin',
    'ניהול והעברת תמונות': 'Image management',
    'ניהול קבצי מאמרים': 'Article files',
    'ניהול והעברת מאמרים': 'Articles: manage and transfer',
    'ניהול והעברת קובצי זיהוי': 'Identification files: manage and transfer',
    'ניהול משתמשים': 'Users',
    'ניהול גרסאות וגיבויים': 'Releases & backups',
    'העברת טבלאות': 'Table transfer',
    'החלפה מלאה של מסד הנתונים': 'Full database replace',
    'ביטול נעילה — שחרור האתר': 'Unlock the site',
    'הוספת תצפית': 'Add observation',
    'התצפיות שלי': 'My observations',
    'הפרופיל שלי': 'My profile',
    'שותפים למאקרו': 'Macro dive partners',
    'מסעות צלילה': 'Dive trips',
    'מאמרים': 'Articles',
    'חזרה למאמרים': 'Back to articles',
    'הדפסה / שמירה כ־PDF': 'Print / save as PDF',
    'המאמר עדיין אינו זמין בשפה זו.': 'This article is not available in English yet.',
    'חלק מהקטעים עדיין לא תורגמו.': 'Some sections have not been translated yet.',
    'תצפיות באתר': 'Observations on the site',
    'מקורות וקישורים': 'References and links',
    'קריאת המאמר': 'Read the article',
    'הוספת מאמר': 'Add article',
    'עריכת מאמר': 'Edit article',
    'מאמרים על חינניות ים ועל המינים שבאתר.': 'Articles about sea slugs and the species on this site.',
    'עדיין אין מאמרים באתר.': 'No articles on the site yet.',
    'פורסם באתר:': 'Added to the site:',
    'מופיע בעמודים:': 'Shown on:',
    'קישור למקור ↗': 'Original source ↗',
    'אזורים': 'areas',
    'סוגי המאמרים': 'Kinds of articles',
    'מגדירים': 'Identification guides',
    'תיאור והגדרת מינים': 'Species descriptions',
    'מאמרים מדעיים': 'Scientific papers',
    'ספרי זיהוי ומגדירים. מינים שטרם תוארו ומסומנים sp. עם מספר נקראים לפי המספר שבמגדיר — המקור מצוין ליד שם המין.':
        'Identification books and guides. Undescribed species marked "sp." with a number are named by their number in a guide -- the source is given next to the species name.',
    'מאמרים שבהם תוארו המינים או הוגדרו ומוספרו — ביבליוגרפיה למציאת ההגדרה המקורית של מין ולדיון בזיהוי.':
        'Papers in which species were described, or defined and numbered -- a bibliography for finding a species\' original description and discussing identifications.',
    'מאמרים מדעיים בנושאים כלליים: ביולוגיה, אבולוציה, ביוגאוגרפיה ועוד.': 'Scientific papers on general subjects: biology, evolution, biogeography and more.',
    'מצוטט באתר כ:': 'Cited on the site as:',
    'אינו שמור באתר': 'Not stored on the site',
    'מקור השם של:': 'Source of the name of:',
    'מופיע בו באותו שם': 'Appears in it under the same name',
    'מופיע בו בשם': 'Appears in it as',
    'באותו שם': 'same name',
    'בשם': 'as',
    'בספר': 'in the book',
    'PDF (באנגלית)': 'PDF (in English)',
    'PDF (בעברית)': 'PDF (in Hebrew)',
    'באנגלית': 'in English',
    'בעברית': 'in Hebrew',
    'סרטוני אוסף ממסעות צלילה, לצד הדגימות המשויכות לכל מסע.': 'Collection videos from dive trips, alongside the species observations from each trip.',
    'מספר מינים בגלריה:': 'Species in the gallery:',
    'צפייה בסרטון המסע ב־YouTube ↗': 'Watch the trip video on YouTube ↗',
    'צפייה בתמונה המלאה ↗': 'View full image ↗',
    'דגימות מינים מהמסע': 'Species observations from this trip',
    'עדיין אין מסעות עם תמונות או סרטונים מפורסמים.': 'No trips with published photos or videos yet.',
    'סרטוני המסעות': 'Trip videos',
    'העתקת כתובת התמונה': 'Copy image address',
    'הפוך לתצפית הראשית': 'Make this the main observation',
    'הכתובת הועתקה': 'Address copied',
    'רשימת המינים במסע': 'Species list of this trip',
    'טבלת המסעות': 'Table of trips',
    'שם המסע': 'Trip',
    'מקום': 'Location',
    'תאריך': 'Date',
    'פתיחה או סגירה של דגימות המסע': 'Show or hide the trip observations',
    'מינים בגלריה': 'Species in the gallery',
    'מינים בסוג זה': 'Species in this genus',
    # the gallery's filter carried to the genus page (views.genus_page_focus)
    'במסע': 'on the trip',
    'לפי הסינון בגלריה': 'matching the gallery filter',
    'הצגת כל המינים בסוג': 'Show all the species of the genus',
    'מינים נוספים בסוג זה': 'More species of this genus',
    'תצפיות, תמונות ומידע מאתר SeaSlugs, אתר חינניות הים.': 'Observations, photos and information from SeaSlugs, the sea slugs website.',
    'משפחות': 'Families',
    'סוגים': 'Genera',
    'מינים': 'Species',
    'גודל': 'Size',
    'עומק': 'Depth',
    'תפוצה מקורית': 'Native range',
    'זיהוי': 'Identification',
    'מינים דומים': 'Similar species',
    'בית גידול ותזונה': 'Habitat & diet',
    'בים התיכון': 'In the Mediterranean',
    'תצפית ראשונה': 'First record',
    'תצפית אחרונה מתועדת': 'Latest documented record',
    'מעמד': 'Status',
    'דרך ההגעה': 'Route of arrival',
    'מקורות': 'Sources',
    'מחוקה': 'deleted',
    'צפייה ב־YouTube': 'Watch on YouTube',
    'צפייה בתמונה המלאה': 'View full image',
    'אין לתצפית תמונה משלה. זו התמונה של התצפית המגדירה:': 'This observation has no photo of its own. This is the photo of the defining observation:',
    'עריכה': 'Edit',
    'עריכת תצפית': 'Edit observation',
    'סרטון מקומי (offline)': 'Local video (offline)',
    'אין גרסה מקומית (offline) לסרטון': 'No local (offline) copy of the video',
    'עריכת מין': 'Edit species',
    'עריכת הסדרה': 'Edit order',
    'עריכת המשפחה': 'Edit family',
    'עריכת הסוג': 'Edit genus',
    'הצגה בגלריה': 'Show in gallery',
    'ניהול מסעות': 'Manage trips',
    'הסרה מהאתר': 'Remove from site',
    'בדיקה בניהול': 'Review in admin',
    'עדיין אין תצפיות להצגה. אפשר להוסיף את התצפית הראשונה.':
        'No observations yet. You can add the first one.',
    # species page
    'הגלריה': 'Gallery',
    'מין מהגר': 'Migrant species',
    'תצפיות:': 'Observed:',
    'קישור נוסף ↗': 'More info ↗',
    'מאמר (PDF) ↗': 'Article (PDF) ↗',
    'מפתח זיהוי (PDF) ↗': 'Identification key (PDF) ↗',
    'פתיחת תרשים הזיהוי בגודל מלא': 'Open the identification figure full size',
    'מקור:': 'Source:',
    'חזרה למשפחה': 'Back to family',
    'חזרה לסדרה': 'Back to order',
    'חזרה לסוג': 'Back to genus',
    'חזרה לכל הסדרות': 'Back to all orders',
    'חזרה לגלריה': 'Back to the gallery',
    'תיאור': 'Description',
    'בית גידול': 'Habitat',
    'מזון': 'Food',
    'קישור לשיתוף:': 'Share link:',
    'העתקה': 'Copy',
    'הועתק!': 'Copied!',
    # shared nav / account menu (base.html + account_menu.html)
    'שלום': 'Hello',
    'יציאה': 'Logout',
    'גלריה': 'Gallery',
    'שמירה': 'Save',
    'כלי הקהילה': 'Community tools',
    'צילומי מאקרו - סטילס ווידאו': 'Macro photography · Stills and video',
    'חינניות ים': 'Sea slugs',
    'חינניות הים': 'Sea slugs',
    'SeaSlugs — דף הבית': 'SeaSlugs — Home',
    'דף הבית': 'Home page',
    'חשבון': 'Account',
    'תפריט חשבון': 'Account menu',
    'עריכת טקסטים בדף הבית': 'Edit home texts',
    'כניסה': 'Login',
    'הרשמה': 'Sign up',
    'חבר/ת הקהילה': 'Community member',
    'הפרופיל נשמר.': 'Profile saved.',
    # signup / profile form field labels and help text (form.html renders these
    # fields manually rather than via form.as_p, precisely so each label/help_text
    # can be run through this filter -- see observations/views.py profile()/signup()).
    'שם משתמש': 'Username',
    'שדה חובה. 150 תווים או פחות. אותיות, ספרות ו-@/./+/-/_ בלבד.':
        'Required. 150 characters or fewer. Letters, digits and @/./+/-/_ only.',
    'שם פרטי': 'First name',
    'שם משפחה': 'Last name',
    'דואר אלקטרוני': 'Email',
    'סיסמה': 'Password',
    ('<ul><li>הסיסמה שלך לא יכולה להיות דומה מדי למידע אישי אחר שלך.</li>'
     '<li>הסיסמה שלך חייבת להכיל לפחות 8 תווים.</li>'
     '<li>הסיסמה שלך לא יכולה להיות סיסמה שכיחה.</li>'
     '<li>הסיסמה שלך לא יכולה להכיל רק ספרות.</li></ul>'):
        ("<ul><li>Your password can't be too similar to your other personal information.</li>"
         "<li>Your password must contain at least 8 characters.</li>"
         "<li>Your password can't be a commonly used password.</li>"
         "<li>Your password can't be entirely numeric.</li></ul>"),
    'אימות סיסמה': 'Password confirmation',
    'יש להזין את אותה סיסמה כמו קודם, לאימות.': 'Enter the same password as before, for verification.',
    'שם פרטי באנגלית': 'First name (English)',
    'שם פרטי בעברית': 'First name (Hebrew)',
    'שם משפחה בעברית': 'Last name (Hebrew)',
    'אני צלם/ת': 'I am a photographer',
    'צלמים מופיעים ברשימת הצלמים של האתר, ותצפיות נרשמות על שמם.': 'Photographers appear in the site\'s list of photographers, and observations are credited to them.',
    'יש לך תצפיות באתר, ולכן את/ה רשום/ה כצלם/ת.': 'You have observations on the site, so you are listed as a photographer.',
    'השם מופיע כקרדיט לצלם: בעברית בעמודים בעברית ובאנגלית בעמודים באנגלית.': 'Your name is the photo credit: in Hebrew on the Hebrew pages and in English on the English ones.',
    'שם משפחה באנגלית': 'Last name (English)',
    'טלפון': 'Phone',
    'מעוניין במציאת שותפים לצלילת מאקרו': 'Interested in finding macro diving partners',
    'הצגת הפרופיל למשתמשים רשומים': 'Show my profile to other members',
    'מדינות צלילה': 'Diving countries',
    'אזורי צלילה': 'Diving regions',
    'על עצמי': 'About me',
    # news & activity page (news.py, news.html)
    'חדשות ופעילות': 'News & activity',
    'תצפיות, סרטונים ומינים חדשים באתר חינניות הים, הודעות ומסעות צלילה מתוכננים.':
        'New sea slug observations, videos and species on the site, announcements and planned dive trips.',
    'מה חדש באתר: תצפיות, סרטונים ומינים שנוספו, עדכונים, הודעות ומסעות צלילה מתוכננים.':
        "What's new on the site: observations, videos and species added, updates, announcements and planned dive trips.",
    'הודעות ועדכונים': 'Announcements',
    'פיתוח באתר': 'Site development',
    'הוראות והדרכה': 'Instructions',
    'חדשות': 'News',
    'מסעות צלילה מתוכננים': 'Planned dive trips',
    'הוספת הודעה': 'Add an announcement',
    'פעילות באתר': 'Site activity',
    'השבוע האחרון': 'Last week',
    'חודש': 'Month',
    'כל החודשים': 'All months',
    'סך מצטבר בסוף כל יום': 'running total at the end of each day',
    'תצפיות חדשות': 'New observations',
    'סרטונים חדשים': 'New videos',
    'מינים חדשים לאזור': 'New species in an area',
    'שינויים בהגדרת המין': 'Identification changes',
    'תצפיות שעודכנו': 'Updated observations',
    'אין פעילות בתקופה זו.': 'No activity in this period.',
    'מינים חדשים': 'New species',
    'חדש באתר': 'New to the site',
    'חדש באזור': 'New to the area',
    'עדכונים': 'updates',
    'התקדמות האתר מאז עלייתו לאוויר': 'Site progress since launch',
    'תצפיות שפורסמו': 'published observations',
    'סרטונים': 'videos',
    'מינים במסע': 'Species on this trip',
    'לדף המסע': 'Trip page',
    'קישור שמפעיל את הסרטון:': 'Link that plays the video:',
    'קישור לתצפית': 'Link to this observation',
    'מיקום באתר': 'Location on the site',
    'המסע בגלריה': 'This trip in the gallery',
    'מאז': 'since',
    'גרף מצטבר של התצפיות והמינים באתר לאורך הזמן': 'Cumulative chart of the observations and species on the site over time',
    'נתוני ניהול (למנהלים בלבד)': 'Management data (managers only)',
    'הביקורים והכניסות של בעל האתר אינם נספרים, וגם לא דפדפן שבו הופעלה החרגת הסטטיסטיקה.':
        "The site owner's visits and logins are not counted, nor a browser with the analytics opt-out.",
    'מבקרים היום': 'visitors today',
    'צפיות': 'Views',
    'מבקרים ב-7 ימים': 'visitors in 7 days',
    'מבקרים ב-30 יום': 'visitors in 30 days',
    'נרשמו ב-30 יום': 'sign-ups in 30 days',
    'ביקורים ב-30 הימים האחרונים': 'Visits in the last 30 days',
    'צפיות ומבקרים לפי יום': 'Page views and visitors per day',
    'צפיות בדפים': 'Page views',
    'מבקרים': 'Visitors',
    'הדפים הנצפים ביותר (30 יום)': 'Most viewed pages (30 days)',
    'דף': 'Page',
    'משתמשים רשומים': 'Registered users',
    'שם': 'Name',
    'הצטרפות': 'Joined',
    'כניסה אחרונה': 'Last login',
    'כניסות (30 יום)': 'Logins (30 days)',
    'מנהל': 'Manager',
    'כניסות אחרונות': 'Recent logins',
    'צלמים': 'Photographers',
    'צלם אורח': 'Guest photographer',
    'עם תצפיות באתר; השאר – צלמים שעדיין לא הוסיפו תצלומים.': 'with observations on the site; the rest are photographers who have not added photos yet.',
    'מבקרים לפי מדינה (30 יום)': 'Visitors by country (30 days)',
    'מדינות': 'countries',
    'לא ידוע': 'Unknown',
    'אין עדיין נתונים.': 'No data yet.',
    'המדינה נקבעת לפי כתובת ה-IP ברגע הביקור, ונשמר רק קוד המדינה. מבקר נספר פעם אחת בכל יום.': 'The country is found from the IP address at the time of the visit, and only the country code is kept. A visitor counts once a day.',
    'הצגת כל הרשימה': 'Show the whole list',
    'הערות חדשות בפורום': 'New forum comments',
    'הערות': 'Comments',
    'הערה אחרונה': 'Last comment',
    'מיילים שלא נשלחו': 'E-mails not sent',
    'ב-30 הימים האחרונים. בדרך כלל הסיבה היא הגדרות הדואר ב-Render (למשל סיסמת האפליקציה של Gmail); אפשר לבדוק עם python manage.py test_email.': 'In the last 30 days. The cause is usually the mail settings on Render (for example the Gmail app password); check with python manage.py test_email.',
    'זמן': 'Time',
    'נושא': 'Subject',
    'נמען': 'Recipient',
    'שגיאה': 'Error',
    'ביקור אחרון': 'Last visit',
    'מצגת הסרטונים החדשים': 'New videos slideshow',
    'ניגון מהעותקים במק': 'Play from the copies on the Mac',
    'ניגון מ-YouTube': 'Play from YouTube',
    'מהסרטונים מתנגנים מהעותקים במחשב הזה, והשאר מ-YouTube.': 'of the videos play from the copies on this computer, the rest from YouTube.',
    'אין סרטונים חדשים בתקופה זו.': 'No new videos in this period.',
    'חזרה לחדשות ופעילות': 'Back to News & activity',
    'הסרטון הקודם': 'Previous video',
    'הסרטון הבא': 'Next video',
    'השהיה / המשך': 'Pause / play',
    'קול': 'Sound',
    'מסך מלא': 'Full screen',
    'יציאה ממסך מלא': 'Exit full screen',
    'אין עדיין תצפיות שפורסמו באזור זה.': 'No published observations in this area yet.',
    # the observations forum (forum.py, forum.html) and its buttons
    'פורום תצפיות': 'Observations forum',
    'פורום': 'Forum',
    'ביקורת, הערות, תכנון ודיון על התצפיות באתר חינניות הים.':
        'Criticism, remarks, planning and discussion about the observations on the sea slugs site.',
    'כאן כותבים ביקורת, הערות, תכנון ודיון על התצפיות באתר. הודעה לכולם גלויה לכל המבקרים באתר; הודעה למנהל הדיון בלבד גלויה רק לו ולמנהלי האתר. מנהל הדיון הוא בעל התצפית.':
        'Write criticism, remarks, plans and discussion about the observations on the site here. A message for everyone '
        'is visible to every visitor; a message for the discussion manager only is seen only by them and the site '
        'managers. The discussion manager is the observation’s owner.',
    'מנהל הדיון:': 'Discussion manager:',
    'התצפית אינה מפורסמת באתר': 'This observation is not published on the site',
    'הוספת תגובה לתצפית': 'Add a comment on this observation',
    'ההודעה לא נשמרה: יש לכתוב את תוכן ההודעה (עד 5000 תווים).':
        'The message was not saved: please write the message (up to 5,000 characters).',
    'למי ההודעה?': 'Who is the message for?',
    'לכולם': 'Everyone',
    'רק למנהל הדיון (בעל התצפית)': 'The discussion manager only (the observation’s owner)',
    'נושא (לא חובה)': 'Subject (optional)',
    'ההודעה': 'Message',
    'שליחה': 'Send',
    'כדי לכתוב בפורום יש': 'To write in the forum, please',
    'להיכנס': 'log in',
    'או': 'or',
    'להירשם לאתר': 'sign up',
    'למנהל הדיון בלבד': 'For the discussion manager only',
    'מחיקה': 'Delete',
    'התגובה נשמרה.': 'Your comment was saved.',
    'ההודעה נמחקה.': 'The message was deleted.',
    'הוספת תגובה': 'Add a comment',
    'תגובות': 'Comments',
    'אין לך עדיין משתמש?': 'No account yet?',
    'מצב המסעות': 'Trip state',
    'מסעות שהתקיימו': 'Trips that took place',
    'מסעות בתכנון': 'Trips being planned',
    'כל המסעות': 'All trips',
    'על עצמי (עברית)': 'About me (Hebrew)',
    'על עצמי (אנגלית)': 'About me (English)',
    'שותפים לצלילת מאקרו': 'Macro diving partners',
    'מוצגים רק משתמשים שבחרו להצטרף לרשימה. כתובות דוא״ל אינן מוצגות.': 'Only members who chose to join the list are shown. Email addresses are not shown.',
    'אין פרופילים להצגה בבחירה זו.': 'No profiles to show for this choice.',
    'המאמר נשמר.': 'The article was saved.',
    'חזרה למאמר': 'Back to the article',
    'כותרת (עברית)': 'Title (Hebrew)',
    'כותרת (אנגלית)': 'Title (English)',
    'כותרת משנה (עברית)': 'Subtitle (Hebrew)',
    'כותרת משנה (אנגלית)': 'Subtitle (English)',
    'קטעי המאמר': 'The article’s sections',
    'טבלה: שורה לכל שורה, תאים מופרדים ב־|, השורה הראשונה כותרת — או טבלה שהועתקה מ־Excel והודבקה כמו שהיא. רשימה: שורה לכל פריט. **מודגש**, *נטוי*, [טקסט](קישור). הקטעים מוצגים לפי המספר בשדה הסדר.':
        'Table: one row per line, cells separated by |, the first line is the header — or a table copied from Excel and pasted as is. List: one item per line. **bold**, *italics*, [text](link). Sections are shown by their order number.',
    'איורים (תמונות של תצפיות) נשארים כמו שהם; מנהל האתר עורך אותם.': 'Figures (photos of observations) stay as they are; the site manager edits them.',
    'קטע': 'Section',
    'קטע חדש': 'New section',
    'סדר': 'Order',
    'סוג הקטע': 'Kind of section',
    'מחיקת הקטע': 'Delete the section',
    'טקסט (עברית)': 'Text (Hebrew)',
    'טקסט (אנגלית)': 'Text (English)',
    'החלפת סיסמה': 'Change password',
    'הסיסמה שקיבלת היא זמנית. כדי להמשיך באתר יש לבחור סיסמה חדשה משלך.': 'Your password is temporary. Please choose a new password of your own to continue.',
    'הסיסמה הנוכחית': 'Current password',
    'סיסמה חדשה': 'New password',
    'הסיסמה החדשה שוב': 'New password again',
    'לפחות 8 תווים, לא רק ספרות ולא סיסמה נפוצה.': 'At least 8 characters, not only digits and not a common password.',
    'הסיסמה הוחלפה.': 'Your password was changed.',
    'העתקת קישור לדיון': 'Copy the discussion link',
    'הקישור הועתק': 'Link copied',
    'לדף תכנון המסע': 'The trip planning page',
    'קישור לשיתוף הדיון:': 'Link to share this discussion:',
    'על איזה מסע?': 'About which trip?',
    'פתיחה או סגירה של הדיונים בסדרה': 'Open or close the series’ discussions',
    'פתיחה או סגירה של ההודעות': 'Open or close the messages',
    'למסעות הצלילה': 'To the dive trips',
    'הדיון': 'Discussion',
    'תאריך המסע עבר והתכנון נסגר. אפשר להפוך אותו למסע צלילה רגיל: בעריכה בוחרים את הסוג אוסף מינים / מסע צלילה ומוסיפים סרטון או תמונה.':
        'The trip’s date has passed and the planning is closed. It can become a regular dive trip: edit it, choose the collection kind and add a video or photo.',
    'המסע מסכם את המסעות': 'This trip sums up the trips',
    'חלק מסדרת המסעות:': 'Part of the trip series:',
    'המסעות בסדרה': 'The trips in the series',
    'הדיונים במסעות הסדרה:': 'Discussions of the series’ trips:',
    'תצפיות עם דיונים': 'Observations with discussions',
    'הודעות': 'Messages',
    'כל התצפיות עם דיונים': 'All observations with discussions',
    'דיונים חדשים יותר': 'Newer discussions',
    'תכנון מסעות צלילה': 'Dive trip planning',
    'תכנון מסע צלילות': 'Dive trip planning',
    'תצפיות של סוג': 'Genus observations',
    'תצפיות של משפחה': 'Family observations',
    'תצפיות של סדרה': 'Order observations',
    'ארץ': 'Country',
    'סוג': 'Genus',
    'מין': 'Species',
    'הכול': 'All',
    'ניקוי הסינון': 'Clear the filters',
    'הדיון נסגר: תאריך המסע המתוכנן עבר.': 'The discussion is closed: the planned trip’s date has passed.',
    'מסעות צלילה מתוכננים: מצטרפים, שואלים ומתאמים בפורום. אחרי המסע הוא הופך למסע צלילה רגיל עם הסרטונים והתמונות.':
        'Planned dive trips: join, ask and coordinate in the forum. After the trip it becomes a regular dive trip with its videos and photos.',
    'תכנון מסע חדש': 'Plan a new trip',
    'מארגן/ת:': 'Organizer:',
    'לדיון בפורום': 'Discussion in the forum',
    'אין כרגע מסעות מתוכננים.': 'No dive trips are being planned right now.',
    'שליחת מייל כשמגיעה תגובה חדשה בפורום': 'Email me when a new comment arrives in the forum',
    'על התצפיות שלך ובדיונים שכתבת בהם.': 'About your observations and the discussions you wrote in.',
    'תצפיות מין': 'Species observations',
    'בחרו תצפית כדי לקרוא את הדיון בה ולהוסיף תגובה, או עיינו בכל הדיונים למטה.':
        'Choose an observation to read its discussion and add a comment, or browse all the discussions below.',
    'סוג התצפיות': 'Kind of observations',
    'כל הסוגים': 'All kinds',
    'תצפית': 'Observation',
    'תצפיות עם דיון': 'Observations with a discussion',
    'הצגה': 'Show',
    'אין עדיין הודעות על התצפית הזו.': 'No messages about this observation yet.',
    'אין עדיין דיונים.': 'No discussions yet.',
    'דיונים קודמים': 'Earlier discussions',
    'מסע צלילה': 'Dive trip',
    'לתצפית באתר': 'Open the observation on the site',
    'לדיון המלא': 'Whole discussion',
    'להרשמה': 'Sign up',
    # The support page and its thank-you page (support.py, support.html, support_thank_you.html).
    'תמיכה בפרויקט': 'Support the Project',
    'תמיכה בפרויקט חקר חשופיות הים | SeaSlugs': 'Support Sea Slug Research | SeaSlugs',
    'תמיכה וולונטרית בפרויקט חינניות הים (SeaSlugs), מיזם עצמאי לתיעוד ולחקר חשופיות הים וחינניות הים ולחקר הים התיכון של ישראל: מינים חדשים, הגירה וטרופיזציה.': "Voluntary support for SeaSlugs, an independent project documenting and studying sea slugs and nudibranchs along Israel's Mediterranean coast: new species, migration and tropicalization.",
    'תמיכה בפרויקט חינניות הים': 'Support the SeaSlugs Project',
    'פרויקט חינניות הים הוא מיזם עצמאי לתיעוד ולחקר חשופיות וחינניות הים, המגוון הביולוגי הימי והשינויים המתרחשים בים התיכון.': 'SeaSlugs is an independent project dedicated to documenting and studying sea slugs, marine biodiversity, and environmental changes in the Mediterranean Sea.',
    'מטרתו המרכזית של הפרויקט היא להרחיב את הידע על חשופיות הים בחופי הים התיכון של ישראל, לתעד הופעת מינים חדשים, לעקוב אחר תהליכי הטרופיזציה ולעודד שיתוף פעולה עם צוללים וצלמים תת־ימיים.': "The project's primary objective is to expand our knowledge of sea slugs along Israel's Mediterranean coast, document newly arriving species, monitor tropicalization, and encourage collaboration with divers and underwater photographers.",
    'האתר פתוח לכלל הציבור ללא תשלום.': 'The website is freely accessible to everyone.',
    'אם אתם מוצאים עניין או ערך בפרויקט ומעוניינים לסייע בהמשך פעילותו, תוכלו לעשות זאת באמצעות תמיכה כספית וולונטרית.': 'If you find the project interesting or valuable and would like to help sustain its activities, you are welcome to make a voluntary financial contribution.',
    'התמיכה שלכם תסייע ב:': 'Your support will help:',
    'תחזוקת האתר, האחסון ומאגר המידע.': 'Maintain the website, hosting, and database.',
    'הרחבת מאגר התצלומים והתצפיות.': 'Expand the collection of photographs and observations.',
    'תיעוד וחקר המגוון הביולוגי הימי.': 'Document and study marine biodiversity.',
    'מעקב אחר שינויים בתפוצת המינים בים התיכון.': 'Monitor changes in species distribution in the Mediterranean Sea.',
    'פיתוח כלים לשיתוף תצפיות וידע עם קהילת הצוללים והצלמים.': 'Develop tools for sharing observations and knowledge with the diving and underwater photography communities.',
    'תמיכה בפרויקט באמצעות PayPal': 'Support the Project via PayPal',
    'ניתן לבחור את סכום התמיכה באופן חופשי. התשלום מתבצע באמצעות מערכת התשלומים המאובטחת של PayPal.': 'You may choose your own contribution amount. Payments are processed securely through PayPal.',
    'התמיכה היא וולונטרית ואינה מקנה תמורה, שירות או זכויות מיוחדות. התמיכה אינה מזכה בהטבת מס לפי סעיף 46 לפקודת מס הכנסה.': 'Contributions are entirely voluntary and do not provide goods, services, or special privileges in return. Contributions are not eligible for Israeli tax deductions under Section 46.',
    'צילום': 'Photo',
    'תודה על תמיכתך | SeaSlugs': 'Thank you for your support | SeaSlugs',
    'תודה על תמיכתך בפרויקט חינניות הים!': 'Thank you for supporting the SeaSlugs Project!',
    'תמיכתך מסייעת לנו להמשיך לתעד ולחקור את חשופיות הים, להרחיב את הידע על המגוון הביולוגי הימי ולעקוב אחר השינויים המתרחשים בים התיכון.': 'Your contribution helps us continue documenting and studying sea slugs, expanding our knowledge of marine biodiversity, and monitoring environmental changes in the Mediterranean Sea.',
    'אנו מעריכים את תמיכתך ואת השותפות שלך בהמשך פעילות הפרויקט.': 'We appreciate your support and your contribution to the future of this project.',
    'חזרה לאתר': 'Return to SeaSlugs',
    # The owner's support section on the news page, the menu count and the admin link (contributions app).
    'תמיכה כספית בפרויקט (לבעל האתר בלבד)': 'Financial support for the project (site owner only)',
    'תמיכות חדשות שטרם נצפו': 'New contributions not yet seen',
    'מספר התמיכות הכולל': 'Total contributions',
    'סך התמיכות': 'Total contributions received',
    'עמלות PayPal': 'PayPal fees',
    'נטו אחרי עמלות והחזרים': 'Net after fees and refunds',
    'החודש': 'This month',
    'התמיכה האחרונה': 'Latest contribution',
    'התמיכות האחרונות': 'Latest contributions',
    'סכום': 'Amount',
    'הודעת התומך': "Supporter's message",
    'חדשה': 'New',
    'סימון כנצפתה': 'Mark as seen',
    'סימון כל התמיכות כנצפו': 'Mark all as seen',
    'לדף ניהול התמיכות המלא': 'Full contributions page',
    'תמיכות כספיות': 'Contributions',
    'תמיכות חדשות': 'New contributions',
}


# The observation form's texts (observations/form_translations.py); an entry already above wins.
from ..form_translations import FORM_TRANSLATIONS, translate_pattern
for _hebrew, _english in FORM_TRANSLATIONS.items():
    TRANSLATIONS.setdefault(_hebrew, _english)


@register.filter
def t(value, lang):
    # `value` is usually a plain Hebrew string, but callers also run this over
    # objects that stringify to one (e.g. a django.contrib.messages Message,
    # which isn't hashable, so it must go through str() before a dict lookup).
    # A message that carries a value (a name, a size) is matched by form_translations.FORM_PATTERNS.
    if lang != 'en':
        return value
    text = str(value)
    if text in TRANSLATIONS:
        return TRANSLATIONS[text]
    return translate_pattern(text) or value


@register.filter
def name_html(text):
    """A scientific name with genus and epithet in italics (see observations/names.py)."""
    from ..names import name_html as render
    return render(text)


@register.filter
def loc(obj, lang):
    """Localized name of a Country/Region/Site/etc. (anything with name/name_en)."""
    if not obj:
        return ''
    if lang == 'en':
        return getattr(obj, 'name_en', '') or str(obj)
    return str(obj)


@register.filter
def get_item(mapping, key):
    if not mapping:
        return key
    return mapping.get(key, key)


@register.filter
def account_name(user, lang):
    """The name to greet a logged-in user by (first name only): the Hebrew first
    name on their account in Hebrew mode, their profile's English first name in
    English mode, each falling back to whichever language is actually set. Same
    resolution as the photographer credit (see models.given_name_for), so a
    person's name resolves the same way everywhere it appears."""
    if not user or not getattr(user, 'is_authenticated', False):
        return ''
    from ..models import given_name_for
    return given_name_for(user, lang)


@register.filter
def photographer_name(sample, lang):
    """Language-aware photographer credit for an observation card / species page
    (see Sample.photographer_display_name): prefers a registered photographer's
    English name in English mode, same as the nav greeting. Falls back to the
    plain (language-neutral) property for anything that isn't a Sample."""
    if not sample:
        return ''
    method = getattr(sample, 'photographer_display_name', None)
    if callable(method):
        return method(lang)
    return getattr(sample, 'photographer_name', '')


@register.filter
def spotter_of(sample):
    """The user credited as the observation's spotter: its own, else its trip's, else None (Sample.credited_spotter)."""
    return getattr(sample, 'credited_spotter', None) if sample else None


@register.filter
def spotter_name(user, lang):
    from ..spotters import spotter_label
    return spotter_label(user, lang) if user else ''


@register.filter
def spotter_url(user, lang):
    from ..spotters import spotter_gallery_url
    return spotter_gallery_url(user, lang)


NAV_ICONS = {
    'add': '<circle cx="12" cy="12" r="10"/><path d="M12 8v8M8 12h8"/>',
    'manage': '<path d="M3 6h18M3 12h18M3 18h18"/><circle cx="8" cy="6" r="2" fill="currentColor"/><circle cx="16" cy="12" r="2" fill="currentColor"/><circle cx="10" cy="18" r="2" fill="currentColor"/>',
    'mine': '<path d="M12 2l3 6.5 7 .9-5.2 4.8 1.4 7-6.2-3.5L5.8 21.2l1.4-7L2 9.4l7-.9z"/>',
    'partners': '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8"/>',
    'admin': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>',
    'images': '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 16 5-5 4 4 3-3 6 6"/>',
    'releases': '<path d="M21 8v13H3V8"/><path d="M1 3h22v5H1z"/><path d="M10 12h4"/>',
    'table': '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18M9 3v18"/>',
    'database': '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5M3 12c0 1.7 4 3 9 3s9-1.3 9-3"/>',
    'gallery': '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><rect x="9" y="12" width="6" height="5" rx="1"/>',
    'trips': '<path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>',
    'observations': '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/>',
    'profile': '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    'edit': '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    'logout': '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
    'login': '<path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><path d="m10 17 5-5-5-5"/><path d="M15 12H3"/>',
    'articles': '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8M8 17h5"/>',
    'news': '<path d="M4 4h13v16H6a2 2 0 0 1-2-2z"/><path d="M17 8h3v10a2 2 0 0 1-2 2"/><path d="M8 8h5M8 12h5M8 16h5"/>',
    'forum': '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M8 9h8M8 13h5"/>',
    'support': '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1.1L12 21l7.8-7.5 1-1.1a5.5 5.5 0 0 0 0-7.8z"/>',
    'signup': '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6M22 11h-6"/>',
}


@register.simple_tag
def nav_icon(name):
    """A small decorative line icon (inline SVG, drawn in the link's colour) for the main navigation."""
    from django.utils.safestring import mark_safe
    return mark_safe('<svg class="nav-icon" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" '
                     f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">{NAV_ICONS[name]}</svg>')


@register.simple_tag
def nav_label(hebrew, lang):
    """The label of a navigation item in the page's language, carrying both languages so the home page's
    language button can swap it without a reload (see app.js, setLanguage)."""
    from django.utils.html import format_html
    english = TRANSLATIONS.get(hebrew, hebrew)
    return format_html('<span class="nav-label" data-he="{}" data-en="{}">{}</span>',
                       hebrew, english, english if lang == 'en' else hebrew)


@register.simple_tag(takes_context=True)
def home_hero(context, lang):
    """The home page's opening panel (the same text the manager edits on the home-text screen), for the community
    pages' header. Its title is a <p>, not an <h1>: every page has its own <h1>."""
    from django.utils.safestring import mark_safe
    from ..home_content import home_sections
    from ..models import SiteImage
    request = context['request']
    has_image = SiteImage.objects.filter(key='intro_photo').exclude(image='').exists()
    hero = home_sections(lang, request, has_image)[0]['hero']
    hero = re.sub(r'<h1>(.*?)</h1>', r'<p class="intro-title">\1</p>', hero, flags=re.S)
    return mark_safe(hero)


@register.filter
def by_language(value, lang):
    """'Hebrew / English' -> the half in the page's language (page titles that were written in both)."""
    hebrew, separator, english = str(value).partition(' / ')
    return (english if lang == 'en' else hebrew) if separator else value


@register.filter
def gallery_title(sample, lang):
    """A sample's gallery title in the page's language, or the only one there is (Sample.gallery_title)."""
    return sample.gallery_title(lang) if hasattr(sample, 'gallery_title') else ''


@register.simple_tag(takes_context=True)
def photo_credit(context, sample, area=None):
    """The photographer line and frame of a card whose picture is `sample`'s (observations/photo_credit.py): use as
    {% photo_credit sample area as credit %}, then credit.name / credit.frame. The visitor's own species are read
    once per request."""
    from observations.photo_credit import credit, species_key, viewer_species_keys
    request = context.get('request')
    user = getattr(request, 'user', None)
    keys = getattr(request, '_viewer_species_keys', None) if request is not None else None
    if keys is None:
        keys = viewer_species_keys(user)
        if request is not None:
            request._viewer_species_keys = keys
    key = species_key(area.species_id, area.undetermined_variant) if area is not None else None
    return credit(sample, user, keys, context.get('lang') or 'he', key)


@register.filter
def author_text(species, lang):
    """The author of a species -- or, for an undescribed "sp." species, "Source: <publication>" (Species.author_text)."""
    return species.author_text(lang) if species is not None else ''


@register.filter
def author_html(species, lang):
    """author_text, with the source of an undescribed species' name linked to its entry in the articles library (and
    its full reference as the link's tooltip) when the library has it (Species.source_article)."""
    from django.utils.html import format_html
    if species is None:
        return ''
    text = species.author_text(lang)
    article = species.source_article() if text else None
    if article is None:
        return text
    label = species.SOURCE_LABEL.get(lang, 'Source')
    return format_html('{}: <a class="name-source" href="{}" title="{}">{}</a>', label, article.list_url(lang),
                       article.citation.strip() or article.title(lang), species.source_display)
