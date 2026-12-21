"""The interface in Hebrew: each English text given to t() (ui/i18n.py), and its Hebrew.

A new English text in the interface needs its line here; tests/test_i18n.py lists any that are missing.
Keep {placeholders} as they are in the English.
"""

HE = {
    # -- the window and the menu bar --------------------------------------------------------------------
    "Summarize": "סיכום",
    "Transcribe": "תמלול",
    "Costs": "עלויות",
    "Settings": "הגדרות",
    "Summarize…": "סיכום…",
    "Transcribe…": "תמלול…",
    "Settings…": "הגדרות…",
    "Version {version}": "גרסה {version}",
    "Change": "שינוי",
    "No courses folder": "לא נבחרה תיקיית קורסים",
    "You can update once the summary is done.": "אפשר לעדכן אחרי שהסיכום יסתיים.",
    "You can update once the transcription is done.": "אפשר לעדכן אחרי שהתמלול יסתיים.",
    "A run is in progress. Stop it and quit?": "יש הרצה פעילה. לעצור אותה ולצאת?",
    "Course Summarizer was updated": "Course Summarizer עודכנה",
    "Ready": "מוכן",
    "Install the update now": "התקנת העדכון עכשיו",
    "Open Course Summarizer": "פתיחת Course Summarizer",
    "Quit Course Summarizer": "יציאה מ־Course Summarizer",
    "Transcribing on the cluster…": "מתמלל על הקלאסטר…",
    "Summarizing {pct}%": "מסכם {pct}%",

    # -- shared pieces ----------------------------------------------------------------------------------
    "Done": "הסתיים",
    "Failed": "נכשל",
    "Stopped": "נעצר",
    "Running": "רץ",
    "Stop": "עצירה",
    "Optional": "לא חובה",
    "Browse…": "עיון…",
    "Choose a folder": "בחירת תיקייה",
    "Choose a file": "בחירת קובץ",
    "PDF files (*.pdf)": "קובצי PDF (*.pdf)",
    "All files (*)": "כל הקבצים (*)",
    "Dismiss": "סגירה",
    "Source": "מקור",
    "Course": "קורס",
    "Lectures": "הרצאות",
    "Chapters": "פרקים",
    "LECTURE": "הרצאה",
    "STATUS": "מצב",
    "PROGRESS": "התקדמות",
    "Open Settings": "פתיחת ההגדרות",
    "Choose your courses folder": "בחירת תיקיית הקורסים",
    "Details": "פרטים",
    "Check again": "בדיקה חוזרת",
    "Copy": "העתקה",

    # -- Summarize --------------------------------------------------------------------------------------
    "Turn a course's lectures, or a textbook's chapters, into one study PDF.":
        "הופכים את ההרצאות של קורס, או פרקים מספר לימוד, לקובץ PDF אחד ללמידה.",
    "Welcome! Two quick steps before your first summary": "ברוכים הבאים! שני צעדים קצרים לפני הסיכום הראשון",
    "It's saved in {store}, not in a file.": "הוא נשמר ב־{store}, לא בקובץ.",
    "The folder with one subfolder per course, each holding its Lectures (and Exercises, Exams, Recordings).":
        "התיקייה שבה יש תת־תיקייה לכל קורס, ובכל אחת ההרצאות שלו (ותרגולים, מבחנים, הקלטות).",
    "Choose folder…": "בחירת תיקייה…",
    "Your Anthropic API key — add it in Settings": "מפתח ה־API של Anthropic — מוסיפים אותו בהגדרות",
    "Your courses folder": "תיקיית הקורסים",
    "Book": "ספר",
    "Choose or type a course": "בחירה או הקלדה של קורס",
    "Check folders": "בדיקת תיקיות",
    "All — or 3, 3-5, 3-": "הכול — או 3, 3-5, 3-",
    "The textbook PDF": "קובץ ה־PDF של הספר",
    "Book PDF": "PDF של הספר",
    "e.g. 1-5 or 1,3,5": "למשל 1-5 או 1,3,5",
    "Focus PDF": "PDF למיקוד",
    "Options": "אפשרויות",
    "Model": "מודל",
    "Include exercises": "לכלול תרגולים",
    "Add past-exam practice": "להוסיף תרגול ממבחני עבר",
    "Keep my highlights": "לשמור את הסימונים שלי",
    "Open the PDF when it's ready": "לפתוח את ה־PDF כשהוא מוכן",
    "Advanced options": "אפשרויות מתקדמות",
    'e.g. "Explain unfamiliar words in a footnote"': "למשל \"להסביר מילים לא מוכרות בהערת שוליים\"",
    "Extra instructions": "הנחיות נוספות",
    "e.g. 3 or 2,4": "למשל 3 או 2,4",
    "Make again": "לכתוב מחדש",
    "Make everything again": "לכתוב הכול מחדש",
    "Make summary": "יצירת סיכום",
    "Open PDF": "פתיחת ה־PDF",
    "Show in folder": "הצגה בתיקייה",
    "Combine into one PDF": "איחוד ל־PDF אחד",
    "Fast and cheap. The default.": "מהיר וזול. ברירת המחדל.",
    "Better writing, about 20 times Haiku's price.": "כתיבה טובה יותר, בערך פי 20 ממחיר Haiku.",
    "The most thorough, about 40 times Haiku's price.": "היסודי ביותר, בערך פי 40 ממחיר Haiku.",
    "A folder in your courses folder. Put the lecture slides in its Lectures subfolder, as PDF or PowerPoint (.pptx, "
    ".ppt) files; PowerPoint files are turned into PDFs once and reused. Check folders creates any missing subfolders "
    "(Lectures, Exercises, Exams, Recordings).":
        "תיקייה בתוך תיקיית הקורסים. שמים את שקפי ההרצאות בתת־התיקייה של ההרצאות, כקובצי PDF או PowerPoint ‏(.pptx, "
        ".ppt); קובצי PowerPoint מומרים ל־PDF פעם אחת ונשמרים. \"בדיקת תיקיות\" יוצרת תת־תיקיות שחסרות (הרצאות, "
        "תרגולים, מבחנים, הקלטות).",
    "Which lectures to summarize. Leave empty for all of them, or give one (3), a range (3-5) or 3- for lecture 3 to "
    "the end. The numbers come from the file names (L3 - Intro.pdf is lecture 3). A range gets its own PDF, e.g. "
    "NLP_summary_L3-5.pdf.":
        "אילו הרצאות לסכם. ריק = כולן; אפשר גם אחת (3), טווח (3-5) או 3- מהרצאה 3 עד הסוף. המספרים נלקחים משמות "
        "הקבצים (L3 - Intro.pdf היא הרצאה 3). לכל טווח יש PDF משלו, למשל NLP_summary_L3-5.pdf.",
    "A textbook PDF. Its chapters are found from the PDF's bookmarks.":
        "קובץ PDF של ספר לימוד. הפרקים נמצאים לפי הסימניות של ה־PDF.",
    "The chapter numbers to summarize: one (4), a range (1-5) or a list (1,3,5).":
        "מספרי הפרקים לסיכום: אחד (4), טווח (1-5) או רשימה (1,3,5).",
    "Optional: an assignment PDF. The summary goes deep on what the assignment needs.":
        "לא חובה: PDF של מטלה. הסיכום יעמיק במה שהמטלה דורשת.",
    "The Claude model that writes the summary. Each model's summaries are saved apart, so switching makes every "
    "lecture again (and costs again); switching back finds the old ones.":
        "מודל Claude שכותב את הסיכום. הסיכומים של כל מודל נשמרים בנפרד, כך שהחלפה כותבת כל הרצאה מחדש (ועולה שוב); "
        "חזרה למודל הקודם מוצאת את הישנים.",
    "Also summarize the exercise and tutorial units, not just the lectures.": "לסכם גם את התרגולים, לא רק את ההרצאות.",
    "After each chapter, add a question from the course's past exams with a worked solution. Needs an Exams folder in "
    "the course.":
        "אחרי כל פרק, להוסיף שאלה ממבחני העבר של הקורס עם פתרון מלא. צריך תיקיית מבחנים בקורס.",
    "Carry the highlights and notes you made in the current summary PDF into the new one. Ones on text that changed "
    "can't be placed; they stay in a saved copy of the old PDF.":
        "להעביר את הסימונים וההערות מקובץ הסיכום הנוכחי לחדש. כאלה שעל טקסט שהשתנה לא יכולים לעבור; הם נשארים "
        "בעותק שמור של ה־PDF הישן.",
    "Open the summary in your PDF reader as soon as it's ready.": "לפתוח את הסיכום בקורא ה־PDF ברגע שהוא מוכן.",
    "Add to an existing summary": "הוספה לסיכום קיים",
    "Add the lectures or chapters you make now to a summary PDF made earlier, on this computer or sent to you by "
    "someone else (made with this app). Its pages, highlights and notes stay as they are; the new ones go before the "
    "back cover, with their entries added to its table of contents and the page numbers carried on.":
        "להוסיף את ההרצאות או הפרקים שמסכמים עכשיו לקובץ סיכום שנוצר קודם, במחשב הזה או כזה שמישהו שלח לך (שנוצר "
        "באפליקציה הזו). העמודים, הסימונים וההערות שבו נשארים כמו שהם; החדשים נכנסים לפני הכריכה האחורית, עם "
        "שורות חדשות בתוכן העניינים ומספרי עמודים שממשיכים.",
    "The summary PDF to add to": "קובץ הסיכום שאליו מוסיפים",
    "Summary PDF": "קובץ הסיכום",
    "Add to the summary": "הוספה לסיכום",
    "Choose the summary PDF to add to.": "צריך לבחור את קובץ הסיכום שאליו מוסיפים.",
    "Enter the lectures to add, e.g. 8-9.": "צריך לכתוב אילו הרצאות להוסיף, למשל 8-9.",
    "Some of the lectures or chapters you chose are already in that summary. Choose only new ones.":
        "חלק מההרצאות או הפרקים שבחרת כבר נמצאים בסיכום הזה. צריך לבחור רק חדשים.",
    "That PDF wasn't made by Course Summarizer, so new chapters can't be added to it.":
        "הקובץ הזה לא נוצר באפליקציה, ולכן אי אפשר להוסיף לו פרקים.",
    "That PDF lost its links when it was exported (from GoodNotes, say). Put the original summary PDF in the "
    "course folder and run again.":
        "הקובץ איבד את הקישורים שלו כשיוצא (למשל מ־GoodNotes). צריך לשים את קובץ הסיכום המקורי בתיקיית הקורס "
        "ולהריץ שוב.",
    'Anything extra the summary should do, in your own words, e.g. "Explain unfamiliar words in a footnote". Changing '
    "it makes every lecture again.":
        "כל דבר נוסף שהסיכום צריך לעשות, במילים שלך, למשל \"להסביר מילים לא מוכרות בהערת שוליים\". שינוי שלו כותב כל "
        "הרצאה מחדש.",
    "Lecture numbers to write again from scratch, e.g. 3 or 2,4. The rest come from what's saved, so only these cost "
    "API calls.":
        "מספרי הרצאות לכתוב מחדש מאפס, למשל 3 או 2,4. השאר נלקחות ממה שנשמר, כך שרק הן עולות קריאות API.",
    "Ignore every saved result and write every lecture again. Each lecture is a new API call, so this costs the most.":
        "להתעלם מכל מה שנשמר ולכתוב כל הרצאה מחדש. כל הרצאה היא קריאת API חדשה, אז זה הכי יקר.",
    "After summarizing lectures in parts (L1-4, L5-8, …), press this to make one PDF of the whole course from what's "
    "already been summarized. Nothing is sent to Claude, it takes seconds, and your highlights from the part PDFs come "
    "along. Lectures you haven't summarized yet are left out.":
        "אחרי שסיכמת הרצאות בחלקים (L1-4, L5-8, …), לחיצה כאן יוצרת PDF אחד של כל הקורס ממה שכבר סוכם. שום דבר לא "
        "נשלח ל־Claude, זה לוקח שניות, והסימונים מקובצי החלקים עוברים איתו. הרצאות שעוד לא סוכמו לא נכללות.",
    "Your Anthropic account is out of credit. Add credit, then run again (summarized chapters are kept, so it picks up "
    "where it stopped).":
        "נגמר הקרדיט בחשבון Anthropic. צריך להוסיף קרדיט ולהריץ שוב (פרקים שסוכמו נשמרים, אז ההרצה ממשיכה מאיפה "
        "שעצרה).",
    "Claude didn't accept your API key. Check it in Settings.": "Claude לא קיבל את מפתח ה־API. כדאי לבדוק אותו בהגדרות.",
    "Claude is getting too many requests right now. Wait a few minutes and run again.":
        "Claude מקבל יותר מדי בקשות כרגע. כדאי לחכות כמה דקות ולהריץ שוב.",
    "The summary PDF is open in another program. Close it and run again (it's quick: the chapters are saved).":
        "קובץ הסיכום פתוח בתוכנה אחרת. צריך לסגור אותו ולהריץ שוב (זה מהיר: הפרקים שמורים).",
    "No lectures in the range you chose. Pick lectures from the list, or clear the Lectures box for all of them.":
        "אין הרצאות בטווח שנבחר. אפשר לבחור הרצאות מהרשימה, או לרוקן את תיבת ההרצאות כדי לסכם את כולן.",
    "Put the lecture PDFs or PowerPoint files in Lectures.": "שמים את קובצי ה־PDF או ה־PowerPoint של ההרצאות בתיקיית ההרצאות.",
    "Couldn't read the course folder: {error}": "לא הצלחתי לקרוא את תיקיית הקורס: {error}",
    "No lectures here yet: put the slides in its Lectures folder.": "עוד אין כאן הרצאות: שמים את השקפים בתיקיית ההרצאות.",
    "Choose your courses folder and a course first.": "קודם בוחרים את תיקיית הקורסים וקורס.",
    "Create course": "יצירת קורס",
    "Create the course folder?": "ליצור את תיקיית הקורס?",
    "Created {folders}.": "נוצרו: {folders}.",
    "All the course's folders are in place.": "כל התיקיות של הקורס קיימות.",
    "Choose your courses folder first.": "קודם בוחרים את תיקיית הקורסים.",
    "Choose…": "בחירה…",
    "No course folder at {path}.": "אין תיקיית קורס ב־{path}.",
    "Choose a course.": "צריך לבחור קורס.",
    "Choose the book PDF.": "צריך לבחור את ה־PDF של הספר.",
    "Enter the chapters, e.g. 1-5 or 1,3,5.": "צריך לכתוב את הפרקים, למשל 1-5 או 1,3,5.",
    "The focus PDF doesn't exist.": "קובץ ה־PDF למיקוד לא קיים.",
    "Add your Anthropic API key first.": "קודם מוסיפים את מפתח ה־API של Anthropic.",
    "Cost so far: {cost}": "עלות עד עכשיו: {cost}",
    "Your summary is ready": "הסיכום מוכן",
    "Done in {took}": "הסתיים תוך {took}",
    "Summary ready": "הסיכום מוכן",
    "cost {cost}": "עלות {cost}",
    "Cost: {cost}": "עלות: {cost}",
    "Show full log": "הצגת הלוג המלא",
    "Add credit": "הוספת קרדיט",
    "Raise the limit": "העלאת המגבלה",
    "Resume": "המשך",
    "the start of next month": "תחילת החודש הבא",
    "You've reached the monthly spending limit you set in your Anthropic account, so Claude stopped answering. "
    "Raise the limit in the Anthropic Console (Settings → Limits), or wait until {when}, when it starts over. Then "
    "press Resume: what's already summarized is saved, so it carries on from where it stopped.":
        "הגעת למגבלת ההוצאה החודשית שהגדרת בחשבון Anthropic, ולכן Claude הפסיק לענות. אפשר להעלות את המגבלה "
        "בכפתור \"העלאת המגבלה\", או לחכות עד {when}, אז היא מתחילה מחדש. אחר כך לוחצים \"המשך\": מה שכבר סוכם "
        "שמור, כך שהסיכום ממשיך מהמקום שבו נעצר.",
    "Claude is overloaded right now. Wait a few minutes, then press Resume: it carries on from where it stopped.":
        "Claude עמוס כרגע. כדאי לחכות כמה דקות וללחוץ \"המשך\": הסיכום ימשיך מהמקום שבו נעצר.",
    "Summary failed": "הסיכום נכשל",
    "The run failed:": "ההרצה נכשלה:",

    # -- the lecture list -------------------------------------------------------------------------------
    "Click a lecture to leave it out or put it back.": "לחיצה על הרצאה מוציאה אותה או מחזירה אותה.",
    "Select all": "בחירת הכול",
    "Choose a course to see its lectures.": "בוחרים קורס כדי לראות את ההרצאות שלו.",
    "No lectures found in this course yet.": "עוד לא נמצאו הרצאות בקורס הזה.",
    "A transcript with no slides": "תמלול בלי שקפים",
    "A transcript of its recording is used too.": "גם תמלול ההקלטה שלה בשימוש.",
    "Click to leave it out.": "לחיצה מוציאה אותה.",
    "Click to summarize it.": "לחיצה מסכמת אותה.",
    "Summarized (free)": "סוכם (בחינם)",

    # -- Transcribe -------------------------------------------------------------------------------------
    "Turn lecture recordings (L1.mp4, L2.m4a, L3.mp3, …) into subtitles and transcripts on your GPU cluster.":
        "הופכים הקלטות של הרצאות (L1.mp4, L2.m4a, L3.mp3, …) לכתוביות ולתמלולים על קלאסטר ה־GPU שלך.",
    "Scan": "סריקה",
    "The course whose lecture recordings to transcribe. Every recording in it with no .srt beside it is listed below. "
    "Its .srt lands next to it, and the transcript in Recordings/Transcripts, where Summarize picks it up.":
        "הקורס שאת הקלטות ההרצאות שלו מתמללים. כל הקלטה בלי קובץ .srt לידה מופיעה למטה. קובץ ה־.srt נשמר לידה, "
        "והתמלול ב־Recordings/Transcripts, משם הסיכום לוקח אותו.",
    "Cluster settings": "הגדרות הקלאסטר",
    "Set up transcription first:": "קודם צריך להגדיר את התמלול:",
    "Checking the cluster…": "בודק את הקלאסטר…",
    "Couldn't check the cluster: {error}": "לא הצלחתי לבדוק את הקלאסטר: {error}",
    "Every recording in this course already has subtitles.": "לכל ההקלטות בקורס הזה כבר יש כתוביות.",
    "Choose a course to see its recordings.": "בוחרים קורס כדי לראות את ההקלטות שלו.",
    "{n} to transcribe": "{n} לתמלול",
    "Choose a course first.": "קודם בוחרים קורס.",
    "{done} of {total} transcribed": "{done} מתוך {total} תומללו",
    "Lost the connection to the cluster. Check the VPN; the app keeps retrying for {minutes} minutes.":
        "החיבור לקלאסטר אבד. כדאי לבדוק את ה־VPN; האפליקציה ממשיכה לנסות במשך {minutes} דקות.",
    "{n} failed": "{n} נכשלו",
    "{n} of {total} lectures failed. Press Transcribe to try them again.":
        "{n} מתוך {total} הרצאות נכשלו. לחיצה על \"תמלול\" תנסה אותן שוב.",
    "Transcription finished": "התמלול הסתיים",
    "{n} lecture(s) failed": "{n} הרצאות נכשלו",
    "{n} lecture(s) transcribed": "{n} הרצאות תומללו",
    "Transcription": "תמלול",
    "Some lectures failed.": "חלק מההרצאות נכשלו.",
    "Connected. The cluster folder is set up.": "מחובר. תיקיית הקלאסטר מוכנה.",
    "Connected, but there's no {folder} folder yet. Press Set up cluster.":
        "מחובר, אבל עוד אין תיקייה {folder}. לוחצים על \"הגדרת הקלאסטר\".",
    "Connected, but {folder} is missing submit.sh, transcribe.sbatch or transcribe.py. Press Set up cluster.":
        "מחובר, אבל ב־{folder} חסר submit.sh, transcribe.sbatch או transcribe.py. לוחצים על \"הגדרת הקלאסטר\".",
    "Connected, but sbatch isn't found there: is this a Slurm login node?":
        "מחובר, אבל sbatch לא נמצא שם: האם זה שרת כניסה של Slurm?",
    "Connected. Set up cluster is still running there (the model download takes 10-30 min); check again in a few "
    "minutes.":
        "מחובר. ההגדרה עדיין רצה שם (הורדת המודל לוקחת 10-30 דקות); כדאי לבדוק שוב בעוד כמה דקות.",
    "Connected, but the Whisper env or model isn't there yet. Press Set up cluster.":
        "מחובר, אבל סביבת Whisper או המודל עוד לא שם. לוחצים על \"הגדרת הקלאסטר\".",

    # -- Costs ------------------------------------------------------------------------------------------
    "What your summaries cost, per course, worked out from the tokens each call used.":
        "כמה עלו הסיכומים, לפי קורס, מחושב מהטוקנים של כל קריאה.",
    "Cancelled": "בוטל",
    "Show the tokens and what each chapter cost": "הצגת הטוקנים והעלות של כל פרק",
    "Tokens: input {input:,} · output {output:,} · cache write {write:,} · cache read {read:,} · {calls} API calls":
        "טוקנים: קלט {input:,} · פלט {output:,} · כתיבה למטמון {write:,} · קריאה מהמטמון {read:,} · {calls} קריאות API",
    "Show runs": "הצגת ההרצות",
    "Hide runs": "הסתרת ההרצות",
    "Cost per course": "עלות לפי קורס",
    "These costs are an estimate: the tokens each call reported, at Anthropic's prices. Your bill is in the "
    '<a href="{url}">Anthropic Console</a>.':
        "העלויות האלה הן הערכה: הטוקנים שכל קריאה דיווחה, לפי המחירים של Anthropic. החשבון עצמו נמצא "
        'ב־<a href="{url}">Anthropic Console</a>.',
    "No runs yet. After your first summary, this shows what it cost.": "עוד אין הרצות. אחרי הסיכום הראשון יופיע כאן כמה הוא עלה.",
    "Open last PDF": "פתיחת ה־PDF האחרון",
    "Show folder": "הצגת התיקייה",
    "Show PDF in folder": "הצגת ה־PDF בתיקייה",
    "Spent": "הוצאה",
    "Summaries": "סיכומים",
    "Courses": "קורסים",
    "Average per summary": "ממוצע לסיכום",
    "Refresh": "רענון",
    "{n} run": "הרצה אחת",
    "{n} runs": "{n} הרצות",

    # -- Settings ---------------------------------------------------------------------------------------
    "Saved on this computer only.": "נשמר רק במחשב הזה.",
    "the macOS Keychain": "מחזיק המפתחות של macOS ‏(Keychain)",
    "Windows Credential Manager": "מנהל האישורים של Windows",
    "Anthropic API key": "מפתח API של Anthropic",
    "Summaries are written by Claude, through your own Anthropic account: paste an API key here (it starts with "
    "sk-ant-). Save and test checks it with one tiny request. Add credit under Billing on console.anthropic.com.":
        "את הסיכומים כותב Claude, דרך חשבון Anthropic שלך: מדביקים כאן מפתח API (הוא מתחיל ב־sk-ant-). \"שמירה "
        "ובדיקה\" בודקת אותו בבקשה קטנה אחת. מוסיפים קרדיט תחת Billing באתר console.anthropic.com.",
    "Paste a new key: sk-ant-…": "הדבקת מפתח חדש: sk-ant-…",
    "Save and test": "שמירה ובדיקה",
    "Test": "בדיקה",
    "Remove": "הסרה",
    'Keys are made at <a href="{url}">console.anthropic.com</a>. The app keeps yours in {store}.':
        'יוצרים מפתחות באתר <a href="{url}">console.anthropic.com</a>. האפליקציה שומרת את שלך ב־{store}.',
    "Courses folder": "תיקיית הקורסים",
    "The folder with one subfolder per course. Both Summarize and Transcribe pick their course from it.":
        "התיקייה עם תת־תיקייה לכל קורס. גם הסיכום וגם התמלול בוחרים ממנה את הקורס.",
    "Appearance": "מראה",
    "Light or dark colors. System follows the {system} setting.": "צבעים בהירים או כהים. \"מערכת\" הולך לפי ההגדרה של {system}.",
    "System": "מערכת",
    "Light": "בהיר",
    "Dark": "כהה",
    "The app's language. Changing it restarts the app.": "שפת האפליקציה. החלפה מפעילה את האפליקציה מחדש.",
    "Applies the next time the app starts (a run is going now).": "ייכנס לתוקף בהפעלה הבאה של האפליקציה (יש הרצה פעילה עכשיו).",
    "Restart the app to switch: {error}": "צריך להפעיל את האפליקציה מחדש כדי להחליף: {error}",
    "Transcription cluster": "קלאסטר התמלול",
    'Transcribe runs Whisper on a Slurm GPU cluster you reach with ssh and a key (no password prompts). '
    '<a href="{url}">How to set it up</a>.':
        'התמלול מריץ את Whisper על קלאסטר GPU עם Slurm, שמתחברים אליו ב־ssh עם מפתח (בלי סיסמה). '
        '<a href="{url}">איך מגדירים</a>.',
    "Connection": "חיבור",
    "Jobs": "משימות",
    "Save": "שמירה",
    "Test connection": "בדיקת חיבור",
    "Set up cluster…": "הגדרת הקלאסטר…",
    "Set up cluster": "הגדרת הקלאסטר",
    "About": "אודות",
    "Open data folder": "פתיחת תיקיית הנתונים",
    "Project page": "דף הפרויקט",
    "Using ANTHROPIC_API_KEY from the environment (.env or the shell).": "משתמש ב־ANTHROPIC_API_KEY מהסביבה (.env או המעטפת).",
    "A key is saved.": "יש מפתח שמור.",
    "No key yet. Summaries need one.": "עוד אין מפתח. בלעדיו אי אפשר לסכם.",
    "Checking the key…": "בודק את המפתח…",
    "Remove key": "הסרת המפתח",
    "Remove the saved API key from this computer?": "להסיר את מפתח ה־API השמור מהמחשב הזה?",
    "Removed.": "הוסר.",
    "Saved.": "נשמר.",
    "Settings saved.": "ההגדרות נשמרו.",
    "Choose your private key": "בחירת המפתח הפרטי",
    "Connecting…": "מתחבר…",
    "This copies the app's cluster code into {folder} on {host} (replacing the scripts there, not your results), then "
    "runs setup.sh there: it makes the Python env with conda and downloads the Whisper model (~3 GB).\n\nThe first "
    "time takes 10-30 minutes. It keeps running on the cluster if you close the app; press Set up cluster again to "
    "watch it.":
        "הפעולה מעתיקה את קוד הקלאסטר של האפליקציה ל־{folder} ב־{host} (מחליפה את הסקריפטים שם, לא את התוצאות), ואז "
        "מריצה שם את setup.sh: היא יוצרת סביבת Python עם conda ומורידה את מודל Whisper (כ־3GB).\n\nבפעם הראשונה זה "
        "לוקח 10-30 דקות. זה ממשיך לרוץ על הקלאסטר גם אם סוגרים את האפליקציה; לחיצה נוספת על \"הגדרת הקלאסטר\" "
        "מציגה את ההתקדמות.",
    "Host": "שרת",
    "The login address, or a Host alias from your ~/.ssh/config": "כתובת הכניסה, או כינוי Host מתוך ~/.ssh/config",
    "User": "משתמש",
    "Your username on the cluster, unless the alias sets it": "שם המשתמש בקלאסטר, אם הכינוי לא קובע אותו",
    "Key file": "קובץ מפתח",
    "Your private key, if ssh doesn't find it by itself": "המפתח הפרטי, אם ssh לא מוצא אותו לבד",
    "Cluster folder": "תיקייה בקלאסטר",
    "Where Set up cluster puts the code; relative to your home folder": "לאן ההגדרה מעתיקה את הקוד; יחסית לתיקיית הבית",
    "Audio folder": "תיקיית שמע",
    "Where recordings are uploaded; relative to your home folder": "לאן ההקלטות מועלות; יחסית לתיקיית הבית",
    "Partition": "מחיצה (Partition)",
    "Empty uses the cluster's default; sinfo -s lists them": "ריק = ברירת המחדל של הקלאסטר; sinfo -s מציג אותן",
    "Preferred GPU": "GPU מועדף",
    "A Slurm GPU type, e.g. rtx_3090; empty takes any GPU": "סוג GPU ב־Slurm, למשל rtx_3090; ריק = כל GPU",
    "Fallback GPU": "GPU חלופי",
    "Used if the preferred one isn't free within a minute": "בשימוש אם המועדף לא מתפנה תוך דקה",
    "Excluded nodes": "שרתים מוחרגים",
    "Comma-separated, e.g. nodes that kill jobs at once": "מופרדים בפסיקים, למשל שרתים שהורגים משימות מיד",
    "Conda env": "סביבת Conda",
    "Empty for ~/.conda/envs/whisper": "ריק = ~/.conda/envs/whisper",

    # -- Updates ----------------------------------------------------------------------------------------
    "Update": "עדכון",
    "Updates": "עדכונים",
    "Starting…": "מתחיל…",
    "Updating: {step}": "מעדכן: {step}",
    "Update available: {n} new changes": "יש עדכון: {n} שינויים חדשים",
    "Update available: 1 new change": "יש עדכון: שינוי חדש אחד",
    "Update available: {n} new changes (see the top of the page)": "יש עדכון: {n} שינויים חדשים (בראש העמוד)",
    "Couldn't check for updates (no connection to GitHub?).": "לא הצלחתי לבדוק עדכונים (אין חיבור ל־GitHub?).",
    "The update failed; the app is as it was.": "העדכון נכשל; האפליקציה נשארה כמו שהייתה.",
    "Installing… the app will close and open again.": "מתקין… האפליקציה תיסגר ותיפתח שוב.",
    "Restarting…": "מפעיל מחדש…",
    "Couldn't start the installer: {error}": "לא הצלחתי להפעיל את ההתקנה: {error}",
    "Updated, but couldn't restart: {error}. Start the app again yourself.":
        "עודכן, אבל לא הצלחתי להפעיל מחדש: {error}. צריך לפתוח את האפליקציה שוב בעצמך.",
    "Downloading the new version… {pct}% of {mb} MB": "מוריד את הגרסה החדשה… {pct}% מתוך {mb}MB",
    "Downloading the new version… {mb} MB": "מוריד את הגרסה החדשה… {mb}MB",
    "What's new": "מה חדש",
    "Update now": "עדכון עכשיו",
    "Try again": "ניסיון חוזר",
    "Takes about a minute; the app closes and opens again.": "לוקח בערך דקה; האפליקציה נסגרת ונפתחת שוב.",
    "Pulls master with git, updates the Python packages and restarts the app.":
        "מושך את master עם git, מעדכן את חבילות Python ומפעיל את האפליקציה מחדש.",
    "The app updates from master on GitHub: whatever Eliya or Omer merged there, once GitHub has built it.":
        "האפליקציה מתעדכנת מ־master ב־GitHub: כל מה שאליה או עומר מיזגו לשם, אחרי ש־GitHub בנה אותו.",
    "Run from source, an update pulls master with git.": "בהרצה מקוד המקור, עדכון מושך את master עם git.",
    "Check now": "בדיקה עכשיו",
    "Install updates automatically": "התקנת עדכונים אוטומטית",
    "When something new is merged into master, the app installs it by itself as soon as no summary or transcription is "
    "running, and tells you what changed.":
        "כשמשהו חדש ממוזג ל־master, האפליקציה מתקינה אותו לבד ברגע שאין סיכום או תמלול פעילים, ומספרת מה השתנה.",
    "build {build}": "בנייה {build}",
    "unknown": "לא ידוע",
    "Checking…": "בודק…",
    "✓ Up to date": "✓ מעודכן",
    "Local build: it isn't on master's line on GitHub (it's newer, or from a branch), so there's nothing to update to.":
        "בנייה מקומית: היא לא על הקו של master ב־GitHub (היא חדשה יותר, או מענף), אז אין לאן לעדכן.",
    "No new build to install yet. GitHub builds each change to master in about 15 minutes.":
        "עוד אין בנייה חדשה להתקנה. GitHub בונה כל שינוי ב־master תוך כ־15 דקות.",
    "Checked": "נבדק",
}
