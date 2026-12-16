# Casewright marketing and SEO notes

The public page (`frontend/pages/landing.html`) is the site's main address for visitors who are not signed in; `/welcome`
shows it to everyone. Keep every claim here and on the page in line with
`README.md` and the [user guide](USER_GUIDE.md). Do not add testimonials, ratings, user numbers or logos
without real ones that you have permission to use.

## Positioning

**For** business school and management faculty **who** want current material in class, **Casewright** turns a news
article, report or spoken idea into a decision-focused teaching case with exhibits and a teaching note, **and** runs it
as a live quiz or class game. The professor reviews and edits everything before students see it.

One line: *Turn this week's news into tomorrow's case.*

## Search terms

These are starting choices, not measured data. Check volume and difficulty in a keyword tool, then refine
using Google Search Console after a few weeks.

| Search intent | Terms | Where on the page |
|---|---|---|
| Create a case | teaching case generator, business case study generator, AI case writer | Title, kicker, structured data |
| Write a case | how to write a teaching case, teaching note, case method | "How to use it", package section |
| Teach | live classroom quiz, case competition game, case-based learning | Quiz and Case Arena sections |
| Audience | MBA case studies, management education, AI for professors | FAQ, hero |

## Ready-to-use copy

Replace `[link]` with `https://your-address/`.

**Email to faculty**

> Subject: A teaching case from this week's news
>
> Casewright turns a news link, a report or your own idea into a teaching case with exhibits and a teaching note.
> You edit it before students see it, and you can run it as a live quiz or class game.
> Try it with an article you already have open: [link]
>
> Access is by invitation. Reply to this email if you would like a code.
> Please do not upload confidential or personal data, and check every case before teaching it.

**LinkedIn or X**

> This week's news can be next week's case. Casewright drafts the case, exhibits and teaching note from a link or
> report. You stay the editor. [link]

**Short description** (directories, newsletters)

> A web app for faculty that turns news and reports into teaching cases, with teaching notes, live quizzes and a
> class game.

## Launch checklist

1. Set `CASEWRIGHT_BASE_URL` to the public `https://` address (Render sets its own; set it for a custom domain).
2. Check that `/`, `/robots.txt` and `/sitemap.xml` show that address.
3. Add the site to Google Search Console and Bing Webmaster Tools, submit `/sitemap.xml`.
4. Test the structured data with Google's Rich Results Test and the preview card with LinkedIn Post Inspector.
   The markup deliberately has no price or rating, so do not expect a rich result for it (Google also limits
   FAQ results to few sites). Never add ratings or reviews to satisfy the test; add them only when real ones exist.
5. Link to the site from your institution's site. Links from relevant pages matter more than meta tags.
6. Analytics is not included. The content security policy blocks outside scripts, so adding it needs a code change
   and an update to the privacy notice.

## Social preview image

`frontend/landing/og-image.png` (1200 x 630). Replace it if the headline or branding changes.
