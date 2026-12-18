"""AI lab research scanner — polls canonical AI lab feeds.

Direct source for cutting-edge research: Anthropic, OpenAI, DeepMind,
Google Research, Hugging Face Papers, Microsoft Research. Emits one trigger
per post it has never emitted before. Surfaces as CIVILIZATION-domain
research input for the self-modification bridge.

Two things here are load-bearing and were both missing until 2026-08-18,
when a Jul-24 post ("Introducing Claude Opus 5") won the global workspace
eight separate times over twelve days and bought a harness wake:

1. DEDUPE IS PER-ITEM AND PERSISTENT (`ai_labs_seen.json`), the same "seen
   link" shape the sibling example scanners use. The 30-minute `_CACHE_TTL`
   is a FETCH cache, not a dedupe — it only limits how often we hit the
   network — and past the TTL each feed is re-fetched CONDITIONALLY
   (If-None-Match / If-Modified-Since from its last 200, kept per URL
   under `feeds` in the cache file), so an unchanged feed answers 304
   with no body and its parsed items are reused. Engine-level habituation (`HABITUATION_HOURS`, default 6) is a
   rate limiter, not a dedupe either: without a seen-set, a post that stays
   at the top of a feed re-fires every 6 hours forever. On a cold start the
   seen-set is baselined SILENTLY (whole feed marked seen, zero triggers) so
   deploying this never dumps a month of back-catalogue into the workspace.

2. RELEVANCE IS THE POST'S SUBJECT, NOT A CONSTANT, AND IT NEEDS RANGE.
   WorldSignals prices a trigger at 0.25 + 0.4*relevance + 0.2*urgency, so a
   hardcoded relevance=0.75 put EVERY fresh lab post at exactly 0.600 -- the
   wake floor, cleared by a margin of zero. That is how a government-policy
   announcement bought a Claude session on 2026-08-18 20:11Z: the topic
   never entered the math.

   The first fix that morning added ONE demotion tier, which took the
   subject from 1 value to 2 -- still near-constant. It held for 3h25m: at
   23:48Z an OpenAI customer case study ("How NVIDIA scales expertise with
   ChatGPT Work") bought a session on the identical 0.600, because it is
   marketing rather than public affairs and the word list only knew the
   latter. A word list stops the shape it was written for; only range stops
   the class. So relevance is three tiers, and the classes are ordered by
   what they DO to a builder:

     HIGH (0.95, bids 0.68)  ships something to build on -- a model launch,
                             pricing, API/SDK, a deprecation.
     DEFAULT (0.75, bids 0.60)  unrecognized on a curated feed. Fails OPEN.
     FIREHOSE (0.40, bids 0.46)  unrecognized on a feed with a daily quota.
                             See 4 below.
     NON-WORK (0.40, bids 0.46)  the lab talking about itself -- public
                             affairs (policy, regulation, elections,
                             appointments, partnerships, economic-index
                             reports) AND promotion (customer case studies,
                             enterprise success stories). Real news, no
                             bearing on building on these APIs.

   NON-WORK is checked FIRST and wins over HIGH: a case study names the
   product it is selling ("...with GPT-5.6 Sol"), so letting a model token
   promote it would re-open the exact hole. Range is what makes the gate
   survive a floor that MOVES -- the wake floor self-calibrates
   (act/floor_calibration.py), and at 0.600 every non-demoted post cleared
   it by zero while three more such winners would have ratcheted it to 0.65
   and silenced the whole feed, model launches included. HIGH sits above
   that.

4. FAIL-OPEN IS A PROPERTY OF THE FEED, NOT A CONSTANT.
   DEFAULT was set to 0.600 and described as both "fails OPEN" and "sits
   below the floor". Those cannot both hold, because the floor MOVES: it is
   p90 of the last 50 ambient winners + 0.05, and it had settled at 0.590 by
   2026-08-19T02Z. So DEFAULT cleared it -- by 0.007 and by 0.008 -- and
   bought two consecutive Claude sessions 36 minutes apart, at 02:08Z and
   02:44Z, both for HuggingFace daily-paper abstracts (evolution strategies
   for LLM agents; 3D Gaussian Splatting generation). Neither ships anything.

   Worse, the same posts were what SET the 0.590. Over the 51 world_signals
   winners of 2026-08-18, ambient chatter bid 0.51-0.55 and the only samples
   above it were ai_labs DEFAULT items at 0.597-0.600. A high-volume feed
   priced at exactly the floor is a self-referential trap: its own bids
   become the p90, the p90 lifts the floor toward 0.65, and HIGH's 0.68 is
   left with 0.03 of headroom before model launches go silent too.

   The volume is what makes it a trap, and the volume is a property of the
   FEED. anthropic/openai/deepmind publish when something happened; hf_papers
   serves a fixed ten a day whether or not it did, so on that feed
   "unrecognized" is the base case rather than a near-miss, and fail-open
   pays wake price for the whole quota. `_FIREHOSE_LABS` prices unrecognized
   items from those feeds at NON-WORK level. They still enter the workspace
   as research input -- bidding into the workspace is not the same as buying
   a session. Fail-open is kept intact on the six curated feeds, where the
   whole record shows no DEFAULT-tier wake that was not a subject the word
   lists have since learned.

   NOT fixed by this, and worth knowing: the floor still chases whatever the
   loudest routine source is, and HIGH is a fixed 0.68. If ambient chatter
   ever drifts above 0.63, model launches go deaf and no change in this file
   can stop it.

5. A LAB APPLYING AI TO ANOTHER SCIENTIFIC FIELD IS ALSO NOT BUILDER NEWS.
   A post about weather forecasting, quantum chemistry, protein folding, or
   drug discovery is real research from the lab itself, so it is neither
   public affairs nor promotion -- the existing NON-WORK checks miss it --
   and it carries no HIGH-tier language (no "introducing", no model
   name+version, no API/pricing), so it lands on DEFAULT and buys a full
   wake same as any model launch. This is not a one-off: [deepmind]
   "WeatherNext: AI model achieves breakthrough in forecasting cyclones"
   won the workspace three times in 30h (2026-08-06 to -08), and
   [msft_research] "Broadening access to Skala creates a faster path to
   predictive DFT" won again on 2026-08-20 -- a brand-new post, so the
   dedupe fix in (1) does not touch this, only a subject check does.
   Demoted the same way as public affairs/promo: checked FIRST, before
   HIGH, on title+summary.

3. URGENCY DECAYS WITH PUBLISH AGE. Feed order is not recency order —
   anthropic.com/news leads with a pinned/featured block, so its FIRST card
   was a month old while the newest post sat fifth and was never reached.
   A trigger's numbers have to be evidence: a constant urgency means the bid
   is identical whether the item is an hour old or a year old. Age unknown
   (unparseable date) fails OPEN at the fresh value — a parser regression
   must not silently make the scanner deaf.

6. THE PUBLIC-AFFAIRS LIST ITSELF STILL GOES STALE, SAME AS ANY WORD LIST.
   [openai] "Introducing AI Futures" won the workspace at HIGH on 2026-08-20
   20:13Z: the title's "Introducing" satisfies _HIGH_RELEVANCE_RE, and the
   post is a societal-impact essay ("...reshape power, governance, the
   economy, and individual freedom") -- public affairs by kind, same as the
   2026-08-18 "Strengthening Democratic Oversight in National Security"
   post that started this tier -- but it uses none of that post's words.
   Not fixed by adding "governance": the comment above _PUBLIC_AFFAIRS_RE
   already flags "governance" as a term with a technical reading (see
   test_work_posts_keep_the_operational_relevance's "AI governance for
   model deployment", which must stay DEFAULT), so a bare match there would
   re-open the hole point 2's "policy" caveat was written to avoid. "power"
   is worse -- compute/processing "power" is routine builder vocabulary.
   "individual freedom" has no such reading and is the phrase this post
   actually turns on; added alone rather than paired with either broader
   word.

7. GEOSPATIAL/MOBILITY RESEARCH IS THE SAME CLASS AS 5, NOT A NEW ONE.
   [google_res] "How mobility gives language models a deeper understanding
   of place" won the workspace on DEFAULT at 0.66 on 2026-08-21: real Earth
   AI research (visit-intent prediction, price-level classification,
   busyness estimation from anonymized mobility data), zero shipping
   language, so same miss as WeatherNext/Skala -- "AI applied to a field"
   just has more fields than the four point 5 enumerated. Extended
   `_SCI_DOMAIN_RE` rather than adding a point 8 next time this class
   recurs with a still-different field; the pattern is the category, not
   each individual subject.

8. EVALUATION-GOVERNANCE WORK WITH OUTSIDE INSTITUTES IS PUBLIC AFFAIRS.
   [deepmind] "Piloting the world's first double-blind AI evaluations"
   bought a wake on DEFAULT at exactly 0.600 vs a 0.590 floor on
   2026-08-27 — the first curated-feed DEFAULT wake since point 4 was
   written. The post: a methodology pilot with the Singapore AI Safety
   Institute, OpenMined, AVERI and MLCommons — assurance infrastructure
   for evaluators and institutes, nothing that changes what a builder can
   build or what it costs. The deepmind feed's summary is the title
   verbatim, so the headline was the only evidence available. Two things
   deliberately NOT done: "piloting" was not added to _HIGH_RELEVANCE_RE
   (this post is the proof that a pilot is not a launch, even though it
   rhymes with "previewing"), and bare "evaluation" was not demoted (it
   has a technical reading — see test_work_posts_keep_the_operational_
   relevance's "cybersecurity evaluations" title, which must stay
   DEFAULT). "double-blind" is the phrase-level tell — clinical-trial
   vocabulary no shipping post uses — and "safety institute(s)" names the
   institutional class directly, for the sibling posts that will phrase
   the same news as a partnership.

9. A LAB'S COMMERCIAL DECISION ABOUT ANOTHER COMPANY IS PUBLIC AFFAIRS TOO.
   [openai] "Our decision on Cursor following its acquisition by SpaceX" —
   summary "Our decision to wind down our contract providing OpenAI models
   to Cursor following its acquisition by SpaceX" — bought a wake on DEFAULT
   at 0.600 (modulated to 0.66) on 2026-08-29 02:12Z. The docstring's
   tier-one list has NAMED "org partnerships" since 2026-08-19 and the regex
   has matched `partnership` / `partnering with` ever since, but this is the
   same class arriving through its other door — M&A and the ENDING of a
   commercial relationship rather than the announcing of one — and none of
   that vocabulary was present. A single vendor's decision about a single
   customer changes nothing a builder can build: the models, the API, and
   the price are all where they were.

   The trap here is that the obvious word is the one you must NOT take.
   "Wind down" is exactly how a real model sunset is phrased, and NON-WORK
   is checked FIRST and wins over HIGH — so demoting the bare phrase would
   make the scanner deaf to deprecations, which are HIGH by definition.
   Same for bare "contract" (API contract, data contract) and bare
   "acquisition" (data acquisition). So the match is a VERB+OBJECT grammar
   — winding down / terminating / renewing / signing a contract, agreement
   or deal — which only the commercial sense produces, plus "acquisition
   by" / "acquired by" / "merger" for the M&A half and "our decision on"
   for the corporate-statement headline grammar (the sibling of the
   "statement on" / "letter to" already in the list).

10. ONE FEED PUBLISHES ITS OWN SUBJECT, SO STOP GUESSING IT. [google_res]
   "Mapping global methane emissions from space with deep learning" won a
   wake on DEFAULT at 0.600 against a 0.590 floor on 2026-09-01 18:51Z.
   Same class as points 5 and 7 -- AI applied to another field -- and the
   third round of it. What is different is that google_res's RSS
   <description> is not prose at all: it is a label from Google's published
   research-areas taxonomy ("Climate & Sustainability"). That makes this
   feed simultaneously the WORST case for the vocabulary rules, since with
   no prose in the summary every demotion regex has only the title to read,
   and the ONLY feed that hands the subject over as structured data.
   Measured on the full live RSS window (100 items, not the 8-item cache):
   35 sit in off-domain categories and 31 of them score DEFAULT, against
   the 3 that two rounds of subject-phrase work had caught. Points 5 and 7 each
   added the field that had just burned us; there are more fields than a
   word list can hold, and Google has already enumerated them. See
   _OFF_DOMAIN_CATEGORIES -- including why this is the one demotion asked
   AFTER the HIGH check when every other one is asked before it.

11. THE LAB PAYING FOR A CAUSE IS PUBLIC AFFAIRS, AND THE MONEY IS THE TELL.
   [openai] "Supporting independent journalism in Ukraine" -- "OpenAI, AIRPPU
   and WAN-IFRA launch an AI program to help Ukrainian news organizations
   strengthen innovation, resilience, and independent journalism" -- scored
   DEFAULT 0.75, bid 0.600 against a 0.500 bar and bought a session on
   2026-09-07 12:14Z. Nothing in it moves what a builder can build or what it
   costs: NGOs are the partners, journalists are the beneficiaries, and no
   model, price or endpoint changes.

   The tier is not new -- this list has named "philanthrop" and nonprofits
   since 2026-08-18. Two separate gaps let this through.

   First, `\bnonprofit\b` was decoration: the word boundary cannot match
   "nonprofits" and the hyphen splits "non-profit", which between them are
   every form the posts actually use. Measured over the live openai window
   (1173 items) the old spelling caught ZERO of the four nonprofit posts,
   including "Introducing OpenAI" itself.

   Second, the class is bigger than one wake and it was worth measuring
   before writing vocabulary. Over the same 1173 items, 16 posts belong to
   this tier and sit above it -- four of them at HIGH, because "Announcing
   the OpenAI Safety Fellowship", "Announcing the initial People-First AI
   Fund grantees" and "Introducing OpenAI Academy for News Organizations"
   all open with launch verbs. That is the highest price this scanner can
   pay, spent three times on grant announcements, and it is only avoided
   because NON-WORK is checked FIRST (point 2).

   The trap here is the same one point 9 names, in a new word: "grant" is
   the obvious match and the one you must NOT take. `GRANT SELECT`, an OAuth
   grant type, "grant access to your org" -- a bare match reaches permissions
   and billing copy, and billing copy is where pricing posts live, which are
   HIGH by definition. So the money half is grammar (a grant PROGRAM or FUND,
   funding/awarding grants, a sum "in grants", grants FOR research) and the
   sector half is phrases with no builder reading at all (independent
   journalism, press freedom, newsroom, civil society, human rights,
   humanitarian, disaster response). Four of those sectors have never fired;
   they are included on point 8's standard, because the alternative is one
   wake per sector while the list learns them one funeral at a time.

   One shape carries no money word and no sector word: "The Newsroom AI
   Catalyst: a global program with WAN-IFRA", whose RSS summary is EMPTY,
   so the title is the only evidence. `_ORG_PROGRAM_RE` handles it as
   partnership grammar rather than by extending the sector list -- and
   case-SENSITIVELY, because "the developer program with new API tiers" is
   the same string shape with a lowercase tail and is a launch.

   EXTENDED 2026-09-08. The money half above is grant-shaped, and the class
   has a second noun. [openai] "Daybreak for Frontline Defenders: $1B to
   protect essential services" -- "A $1 billion commitment expands access to
   frontier cyber AI" -- was sitting at DEFAULT 0.75 in the live cache on the
   day the rule above shipped: the next wake of this class, already queued,
   missed because it says "commitment" and not "grant".

   Same discipline, same reason. A bare "commitment" is "our commitment to
   reliability" on every status page and "investment" is what every
   infrastructure post calls itself, so the SUM is the discriminator -- the
   same device the "$40.5M in unrestricted grants" adjective slot uses. Both
   orders are matched, because the feed writes it both ways ("$1 billion
   commitment", "commits $7.5M").

   Four items match across 1384 live items, and all four are the lab pledging
   money to an outside institution: Daybreak, the $7.5M Alignment Project
   grant, [deepmind] Google's $40M Genesis Mission commitment, and
   "Introducing NextGenAI" ("OpenAI commits $50M in funding and tools to
   leading institutions"). The last is at HIGH and goes quiet -- the same
   trade this point already accepted three paragraphs down for the Safety
   Fellowship and the People-First AI Fund grantees, on the same reasoning: a
   philanthropy announcement that opens with a launch verb is still a
   philanthropy announcement, and the launch verb does not get a vote.

   Measured end to end over 1283 live items (openai 1173, deepmind 100,
   msft_research 10): 17 posts change tier, all downward, zero promotions.
   Honest cost, so a later reader can weigh reverting: ONE of the 17 is an
   arguable keep -- "Accelerating the cyber defense ecosystem that protects
   us all", whose summary pairs "$10M in API grants" with a real model
   variant (GPT-5.4-Cyber). It goes quiet. Special-casing it would mean
   letting a model token override a demotion, which is precisely the hole
   point 2 was written to close, so the model token does not get a vote.

12. THE LAB'S ECONOMIC NARRATIVE IS PUBLIC AFFAIRS, AND IT IS A CONTENT LINE.
   [openai] "The Work Now Within Reach" -- "Explore how more capable,
   affordable AI can expand the work people and businesses can accomplish
   -- and make growth more economical" -- scored DEFAULT 0.75, bid 0.600
   against a 0.500 bar and bought a session on 2026-09-08 13:10Z. It names
   no model, no price, no endpoint. It is an essay about AI and the economy.

   The tier is not new -- this list has named "economic index" and "economic
   research" since 2026-08-18. What was wrong is that those are two SURFACE
   FORMS of a standing content line, not the line itself: OpenAI ships
   Economic Blueprints per country, an economic-opportunity/Jobs Platform
   program, economic-impact studies, and the essays that carry them. The
   list was learning that line one headline at a time.

   Measured over 1384 live items (openai 1174, deepmind 100, google_res 100,
   msft_research 10): 12 posts change tier, all downward, zero HIGH
   collateral. The 12 are the four national Economic Blueprints, the Jobs
   Platform launch, the OpenAI Foundation's $1B, the Stargate Michigan
   campus, "Seizing the AI opportunity", two economic-impact research posts,
   the new economic analysis, and the wake itself.

   The trap is the one points 9 and 11 name, in a third word. The obvious
   match is the bare stem `economic*` -- and it is the one you must NOT
   take. Measured, it is nearly right: 17 demotions, still zero HIGH
   collateral. But three of the 17 mention economics only in passing, and
   two of those are real work: "Measuring Goodhart's law" states the law's
   origin as an economics idea inside a reward-hacking research post, and
   [google_res] "Optimizing cloud economics with linear elastic caching" is
   cost engineering, which is exactly what a builder acts on. So the match
   is grammar again -- economics paired with a POLICY/PROGRAM noun
   (blueprint, opportunity, impact, analysis, index, research, policy,
   growth), or growth and economics inside one clause, which is a macro
   claim no builder post makes.

   Honest cost, so a later reader can weigh reverting: the third passing
   mention is "Measuring the performance of our models on real-world tasks"
   (GDPval, "real-world economically valuable tasks"), an eval release and
   an arguable keep. The noun-pair grammar spares it, deliberately -- an
   eval a builder can run against is closer to work than to narrative.

13. A PODCAST EPISODE IS A CONVERSATION, AND THE URL SAYS SO. [msft_research]
   "Called to serve: Tech, research, and positive impact with Chris White" --
   "Lab Director Chris White has worked on research challenges with
   real-world implications -- from new approaches to wartime data analysis to
   tools for combating human trafficking" -- scored DEFAULT 0.75, bid 0.600
   and bought a session on 2026-09-08 16:51Z. It is a career-profile
   interview. No model, no price, no endpoint, nothing to build with.

   This is point 10's mechanism in a second place, and that is the whole
   reason it is worth writing. The show names are unbounded -- Abstracts,
   Ideas, Collaborators, What's Your Story, AI Testing and Evaluation, The
   AI Revolution in Medicine, Called to serve -- and Microsoft adds series
   faster than a title list can learn them, which is precisely the "one
   funeral at a time" failure points 5, 7 and 10 each paid for. But the
   FORMAT is not guessed at all: the publisher files every episode under a
   `/research/podcast/` path and every blog post under a different one. Same
   discipline as reading google_res's category -- structured data the feed
   already hands over -- and it needs no vocabulary, so it cannot drift.

   Measured 2026-09-08 on the full live msft_research window (250 items over
   904 days, walked page by page; the feed serves 10 at a time and the cache
   holds 8): 68 are podcast episodes, 57 of them score DEFAULT, and ZERO of
   the 68 score HIGH. That last number is the case for the rule -- across
   two and a half years of a show-heavy feed, the format has never once
   carried a shipped thing, so the demotion has no measured collateral.

   Priced honestly, because 57 is not the number that matters: those 68 are
   mostly 2024-2025 archive. In the last 365 days only 7 podcast episodes at
   DEFAULT arrived -- one per 52 days. So this rule is worth ~7 avoided
   sessions a year, not 57. It ships anyway because the floor cannot learn
   this on its own: QUANTILE is 0.9, so a source arriving once per 52 days
   is ~0.1% of cycles and moves the p90 floor by nothing, forever (the
   arithmetic `test_floor_ratchet_arrival_rate.py` pins). A rare, worthless
   source is exactly the case the demotion tiers exist to price.

   ASKED AFTER THE HIGH CHECK, for point 10's reason and not for caution: a
   URL is evidence about a post's FORMAT, and a lab could in principle
   announce a shipped thing on a podcast page. Zero of 68 did, so this
   placement changes no measured outcome -- it keeps the escape hatch open
   for the 69th.

   Left out on purpose: a `/video/` or `/webinar/` sibling. Neither path
   appears in the live window, and point 8's standard (include a sector that
   has never fired, rather than learn it one funeral at a time) applies to
   vocabulary lists, where the alternative is guessing. It does not apply
   here: a path segment that the publisher does not use is not a gap in a
   word list, it is a rule with no subject.

14. A PARTNERSHIP TITLED AS "X AND Y PARTNER TO <VERB>" STILL BID 0.60. The
   2026-10-23 02:05 EDT wake (briefing zugamind_briefing_j0c8_m9z): [curated]
   "OpenAI and Poland's NASK partner to advance AI safety and security" scored
   DEFAULT and bought a session -- no ship, no pricing, nothing a builder acts
   on. The org-partnership class has been named since 2026-08-19, but every
   pattern for it needs a "with" ("partners with", "partnering with") or the
   noun ("partnership"), and this headline has neither.

   "partners? to <verb>" alone is not the grammar: builder copy says "launch
   partners to test the new API" and "available to our partners to build
   with GPT-X", and NON-WORK reads the summary too, so a real launch carrying
   that sentence would drop from HIGH. Dropping the "s" is not it either --
   "Anthropic partners to expand Claude access" is the singular-subject form
   of the same announcement. What both announcement forms have and the
   builder copy does not is a NAMED SUBJECT opening the headline: one or two
   capitalised org names, then the verb. So `_LAB_PARTNER_VERB_RE` is
   case-sensitive (the capital is the discriminator, as for _ORG_PROGRAM_RE)
   and anchored at the start of the combined text, which is the title.

   A memorandum of understanding is the same announcement in its other
   standard phrasing, named directly rather than left for its own wake.

   Measured 2026-10-26 over 1532 live RSS items (openai 1322, deepmind 100,
   google_res 100, msft_research 10) plus the 56-item cache: 7 change, all
   DEFAULT -> NON-WORK, zero HIGH collateral. Six are "X and Y partner to"
   headlines (NASK, Hugging Face, Dell, Malta, PNNL, Snowflake) and one is a
   Department of Energy collaboration whose summary names an MoU. "OpenAI and
   Dell partner to bring Codex to ..." is the closest call; it is the same
   trade "partners with" has made since 2026-08-29.

15. A CONSUMER CHATGPT FEATURE IS NOT BUILDER NEWS EITHER, AND OPENAI HEADLINES
   IT IN A SHAPE OF ITS OWN. Dec 14 2026 14:46 ET, briefing
   zugamind_briefing_4c_tssnb: [openai] "Meet Skydive" -- RSS summary "Skydive
   lets ChatGPT see and operate your Mac in real time. Give it typed or voice
   instructions and guide it while it works." -- scored DEFAULT 0.75, bought a
   paid session, and named no API, SDK, developer or model term anywhere the
   scanner reads (point 1247's seasonal-campaign fix does not cover it: no
   holiday vocabulary, no case-study buyer). Split into hm-#1254.

   OpenAI titles its own consumer app features two ways neither prior tier
   catches: "Meet <Name>" and "Introducing <Name> in ChatGPT". Matched on the
   title alone and demoted only when the SUMMARY also carries no builder term
   -- both shapes are also how a real launch could in principle be headlined
   ("Meet GPT-6" reads identically to "Meet Skydive" until the summary is
   read), so the guard case this tier must not silence is "Introducing GPT-X
   in ChatGPT, now available in the API", which stays HIGH because its
   summary names the API. Scoped to lab=openai: it is the one curated feed
   that ships a consumer app's feature log under these headlines, where the
   others ship research and platform news.

16. "POLICY PRINCIPLES" IS THE SAME ESSAY AS "POLICY IDEAS", NOT A NEW CLASS.
   Dec 15 2026 22:11Z, briefing zugamind_briefing_6f964114: [anthropic]
   "Policy principles for embedding independent evaluators in frontier AI
   companies" scored DEFAULT 0.75 and bought a session (hm-#1261). It is the
   same public-affairs essay "policy ideas" already demotes since the
   2026-08-18 wake; the list just never learned this surface form of it.
   Matched as the narrow phrase "policy principles", not the bare "policy"
   stem -- the comment above this pattern already explains why bare "policy"
   stays out (an RL "policy" is technical, and "A new policy gradient method
   for agent training" must keep its DEFAULT reading).

Stdlib only. Failure-silent per scanner contract. Cached 30min on disk.
"""
from __future__ import annotations

import calendar
import email.utils
import html as html_lib  # aliased -- _parse_anthropic_html's `html` param shadows the module
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from foundation.text_format import truncate_title
from foundation.fs import atomic_write_text
from scanners.safe_http import decode_body
from scanners import safe_http
from scanners.seen_items import read_seen, write_seen

logger = logging.getLogger("zugamind.scanners.ai_labs")

_TIMEOUT = 8.0
_CACHE_TTL = 1800
_MAX_TRIGGERS = 4
_SEEN_MAX = 800     # seven feeds x eight items = 56 keys/sweep; this holds ~2 weeks
_FRESH_HOURS = 24   # published inside this window scores full urgency
_STALE_HOURS = 72   # published beyond this scores zero — backlog, not news
_RELEVANCE_HIGH = 0.95      # ships something to build on — bids 0.68 fresh, clears a moving floor
# Fails OPEN, and "open" here means ABOVE the floor, not near it. Fresh, this
# bids 0.600 against a raw floor measured at 0.4943-0.5900 over 6.8 days —
# above its every observed value, so on a curated feed an unrecognized subject
# is not a near-miss that might wake, it is a wake. Nine did in that window,
# 100% conversion, the largest single wake consumer in the system. Nothing
# downstream prices it: a 90th-percentile floor answers only to the top 10% of
# cycles and no one source is that frequent (tests/act/test_floor_ratchet_
# arrival_rate.py). Every gap in the vocabulary above is therefore billed at
# one Claude Code session, which is what makes the demotion tiers load-bearing
# rather than tidy.
_RELEVANCE_DEFAULT = 0.75   # unrecognized subject on a curated feed — bids 0.60 fresh
_RELEVANCE_FIREHOSE = 0.40  # unrecognized subject on a firehose feed — bids 0.46 fresh, under the floor
_RELEVANCE_NON_WORK = 0.40  # the lab talking about itself — bids 0.46 fresh, under the floor
# Feeds that publish a fixed quota per day regardless of whether anything
# happened. On these, "unrecognized" is the BASE CASE, not a near-miss, so
# fail-open prices the whole quota at wake level — see the FIREHOSE section of
# the module docstring. FIREHOSE and NON_WORK price the same today for
# different reasons; they are separate constants so either can move alone.
_FIREHOSE_LABS = frozenset({"hf_papers"})

# NON-WORK, tier four: the feed's OWN category says the post is off-domain.
# google_res is the one feed here whose RSS summary is not prose but a label
# from Google's published research-areas taxonomy. Two consequences, pulling
# opposite ways: with no prose to read, every demotion regex above sees only
# the title on this feed -- and the subject arrives as structured data, so it
# does not have to be guessed at all.
#
# Measured 2026-09-01 on the full live RSS window (100 items, not the 8-item
# cache): 35 items sit in the categories below and 31 of them score DEFAULT,
# each one priced to buy a Claude session on publication. Two prior rounds of
# adding subject phrases (points 5 and 7, and the 2026-08-29 health/weather
# extension) catch 3 of the 34 non-launch ones between them. That gap is the
# case for reading the category: "AI applied to another field" has more fields
# than a word list can enumerate, and this publisher has already enumerated them.
#
# The wake that prompted it: "Mapping global methane emissions from space with
# deep learning" / "Climate & Sustainability", 18:51Z, DEFAULT at 0.75 -> bid
# 0.600 against a 0.590 floor. `climate model` and `climate change` are BOTH
# already in _SCI_DOMAIN_RE, and neither is what that headline says.
#
# ASKED AFTER THE HIGH CHECK -- the one demotion here that is, and the reason
# is not caution, it is a difference in what the evidence proves. A phrase is
# evidence about what a post DOES; a category is evidence only about which
# shelf it sits on, and a lab can ship a real tool from any shelf. Measured
# proof in the same 100 items: "Introducing Groundsource: Turning news reports
# into data with Gemini" is filed under Climate & Sustainability and is a
# genuine launch. Checked first, this rule would have silenced it.
#
# Left out on purpose: "Education Innovation" (3 items), because one of them
# is "Testing LLMs on superconductivity research questions" -- an LLM
# capability eval, which is builder evidence wearing a domain label -- and no
# wake has come from that category yet. The rest of the taxonomy (Generative
# AI, Algorithms & Theory, Machine Intelligence, NLP, Data Management, Machine
# Perception, Security/Privacy, HCI) is 64 of the 100 and stays DEFAULT.
#
# Honest cost, so a later reader can weigh reverting: two of the 31 are
# arguable keeps -- "Science One Framework: A verifiable autonomous research
# framework" and "Exploring a space-based, scalable AI infrastructure system
# design". They go quiet. That is the price of not paying for the other 29.
_TAXONOMY_LABS = frozenset({"google_res"})
_OFF_DOMAIN_CATEGORIES = frozenset({
    "climate & sustainability",
    "earth ai",
    "health & bioscience",
    "general science",
    "quantum",
    # The lab talking about itself -- tier one by kind, arriving as a category
    # instead of a phrase.
    "year in review",
    "conferences & events",
})

# NON-WORK, tier five: the item's OWN URL says the post is a podcast episode.
# Point 13 of the module docstring has the measurement and the reasoning; the
# short version is that the show names are unbounded and the path segment is
# not, so this reads the publisher's own filing instead of guessing at titles.
#
# Matched as a whole path SEGMENT, not a substring, and that is load-bearing:
# `/blog/podcast-transcription-with-whisper/` is a real post about podcasts and
# must stay DEFAULT, while `/research/podcast/<slug>/` is an episode. Requiring
# the delimiter on both sides is what separates them. Query and fragment are
# stripped first so a `?ref=/podcast/` style parameter cannot reach the match --
# no live feed does that today, but the cost of ruling it out is one split.
#
# Applies to every lab, unlike the taxonomy rule above, because nothing here is
# feed-specific: any publisher that files episodes under a podcast path gets the
# same verdict. In practice only msft_research does -- one podcast link in the
# 405-link seen history -- so this is future-proofing that costs nothing, not a
# claim that the other feeds have a podcast problem.
_PODCAST_PATH_RE = re.compile(r"/podcasts?(?:/|$)", re.I)
# Same kind as the podcast segment: the publisher filed the post as a customer
# story (an ad with a named buyer). Dec 14 2026 "At CodeRabbit, a designer turns
# ideas into software with Codex" (openai.com/business/customer-stories/...)
# dodged both promo grammars on its "At X," head and woke a paid session at
# the 0.75 DEFAULT.
_CUSTOMER_STORY_PATH_RE = re.compile(r"/customer-stor(?:y|ies)(?:/|$)", re.I)
# Honors ZUGAMIND_DATA_DIR without importing foundation — scanners stay standalone.
_DATA_DIR = Path(os.environ.get("ZUGAMIND_DATA_DIR") or Path(__file__).resolve().parent.parent.parent / "data")
_CACHE_DIR = _DATA_DIR / "scanner_cache"


# Resolved per call, not bound at import: tests isolate this scanner by
# patching _CACHE_DIR alone (tests/conftest.py), and a module-level
# `_CACHE_FILE = _CACHE_DIR / ...` would keep pointing at the real data
# directory after that patch — which is exactly how the pre-2026-08-18
# constant let the suite read and overwrite the live cache.
def _cache_file() -> Path:
    return _CACHE_DIR / "ai_labs.json"


def _seen_file() -> Path:
    return _CACHE_DIR / "ai_labs_seen.json"


def _lab_history_file() -> Path:
    """lab -> epoch of that lab's first-ever successful sweep. Permanent,
    never cleared by an ordinary fetch failure -- unlike `feeds[url]` in the
    fetch cache, which is rebuilt from scratch every sweep and drops a URL
    entirely the moment it fails once. Exists so `scan_ai_labs` can tell "this
    lab has never produced an item before" apart from "this lab just had one
    bad sweep"; see the comment above the fetch loop for why that distinction
    is the whole fix for the per-feed cold-start problem."""
    return _CACHE_DIR / "ai_labs_lab_history.json"

# Feed audit: anthropic never had an RSS feed (404 since introduction; the
# /news and /research indexes ARE server-rendered, so scrape them), deepmind
# moved off /discover, meta_fair has no feed at all (removed), hf_papers RSS
# is auth-walled but the JSON API is open. Third field picks the parser.
_FEEDS = [
    ("anthropic",      "https://www.anthropic.com/news",                   "anthropic_html"),
    ("anthropic_res",  "https://www.anthropic.com/research",               "anthropic_html"),
    ("openai",         "https://openai.com/news/rss.xml",                  "rss"),
    ("deepmind",       "https://deepmind.google/blog/rss.xml",             "rss"),
    ("google_res",     "https://research.google/blog/rss/",                "rss"),
    ("hf_papers",      "https://huggingface.co/api/daily_papers?limit=10", "hf_json"),
    ("msft_research",  "https://www.microsoft.com/en-us/research/feed/",   "rss"),
]

_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _read_cache(ignore_ttl: bool = False) -> dict[str, Any] | None:
    """The fetch cache, or None past `_CACHE_TTL`. `ignore_ttl=True` returns
    a stale cache too — the refetch path needs its per-URL validators and
    items so an unchanged feed can answer 304 and be reused."""
    try:
        path = _cache_file()
        if not path.exists():
            return None
        # Explicit encoding — read_seen (scanners.seen_items) already reads its
        # file as utf-8; this one read it with the platform default, which is
        # cp1252 on the Windows host this runs on and silently mis-decodes any
        # non-ASCII byte in a cached title instead of raising where it'd be
        # noticed.
        d = json.loads(path.read_text(encoding="utf-8"))
        if not ignore_ttl and time.time() - d.get("ts", 0) > _CACHE_TTL:
            return None
        return d
    except Exception:
        return None


def _write_cache(payload: dict[str, Any]) -> None:
    try:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        atomic_write_text(_cache_file(), json.dumps(payload))
    except Exception:
        pass


def _read_seen() -> dict[str, float] | None:
    """None means COLD START — see scanners.seen_items.read_seen."""
    return read_seen(_seen_file())


def _write_seen(seen: dict[str, float], protect: "set[str] | None" = None) -> None:
    """`protect`: keys still on the feed, exempt from eviction. See
    scanners.seen_items.write_seen — recency alone evicts a pinned item
    first, because its stamp is first-seen and never refreshed."""
    write_seen(_seen_file(), seen, _SEEN_MAX, protect=protect)


def _item_key(it: dict[str, Any]) -> str:
    """Stable identity for one feed item. The permalink where a feed gives
    one; lab+title otherwise (hf_papers without an id, a malformed entry)."""
    link = (it.get("link") or "").strip()
    return link or f"{it.get('lab', '?')}|{it.get('title', '')}"


_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
# "Product Jul 24, 2026 Introducing ..." / "Aug 14, 2026 Announcements ..." —
# anthropic.com renders the date inside the card, in either position.
_TEXT_DATE_RE = re.compile(r"\b([A-Z][a-z]{2})[a-z]*\s+(\d{1,2}),\s+(\d{4})\b")


def _parse_date(value: str) -> float | None:
    """Epoch seconds from an RFC-822 (RSS), ISO-8601 (Atom/JSON), or
    "Mon D, YYYY" (scraped card) date. None when nothing parses."""
    value = (value or "").strip()
    if not value:
        return None
    try:  # RFC 822 — "Tue, 14 Aug 2026 09:00:00 +0000"
        dt = email.utils.parsedate_to_datetime(value)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
    except Exception:
        pass
    try:  # ISO 8601 — "2026-08-14T09:00:00Z"
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        pass
    m = _TEXT_DATE_RE.search(value)
    if m:
        month = _MONTHS.get(m.group(1).lower())
        if month:
            try:
                return datetime(int(m.group(3)), month, int(m.group(2)),
                                tzinfo=timezone.utc).timestamp()
            except ValueError:
                return None
    return None


# A frontier lab publishes three kinds of thing, and they are worth
# different amounts to someone BUILDING on the APIs.
#
# NON-WORK, tier one: public affairs — policy positions, regulatory comment,
# government relations, executive appointments, org partnerships,
# economic-impact reports. Real news that changes nothing about the building.
# Only phrases unambiguous in that sense belong here; a term with a technical
# reading ("governance", "alignment policy", an RL "policy") would make the
# scanner deaf to actual work. Checked against a 56-item live sweep (7 feeds,
# 2026-08-18): 5 matched on the original list, all public affairs, no research
# or product post among them. The appointment/partnership/government-relations
# phrases were added 2026-08-19 — the module docstring already CLAIMED to cover
# "executive appointments", but no pattern did, and "OpenAI appoints Dali Rajic
# as Chief Revenue Officer" won the workspace at full relevance on 2026-08-13.
# "individual freedom" was added 2026-08-20 for a societal-impact essay that
# used none of the words above — see point 6 in the module docstring for why
# it is not "governance" or "power" instead. "double-blind" and "safety
# institute(s)" were added 2026-08-27 for an evaluation-governance pilot with
# national AI safety institutes — see point 8 for why the match is these two
# phrases and not "evaluation" (which has a technical reading the work-posts
# test protects) or "piloting" promoted to HIGH (a pilot is not a launch).
_PUBLIC_AFFAIRS_RE = re.compile(
    r"national\s+security|democratic\s+oversight|public\s+policy"
    r"|\bai\s+policy\b|policy\s+ideas|policy\s+principles|policymaker"
    r"|regulator|regulation"
    r"|legislation|lawmaker|\bcongress\b|\bparliament\b|\bai\s+act\b"
    r"|\belections?\b|\bgovernments?\b|global\s+affairs|public\s+affairs"
    # `\bnonprofit\b` matched neither surface form these posts use -- the word
    # boundary fails on the plural "nonprofits" and the hyphen splits
    # "non-profit". Widened 2026-09-07; see point 11.
    r"|philanthrop|\bnon-?profits?\b"
    # The lab's ECONOMIC-NARRATIVE line -- blueprints, jobs/opportunity
    # programs, impact studies, and the essays that carry them. This list
    # knew exactly two surface forms of it ("economic index", "economic
    # research") and [openai] "The Work Now Within Reach" used neither, so
    # it woke a session at DEFAULT 0.75 on 2026-09-08. Added then; see
    # point 12.
    #
    # Never the bare stem, per the rule points 9 and 11 state: `economic*`
    # alone reaches "Measuring Goodhart's law" (an economics ANALOGY inside
    # a reward-hacking research post) and [google_res] "Optimizing cloud
    # economics with linear elastic caching" (cost engineering, which is
    # builder work). Measured -- the bare stem demotes those two; the
    # noun-pair grammars below spare both.
    r"|\beconomic\s+(?:blueprints?|opportunit\w+|impacts?|analysis|analyses"
    r"|index|indices|research|policy|policies|growth)\b"
    # "make growth more economical" -- the wake's own phrasing, which names
    # no program and no field. Growth and economics inside one clause is a
    # macro claim; a builder post pairs neither word with the other.
    r"|\bgrowth\b[^.]{0,30}\beconom\w+|\beconom\w+[^.]{0,30}\bgrowth\b"
    # The noun forms ("partnership", "partnering with") were covered; the
    # VERB form was not, and it is how the announcements are actually
    # titled -- "OpenAI partners with Scale...", "Google DeepMind partners
    # with game studios" (that one was in the live cache). Measured
    # 2026-08-29: 13 archive items demote cleanly, zero HIGH collateral.
    r"|\bpartners?\s+with\b|\bpartnered\s+with\b|\bagreement\s+with\b"
    # The MoU phrasing of the same class; added 2026-10-26, see point 14.
    r"|\bmemorandum\s+of\s+understanding\b|\bmous?\b"
    r"|\bappoints?\b|\bappointment\b|chief\s+\w+\s+officer"
    r"|to\s+join\s+\w+\s+as\b|\bboard\s+of\s+directors\b|\bgovernor\b"
    r"|\bpartnering\s+with\b|\bpartnership\b|\bletter\s+to\b|\bstatement\s+on\b"
    r"|\b(?:joins|joining)\s+(?:the\s+)?[\w-]+\s+"
    r"(?:project|initiative|coalition|alliance|consortium|council|pledge)\b"
    r"|\bindividual\s+freedom\b|\bdouble-blind\b|\bsafety\s+institutes?\b"
    # M&A and the ending of a commercial relationship — the other door into
    # the "org partnerships" class this list has named since 2026-08-19.
    # Added 2026-08-29 for the Cursor/SpaceX contract wind-down; see point 9.
    # Every piece is a phrase, never the bare noun: "wind down" alone is how
    # a model sunset is phrased (HIGH), "contract" alone is an API contract,
    # "acquisition" alone is data acquisition. The verb+object grammar below
    # is produced only by the commercial sense.
    r"|\bour\s+decision\s+on\b|\bacquisition\s+by\b|\bacquired\s+by\b|\bmergers?\b"
    r"|\b(?:wind(?:ing|s)?\s+down|terminat\w+|renew\w+|extend\w+|sign(?:s|ed|ing)?)"
    r"(?:\s+(?:our|the|its|a))?\s+(?:commercial\s+)?(?:contracts?|agreements?|deals?)\b"
    # A named piece of PENDING legislation. This list knew "legislation",
    # "lawmaker", "congress" and "ai act" -- and not "bill", the ordinary
    # English word for the thing. That is how [openai] "OpenAI supports
    # California's bill to advance youth AI safety" (SB 1119) cleared the
    # 0.563 floor at DEFAULT 0.600 on 2026-09-01: a lab endorsing a state
    # bill is public affairs by kind, the exact class this tier exists for,
    # and every word it used was outside the vocabulary.
    # Never the bare noun, per the rule the M&A block above states: "bill"
    # is also the INVOICE sense, and pricing posts are HIGH tier -- a bare
    # bill-word alone would demote a price change and silence the very
    # thing this tier was built to let through. Only grammars the invoice
    # sense does not produce: a chamber-qualified bill, a bill carrying a
    # legislative verb, and a lab taking a position on someone's bill.
    r"|\b(?:state|federal|senate|assembly|house|omnibus)\s+bills?\b"
    r"|\bbills?\s+to\s+(?:advance|require|protect|regulate|ban|restrict"
    r"|mandate|establish|amend|repeal)\b"
    r"|\b(?:supports?|backs?|endorses?|opposes?|co-?sponsors?)\s+"
    r"(?:\w+(?:'s|\u2019s)?\s+){0,3}bills?\b"
    # The lab FUNDING a cause. This tier has named "philanthrop" and
    # nonprofits since 2026-08-18, and [openai] "Supporting independent
    # journalism in Ukraine" (2026-09-07, DEFAULT 0.600 vs a 0.500 bar) used
    # neither word: it is a grant program announced with two NGOs, and the
    # money words were the only tell. Added 2026-09-07; see point 11.
    #
    # Never the bare noun, per the rule the M&A and bill blocks above state:
    # "grant" is `GRANT SELECT`, an OAuth grant type, and "grant access to
    # your org" -- and a demotion reaching permissions or billing copy
    # silences pricing, which is HIGH. Only grammars the technical sense
    # does not produce: a grant PROGRAM or FUND, a verb+grants pair, a sum
    # "in grants", grants FOR research.
    r"|\bgrants?\s+(?:program(?:me)?s?|funds?)\b|\b(?:funding|awarding)\s+grants?\b"
    r"|\bin\s+grants?\b|\bgrants?\s+for\s+(?:new\s+)?(?:research|projects?)\b"
    # "awarding $40.5M in unrestricted grants" -- the adjective slot is why
    # the bare "in grants" above is not enough, and the dollar figure is what
    # makes opening the slot safe ("logged in to grant access" has no sum).
    r"|\$[\d,.]+\s*[MBK]?\s+in\s+(?:[\w-]+\s+){0,2}grants?\b"
    # The same tell without the word "grant". [openai] "Daybreak for Frontline
    # Defenders: $1B to protect essential services" -- "A $1 billion
    # commitment expands access to frontier cyber AI" -- was sitting at
    # DEFAULT 0.75 in the live cache the day this rule shipped, i.e. the next
    # wake of this class already queued. A lab pledging a sum to a cause is
    # point 11 exactly; only the noun changed. Added 2026-09-08.
    #
    # The sum is what keeps it safe, same as the adjective slot above: a bare
    # "commitment" is "our commitment to reliability" on every status page,
    # and "investment" is what every infrastructure post calls itself.
    r"|\$[\d,.]+\s*(?:[MBK]\b|million|billion|trillion)[^.]{0,40}"
    r"\b(?:commitments?|pledges?|donations?|contributions?)\b"
    r"|\b(?:commits?|committed|pledges?|pledged|donates?|donated)\b[^.]{0,40}"
    r"\$[\d,.]+\s*(?:[MBK]\b|million|billion|trillion)"
    r"|\bfellowships?\b|\bngos?\b"
    # The beneficiary SECTOR. "independent journalism" is the one that cost a
    # session; the rest are its siblings, added un-fired on the same standard
    # as "safety institute(s)" in point 8 -- none has a builder reading, and
    # a list that waits for each sibling to fire pays one wake per sector.
    r"|\bindependent\s+journalism\b|\bpress\s+freedom\b|\bnewsrooms?\b"
    r"|\bcivil\s+society\b|\bhuman\s+rights\b|\bhumanitarian\b"
    r"|\bdisaster\s+(?:response|relief|preparedness)\b",
    re.IGNORECASE,
)

# A joint program with a NAMED ORG, case-SENSITIVELY -- the org-partnership
# class arriving through a door "partners with" / "partnership" / "agreement
# with" do not cover ("The Newsroom AI Catalyst: a global program with
# WAN-IFRA", whose RSS summary is empty, so the title is the only evidence).
#
# Case-sensitive for the same reason as _BILL_NUMBER_RE and the promo
# grammars: the capital on the partner is the whole discriminator. Under the
# IGNORECASE flag of the pattern above, "the developer program with new API
# tiers" and "our partner program with improved rate limits" read identically
# to a partnership announcement, and both are things a builder acts on.
# Measured 2026-09-07 over 1283 live items (openai 1173, deepmind 100,
# msft_research 10): two matches, both correct, zero HIGH collateral.
_ORG_PROGRAM_RE = re.compile(
    r"\b[Pp]rogram(?:me)?s?\s+with\s+(?:the\s+)?[A-Z]"
    r"|\b[Ii]nitiatives?\s+with\s+(?:the\s+)?[A-Z]"
    r"|\b[Cc]ollaboratives?\s+with\s+(?:the\s+)?[A-Z]"
)

# The bill NUMBER, case-SENSITIVELY -- the same discriminator the promo
# patterns use. "SB 1119" / "AB 1064" / "H.R. 9" are always capitalised
# chamber prefixes, and that capital is the whole thing separating them
# from prose: under the IGNORECASE flag of the pattern above, a bare
# "sb 200" would start matching model-ish tokens. Kept as its own
# compiled pattern for exactly that reason.
_BILL_NUMBER_RE = re.compile(r"\b(?:S\.?B\.?|A\.?B\.?|H\.?B\.?|H\.?R\.?)\s?\d{1,4}\b")

# NON-WORK, tier two: promotion — a customer case study is the lab selling its
# product with a named buyer as the proof. It reads technical (it names models,
# quotes engineering outcomes) and is worth nothing to a builder: you cannot act
# on the news that Asana was happy. Two headline grammars carry most of it, and
# both are matched CASE-SENSITIVELY on the buyer's proper noun — that capital
# letter is the whole discriminator. Without it "How Claude's text watermark
# works" (technical) reads the same as "How NVIDIA scales expertise with
# ChatGPT Work" (an ad).
_PROMO_BUYER = r"[A-Z][\w.&'’-]*(?:\s+[A-Z][\w.&'’-]*){0,3}"
_PROMO_OUTCOME = (
    r"uses?|used|is\s+using|scales?|scaled|builds?|built|cuts?|cut|saves?|saved"
    r"|reduces?|reduced|automat\w+|transform\w+|accelerat\w+|deploys?|deployed"
    r"|puts?|put|completes?|completed|clears?|cleared|ships?|shipped|grew|grows?"
)
# "How NVIDIA scales expertise with ChatGPT Work"
_PROMO_HOW_RE = re.compile(rf"\bHow\s+{_PROMO_BUYER}\s+(?:{_PROMO_OUTCOME})\b")
# "Asana cleared 5 years of engineering work in 2 weeks with Codex"
#
# The verb list is not the discriminator, and 2026-09-03 21:09Z proved it at
# the cost of a session: "Legora reviewed 41 documents in minutes with GPT-6
# Astra" matched EVERY part of this grammar except one word. Capitalised
# third-party buyer at the head, the lab's product in a `with <Capital>`
# tail, an ad in between -- and because NON-WORK missed, the token "GPT-6"
# bought it HIGH (0.95, bids 0.68), the tier reserved for launches. That is
# the highest price this scanner can pay, and it paid it for a customer story.
#
# _PROMO_CASE_STUDY_RE, twenty lines down, already learned this: "The
# discriminator is the TAIL, not the verb." That lesson was applied to the
# "How ..." grammar and never to its sibling here, which kept hanging on a
# closed list of ways to say a customer did something -- an unbounded set,
# since it is every verb in the language.
#
# So the verb slot becomes a SHAPE (past tense or third person) rather than a
# membership test, and safety moves to the HEAD, where the set really is
# bounded: a lab announcing its own shipping either names itself or opens
# with a launch gerund. Both are excluded by the same negative-lookahead
# device _PROMO_CASE_STUDY_RE uses. The head guard is not decoration --
# measured before adding it, an open verb slot flipped "Introducing agentic
# video understanding with Gemini" and "Introducing CARE-X: Towards
# Clinically Useful Radiology VLMs with Auxiliary Supervision" from HIGH to
# NON-WORK, which is the scanner going deaf to the exact news it exists for.
_PROMO_FIRST_PARTY_HEAD = (
    r"(?!(?:We|Our|I|The|A|An|OpenAI|Anthropic|Google|DeepMind|Microsoft|"
    r"Meta|Mistral|Claude|GPT|Gemini|ChatGPT|Codex|Sora|"
    r"Introducing|Announcing|Previewing|Launching|Presenting|Unveiling|"
    r"Improving|Updating|Upgrading|Extending|Expanding|Adding|Bringing|"
    r"Deprecating|Sunsetting|Winding|Retiring|Testing|Measuring|Evaluating|"
    r"Merging|Building|Teaching|Training|Scaling|Towards|Toward)\b)"
)
_PROMO_OUTCOME_RE = re.compile(
    rf"^{_PROMO_FIRST_PARTY_HEAD}{_PROMO_BUYER}\s+"
    rf"(?:{_PROMO_OUTCOME}|\w+(?:ed|ies|es|s))\b.*\bwith\s+[A-Z]"
)
# "How loveholidays is making everyone a builder with Codex"
#
# _PROMO_HOW_RE needs a CAPITALISED buyer and a verb from the whitelist above,
# so a lowercase brand or an auxiliary+participle ("is making", "is
# transforming") walks straight through. Measured 2026-08-29: 45 archive
# titles starting "How " priced DEFAULT — i.e. above the wake floor — and one
# was sitting in the live cache.
#
# The discriminator is the TAIL, not the verb: a case study ends "with
# <Product>" or "using <Product>", capitalised. The negative lookahead
# protects first-person and first-party subjects, which are real work posts
# ("How we built a realtime system", "How Claude's text watermark works").
# Measured on the 1,399-item corpus: 10 DEFAULT -> NON-WORK, zero HIGH
# collateral, and none of the protected titles flipped.
_PROMO_CASE_STUDY_RE = re.compile(
    r"^How\s+"
    r"(?!(?:we|our|I|the|a|an|OpenAI|Anthropic|Google|DeepMind|Microsoft|"
    r"Claude|GPT|Gemini|ChatGPT|Codex|Sora)\b)"
    r"[A-Za-z].*\b(?:with|using)\s+[A-Z]"
)
# A third grammar needs no buyer capture at all: "powered by" is a partner
# describing whose engine runs under their own product, and no lab post about
# its OWN model is ever phrased that way about itself. Caught the 2026-08-19
# 14:29Z wake — "Replit expands access to software creation with GPT-5.6
# Luna" / "Replit introduces Free Mode, powered by GPT-5.6 Luna" — neither
# _PROMO_HOW_RE ("expands" opens the title, not "How") nor _PROMO_OUTCOME_RE
# ("expands" and "introduces" are not outcome verbs) matched, so the model
# token alone bought it HIGH.
_PROMO_KEYWORD_RE = re.compile(
    r"\bcase\s+stud|customer\s+stor|\bsuccess\s+stor|\btestimonial"
    r"|\bhow\s+enterprises\b",
    re.IGNORECASE,
)

# A seasonal consumer campaign, a sibling of the promo tier above: the lab
# selling a holiday feature in its OWN consumer app rather than a case study
# selling the product to a buyer. Dec 14 2026 17:34Z, briefing
# zugamind_briefing_7snhst3k: [openai] "OpenAI and NORAD bring more holiday
# magic to "NORAD Tracks Santa"" (summary: "elf outfits, coloring pages,
# holiday stories in ChatGPT") scored DEFAULT 0.75 and bought a session --
# nothing shipped for builders, no model, no API, no price. hm-#1247.
#
# Checked FIRST like every other NON-WORK tier, for the same reason point 2
# of the module docstring gives for the promo tiers: a seasonal post can
# still mention a product by name ("in ChatGPT"), and that must not buy it
# HIGH.
#
# Vocabulary is specific consumer-holiday nouns, never the bare word
# "holiday": a real launch routinely carries that word on its own ("GPT-X
# available today ... holiday pricing" -- see the guard test), and a bare
# match would silence it. Every phrase here is one a seasonal CAMPAIGN uses
# and a ship announcement does not. No bare "santa" either: that matches
# place names like "Santa Clara", "Santa Monica" and "Santa Cruz", which a
# real launch dateline or venue can carry ("SANTA CLARA, Calif.") -- the
# NORAD case is already covered by "secret santa" and "tracks santa".
_CONSUMER_SEASONAL_RE = re.compile(
    r"\belf\s+outfits?\b|\belves\b|\bcoloring\s+pages?\b"
    r"|\bholiday\s+magic\b|\bholiday\s+stories\b|\bgift\s+guides?\b"
    r"|\bstocking\s+stuffers?\b|\badvent\s+calendars?\b|\bugly\s+sweaters?\b"
    r"|\bsecret\s+santa\b|\btracks\s+santa\b",
    re.IGNORECASE,
)

# NON-WORK, tier three: AI applied to a different scientific field. Real lab
# research, but nothing here bears on building with the models -- see points
# 5 and 7 in the module docstring for the evidence (WeatherNext x3, Skala/DFT,
# mobility/POI understanding). Kept to unambiguous phrases from confirmed
# hits plus the same flagship "AI for science" categories (protein folding,
# drug discovery, materials discovery), not a bare acronym like "DFT" alone,
# which also means Discrete Fourier Transform and could false-positive on a
# real architecture post. Same reasoning for "mobility" -- not matched bare,
# since robotics posts use it for actuation/movement, not geospatial data --
# only paired with the geospatial-data phrasing this class of post actually
# uses.
#
# Extended 2026-08-29 for two more fields absent from the list above, both
# measured sitting at DEFAULT on the live cache: health/clinical/biomedical
# (GlucoFM's glucose monitoring, biomarker triage from wearable sensor data,
# cardiometabolic-risk estimation, AMIE's audio-visual clinical consultations
# -- all google_res) and weather/climate/Earth-system (Aurora 1.5's "weather
# and Earth-system applications", msft_research). Same discipline as the rest
# of this list: phrases from confirmed hits, not the bare field name --
# msft_research's own "Introducing CARE-X: Towards Clinically Useful
# Radiology VLMs..." is a real launch ("Introducing" satisfies HIGH) that
# happens to use "Clinically" in its own headline, so bare "clinical" or
# "radiology" would have demoted a launch through this exact list. "clinical"
# is matched only paired with trial/consultations/diagnos-, which "Clinically
# Useful" is not.
#
# Extended 2026-09-08 for genomics and computational pathology, after
# [deepmind] "AlphaGenome Atlas: A predictive map of every possible DNA letter
# change in the human genome" bid 0.600 at DEFAULT and bought a session. This
# was not a new judgement: the SAME subject already demotes one feed over, via
# _OFF_DOMAIN_CATEGORIES -- [google_res] "Transfer learning for genomic
# prediction in underrepresented populations" is filed under "General Science"
# and scores 0.40. The verdict existed; it just was not portable, because that
# path reads a feed's own taxonomy and this list is the only path that works
# without one. deepmind has none to read: a live fetch of its RSS on 2026-09-08
# returned zero <category> elements across the whole feed (google_res 283,
# openai 1017, msft_research 10 and all of them the constant "Research Blog"),
# so vocabulary is not the lazy lever here, it is the only lever. Second item
# measured at DEFAULT in the same sweep and covered by the pathology half:
# [msft_research] "GigaPath-Flash and GigaTIME-Flash: Toward population-scale
# discovery with efficient pathology foundation models".
#
# Same discipline again, and it bites harder here than anywhere else in this
# list: "gene" is a PREFIX of generative/general/generate/generation, and these
# feeds are wall-to-wall generative AI, so the bare stem would demote most of
# the sweep. Matched only in phrases -- "gene expression", "genome-wide",
# "human genome". Bare "genome"/"genomics" is deliberately absent so a shipped
# product keeps the WeatherNext escape: "Introducing AlphaGenome 3, our
# genomics model" still scores HIGH, exactly as "Introducing WeatherNext 3 ...
# global weather AI model" does against "weather forecast".
_SCI_DOMAIN_RE = re.compile(
    r"weather\s+forecast|forecast\w*\s+(?:weather|cyclones?|hurricanes?|storms?)"
    r"|(?:cyclones?|hurricanes?|storms?)\s+forecast|climate\s+model"
    r"|exchange-correlation\s+functional|density\s+functional\s+theory|predictive\s+dft"
    r"|quantum\s+chemistry|molecular\s+dynamics"
    r"|protein\s+fold|protein\s+structure\s+predict"
    r"|drug[\s-]+(?:discovery|design|resistan\w*)"
    r"|antimicrobial|antibacterial|antibiotics?"
    r"|(?:living|extinct|ancient)\s+genomes?"
    r"|materials?\s+discovery"
    r"|mobility\s+(?:data|patterns?)|understanding\s+of\s+place"
    r"|biomarkers?|glucose\s+monitoring|cardiometabolic"
    r"|clinical\s+(?:trials?|consultations?|diagnos\w*)|biomedical"
    r"|earth[\s-]system|climate\s+change"
    r"|human\s+genome|genome[\s-]wide|genomic\s+(?:predict\w*|variants?|sequenc\w*)"
    r"|dna\s+(?:letter|variants?|methylation|sequenc\w*)|gene\s+expression|connectomics"
    r"|(?:computational|digital)\s+pathology|pathology\s+foundation|whole[\s-]slide",
    re.IGNORECASE,
)

# HIGH: the post changes what can be built or what it costs. Deliberately NOT
# "is this research" — hf_papers alone publishes ten papers a day, and promoting
# that firehose would spend a session on each. Shipping changes only.
#
# Matched against the TITLE ALONE, unlike the demotion patterns above. Every
# paper abstract benchmarks against frontier models, so reading summaries here
# promotes the whole firehose on a passing mention: measured on the live sweep,
# a document-extraction paper cleared HIGH purely because its abstract contained
# "sonnet-5". Demotion reads the summary because openai's RSS carries the
# subject in the description and a wrong demotion only costs silence; promotion
# does not, because a wrong promotion spends a Claude session.
# The model-token half used to require a digit IMMEDIATELY after the family
# name ("gemini[-\s]?\d"), so a real product line with a qualifier word
# between the two missed HIGH entirely: [deepmind] "Gemini Omni 1.1 Flash
# lets you build with more control" and "Gemini Robotics ER 2: powering
# robotics..." both sat at DEFAULT, no headroom over a floor that moves.
# Widened to allow up to two qualifier words between the family name and the
# digit -- but from a fixed vocabulary of known lineup/mode words, not any
# word: an open "any capitalized word" version was tried first and matched
# "New Sonnet Update Adds 2 Features" on the word "Update", because these
# feeds' headlines are sentence-case, not Title Case, so capitalization alone
# doesn't discriminate a product qualifier from an ordinary headline word.
# Measured against the live cache (56 items) and every quoted string in the
# three ai_labs test files (214 strings): exactly the two named posts flip,
# zero collateral.
# The ship grammar, in its two named halves. Split 2026-09-09 (it was one
# union) because the halves carry DIFFERENT evidential weight depending on who
# published the title, and only one consumer can trust both:
#
#   _SHIP_EVENT_RE      -- words that CLAIM a change happened ("introducing",
#                          "deprecating", "release notes"). Evidence on any
#                          feed, from any publisher.
#   _VERSIONED_MODEL_RE -- a model name carrying a version number ("GPT-6",
#                          "Claude Opus 5"). Evidence ONLY on a vendor's own
#                          curated feed, where the lab publishing the name IS
#                          the announcement. On an open aggregator it proves
#                          nothing: anyone may write about GPT-6.
#
# ai_labs keeps the union on curated lab feeds. On a firehose lab (hf_papers)
# only _VERSIONED_MODEL_RE promotes (hm-#1233). hackernews.py imports the EVENT half only -- see the measurement
# in its _is_vendor_ship block.
_SHIP_EVENT_RE = re.compile(
    r"\bintroducing\b|\bannouncing\b|\bpreviewing\b|\blaunching\b"
    r"|\bnow\s+available\b|\bgenerally\s+available\b|\bdeprecat\w+"
    r"|\bsunsett?ing\b|\bbreaking\s+change|\bmigration\s+guide\b"
    r"|\bpricing\b|\brate\s+limits?\b|\brelease\s+notes\b|\bchangelog\b"
    r"|\bapis?\b|\bsdks?\b"
    # Finite forms of the same events. These were MISSING from the union and
    # were being covered only by the version token sitting beside them:
    # "OpenAI releases GPT-6 Astra" matched on "GPT-6", never on "releases".
    # Splitting the halves is what exposed it -- the discrimination table
    # failed two rows that MUST wake. A ship verb is evidence on its own,
    # whoever publishes it, which is exactly why it belongs in this half.
    r"|\brelease[sd]?\b|\blaunche[sd]\b|\bship(?:s|ped)\b"
    r"|\bunveil(?:s|ed)\b|\bannounce[sd]\b|\bintroduce[sd]\b"
    r"|\brolls?\s+out\b|\bavailable\s+now\b",
    re.IGNORECASE,
)

_VERSIONED_MODEL_RE = re.compile(
    r"\b(?:gpt|claude|gemini|llama|qwen|opus|sonnet|haiku|fable|codex)"
    r"(?:[\s‑-]+(?:omni|robotics|er|flash|pro|ultra|mini|nano|turbo|vision|"
    r"audio|live|instant|reasoning|thinking|lite|max|air|plus|base)){0,2}"
    r"[\s‑-]?\d",
    re.IGNORECASE,
)

_HIGH_RELEVANCE_RE = re.compile(
    _SHIP_EVENT_RE.pattern + r"|" + _VERSIONED_MODEL_RE.pattern,
    re.IGNORECASE,
)


_POWERED_BY_RE = re.compile(r"\bpowered\s+by\b", re.IGNORECASE)


def _is_partner_powered_by(text: str) -> bool:
    """True when "powered by" names a MODEL — i.e. someone else running the
    lab's engine, which is promotion.

    This used to demote on the bare phrase anywhere in title or summary, on
    the premise that "no lab post about its OWN model is ever phrased that way
    about itself". OpenAI's own feed falsifies that, and the fix is not
    precedence and not position -- both the promo and the launch carry the
    phrase in their SUMMARY. It is the OBJECT of the phrase:

      "Replit introduces Free Mode, powered by GPT-5.6 Luna"
          -> a partner running the lab's model. Promotion. (the 2026-08-19 wake)
      "Preview Ultrafast, a new OpenAI API service tier ... Powered by Cerebras"
          -> the lab crediting a hardware supplier under its OWN product.
             A launch, and the single thing this scanner exists to catch.

    So: demote only when a model token follows the phrase. Measured
    2026-08-29 -- the bare-phrase rule was silencing 25 of 266 posts with
    shipping language in the title (9.4%), several of them first-party
    launches, by scoring them under the wake floor.
    """
    for m in _POWERED_BY_RE.finditer(text or ""):
        # A short window: the object sits right after the phrase, and a wider
        # one would sweep in an unrelated model mention later in the blurb.
        if _HIGH_RELEVANCE_RE.search(text[m.end():m.end() + 40]):
            return True
    return False


# "OpenAI and Poland's NASK partner to advance ..." / "Anthropic partners to
# expand ...": one or two named orgs OPEN the headline, then the verb. Case-
# sensitive and anchored at the start of the text (the title) -- see point 14
# for why "partners? to" without the named subject demotes builder copy.
_LAB_PARTNER_VERB_RE = re.compile(
    rf"^{_PROMO_BUYER}(?:\s+(?:and|&)\s+{_PROMO_BUYER})?\s+partners?\s+to\s+[a-z]"
)

# NON-WORK, openai only: a consumer ChatGPT feature, headlined the way OpenAI's
# own feed titles those and nothing else -- "Meet <Name>" or "Introducing
# <Name> in ChatGPT". Dec 14 2026 14:46 ET, briefing zugamind_briefing_4c_tssnb:
# [openai] "Meet Skydive" -- RSS summary "Skydive lets ChatGPT see and operate
# your Mac in real time. Give it typed or voice instructions and guide it
# while it works." -- scored DEFAULT 0.75 and bought a session (hm-#1254,
# split from #1247, whose seasonal-campaign fix does not cover this: no
# holiday vocabulary, no case-study buyer, nothing the existing tiers read).
# A consumer app feature changes nothing a builder can build or what it
# costs, same reasoning as every other NON-WORK tier.
#
# Gated on the SUMMARY carrying no builder term, not matched bare, because
# both headline shapes are also how a real API/model launch could in
# principle be titled -- "Meet GPT-6" reads identically to "Meet Skydive"
# until the summary is read. hm-#1254's own guard case is a real launch:
# "Introducing GPT-X in ChatGPT, now available in the API" must stay HIGH,
# and it does because its summary carries "API".
#
# Scoped to lab=openai, not every feed, because this is the one feed that
# ships consumer ChatGPT surface features under these two headline shapes;
# the other curated labs (anthropic, deepmind, google_res, msft_research)
# publish research and platform news, not a consumer app's feature log.
_CONSUMER_FEATURE_TITLE_RE = re.compile(
    r"^Meet\s+[A-Z]|^Introducing\s+[A-Z]\S*\s+in\s+ChatGPT\b"
)
_BUILDER_TERM_RE = re.compile(
    r"\bapis?\b|\bsdks?\b|\bdevelopers?\b|\bmodels?\b", re.IGNORECASE,
)


def _is_consumer_feature_announcement(title: str, summary: str, lab: str) -> bool:
    """True for an openai "Meet <Name>" / "Introducing <Name> in ChatGPT"
    title whose summary names no API/SDK/developer/model term -- see the
    comment above _CONSUMER_FEATURE_TITLE_RE."""
    return (
        lab == "openai"
        and bool(_CONSUMER_FEATURE_TITLE_RE.search(title or ""))
        and not _BUILDER_TERM_RE.search(summary or "")
    )


def _is_non_work(text: str, title: str = "") -> bool:
    """The lab talking about itself, selling itself, or doing science that
    isn't about the models — public affairs, promotion, or an off-topic
    scientific domain.

    `title` is accepted for callers that want to pass it separately; the
    rules here all read the combined text."""
    return bool(
        _is_partner_powered_by(text)
        or _PUBLIC_AFFAIRS_RE.search(text)
        or _BILL_NUMBER_RE.search(text)
        or _ORG_PROGRAM_RE.search(text)
        or _LAB_PARTNER_VERB_RE.search(text)
        or _PROMO_HOW_RE.search(text)
        or _PROMO_OUTCOME_RE.search(text)
        or _PROMO_CASE_STUDY_RE.search(text)
        or _PROMO_KEYWORD_RE.search(text)
        or _CONSUMER_SEASONAL_RE.search(text)
        or _SCI_DOMAIN_RE.search(text)
    )


def _relevance_for(title: str, summary: str = "", lab: str = "",
                   link: str = "") -> float:
    """How much this post bears on building with these models.

    Order is load-bearing. NON-WORK is asked FIRST because promotional copy
    quotes the product it sells, so a model token inside a case study must not
    buy it the HIGH tier. NON-WORK reads title AND summary; HIGH reads the
    title only — see the comment above _HIGH_RELEVANCE_RE for why the two
    directions do not get the same evidence.

    On a firehose lab (hf_papers) only a versioned model in the title
    (_VERSIONED_MODEL_RE) promotes to HIGH; bare ship words (api/sdk/release)
    are paper topics and price as _RELEVANCE_FIREHOSE (hm-#1233). Curated labs
    keep the full HIGH rule. The demotion prices the quota, it does not blind
    the feed.

    An unrecognized subject fails OPEN at the operational default, so a
    vocabulary that drifts out of date makes the mind no deafer than it
    already is — but only on a feed where "unrecognized" is a near-miss. On a
    firehose it is the base case, and fail-open there means paying for the
    quota. It is also not a near-miss when the feed's own taxonomy has
    already filed the post under a field we do not build in -- see
    _OFF_DOMAIN_CATEGORIES. `lab` defaults to "" (curated) so an unlabelled
    call keeps the old answer.

    Nor is it a near-miss when the item's own URL files it under a podcast
    path -- see _PODCAST_PATH_RE and point 13. `link` defaults to "" for the
    same reason `lab` does: a caller that does not pass it gets exactly the
    pre-2026-09-08 answer.
    """
    # Order matters and NON-WORK deliberately wins: a promo that names a model
    # is still a promo (the 2026-08-19 Replit wake). What changed on
    # 2026-08-29 is not the precedence but WHERE "powered by" is looked for --
    # see _PROMO_POWERED_BY_RE.
    if _is_non_work(f"{title or ''} {summary or ''}"):
        return _RELEVANCE_NON_WORK
    if _is_consumer_feature_announcement(title, summary, lab):
        return _RELEVANCE_NON_WORK
    # A customer story is a case study, never a launch (launches are filed
    # under /index/), so its URL outranks HIGH: a title naming "the Decisions
    # API" woke a paid session on 2026-12-15 (hm-#1247).
    if _link_is_customer_story(link):
        return _RELEVANCE_NON_WORK
    if lab in _FIREHOSE_LABS:
        # A paper title says "API"/"SDK"/"release" as a topic, not a shipped
        # thing (hm-#1233): only a versioned model promotes on the firehose.
        if _VERSIONED_MODEL_RE.search(title or ''):
            return _RELEVANCE_HIGH
        return _RELEVANCE_FIREHOSE
    if _HIGH_RELEVANCE_RE.search(title or ''):
        return _RELEVANCE_HIGH
    # After HIGH, unlike every other NON-WORK rule -- see _OFF_DOMAIN_CATEGORIES
    # for why a category may not outvote an explicit launch. The two rules below
    # are the same kind: the publisher's own filing, not our vocabulary.
    if lab in _TAXONOMY_LABS and _category_is_off_domain(summary):
        return _RELEVANCE_NON_WORK
    if _link_is_podcast(link):
        return _RELEVANCE_NON_WORK
    return _RELEVANCE_DEFAULT


def _category_is_off_domain(summary: str) -> bool:
    """True when a taxonomy feed's category label names a field this mind does
    not build in. Normalised on whitespace and case because the label is CMS
    copy, not an identifier -- nothing guarantees it keeps its exact casing."""
    return " ".join((summary or "").split()).lower() in _OFF_DOMAIN_CATEGORIES


def _link_is_podcast(link: str) -> bool:
    """True when the item's URL files it under a podcast path segment. Query
    and fragment are dropped first so only the PATH can match -- see the
    comment above _PODCAST_PATH_RE for why the segment boundary matters."""
    path = (link or "").split("#", 1)[0].split("?", 1)[0]
    return bool(_PODCAST_PATH_RE.search(path))


def _link_is_customer_story(link: str) -> bool:
    """True when the item's URL files it under a customer-stories path segment."""
    path = (link or "").split("#", 1)[0].split("?", 1)[0]
    return bool(_CUSTOMER_STORY_PATH_RE.search(path))


def _urgency_for(published: float | None, now: float) -> float:
    """Urgency is publish age, not a constant. Unknown age fails OPEN at the
    fresh value: a feed that stops exposing dates must not go silent."""
    if published is None:
        return 0.25
    age_h = max(0.0, (now - published) / 3600.0)
    if age_h <= _FRESH_HOURS:
        return 0.25
    if age_h >= _STALE_HOURS:
        return 0.0
    span = _STALE_HOURS - _FRESH_HOURS
    return round(0.25 * (1.0 - (age_h - _FRESH_HOURS) / span), 4)


def _fetch(url: str, validators: dict[str, str] | None = None,
           ) -> tuple[str, str | None, dict[str, str]]:
    """Conditional GET — ("ok", text, validators) / ("not_modified", None, {})
    / ("failed", None, {}). `validators` are the ETag / Last-Modified from
    this URL's last 200; sent back as If-None-Match / If-Modified-Since so an
    unchanged feed answers 304 with no body. Servers that ignore them answer
    200 as before."""
    headers = {"User-Agent": "ZugaMind/scanner"}
    if validators:
        if validators.get("etag"):
            headers["If-None-Match"] = validators["etag"]
        if validators.get("last_modified"):
            headers["If-Modified-Since"] = validators["last_modified"]
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            # safe_http.decode_body, not a bare .decode("utf-8", "ignore"): a
            # BOM-prefixed body used to leave a leading ﻿ that broke the
            # XML/JSON parser downstream with a message about the wrong
            # thing, and "ignore" drops a bad byte instead of replacing it.
            # Bounded read. This text is handed to ET.fromstring below, and
            # stdlib ElementTree is vulnerable to entity-expansion blowup
            # ("billion laughs"); it does NOT resolve external entities, so
            # XXE is not the exposure here -- expansion is, and expansion
            # needs a body to expand from. defusedxml is the usual answer and
            # is a third-party dependency this package cannot take, so the
            # bound goes at the only place bytes enter. Same ceiling as
            # scanners/safe_http.
            raw = resp.read(safe_http._MAX_BODY_BYTES + 1)
            if len(raw) > safe_http._MAX_BODY_BYTES:
                logger.warning("ai_labs: %s body exceeds %d bytes — skipped",
                               url, safe_http._MAX_BODY_BYTES)
                return "failed", "", validators
            text = decode_body(raw)
            new_validators = {k: v for k, v in (("etag", resp.headers.get("ETag")),
                                                ("last_modified", resp.headers.get("Last-Modified")))
                              if v}
        return ("ok", text, new_validators)
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return ("not_modified", None, {})
        logger.debug("ai_labs fetch %s failed: %s", url, e)
        return ("failed", None, {})
    except Exception as e:
        logger.debug("ai_labs fetch %s failed: %s", url, e)
        return ("failed", None, {})


def _parse_feed(xml_text: str, lab: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    try:
        root = ET.fromstring(xml_text)
    except Exception as e:
        # Used to be a bare `except: return []` with nothing logged at any
        # level -- a malformed feed and a quiet one were indistinguishable at
        # the production log level. This alone doesn't repeat the item the
        # feed lost; the "ok but zero items parsed" branch in scan_ai_labs is
        # what keeps the old cache alive and escalates to warning when there
        # is history to fall back on.
        logger.debug("ai_labs: %s feed did not parse as XML: %s", lab, e)
        return items
    for it in root.iter():
        tag = it.tag.lower().split("}")[-1]
        if tag in ("item", "entry"):
            title = ""
            link = ""
            summary = ""
            published = None
            for child in it:
                ctag = child.tag.lower().split("}")[-1]
                txt = (child.text or "").strip()
                if ctag == "title":
                    title = txt
                elif ctag == "link":
                    href = child.attrib.get("href")
                    link = href if href else txt
                elif ctag in ("description", "summary"):
                    summary = truncate_title(re.sub(r"<[^>]+>", "", txt), 300)
                elif ctag in ("pubdate", "published", "updated", "date") and published is None:
                    published = _parse_date(txt)
            if title:
                items.append({"lab": lab, "title": truncate_title(title, 200), "link": link,
                              "summary": summary, "published": published})
        if len(items) >= 8:
            break
    return items


# Real anthropic.com card markup, measured against a live fetch of both
# /news and /research on 2026-08-29. Two templates render across those pages:
# "FeaturedGrid" puts the headline in an <h2> (the pinned hero card) or <h4>
# (an ordinary card) and, when there is one, a body blurb in a <p> -- both
# identified by a class attribute containing "title"/"body" respectively.
# "PublicationList" (the plain list further down the page) has no blurb at
# all; its headline sits alone in a <span> whose class contains "title".
# Neither is matched with a `\btitle\b` word boundary: the CSS-module class
# names glue "title" directly onto the preceding identifier with no non-word
# character in between (e.g. "...W1FydW__title"), so a word-boundary
# assertion would match nothing there -- matched as a bare case-insensitive
# substring of the opening tag instead.
_ANTHROPIC_HEADLINE_RE = re.compile(
    r'<h[1-6][^>]*title[^>]*>(.*?)</h[1-6]>|<span[^>]*title[^>]*>(.*?)</span>',
    re.S | re.I,
)
_ANTHROPIC_BODY_RE = re.compile(r'<p[^>]*body[^>]*>(.*?)</p>', re.S | re.I)
_ANTHROPIC_TIME_RE = re.compile(r'<time[^>]*>(.*?)</time>', re.S | re.I)


def _strip_and_unescape(fragment: str) -> str:
    """Tag-stripped, whitespace-collapsed, HTML-entity-unescaped text from one
    card fragment. `html.unescape` matters here specifically: anthropic's own
    card markup renders an apostrophe as the literal hex entity `&#x27;`, so
    without this every title/summary carrying one reached the human (and the
    relevance regexes) as "Fable 5&#x27;s" rather than "Fable 5's"."""
    return html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment))).strip()


def _parse_anthropic_html(html: str, lab: str) -> list[dict[str, str]]:
    """Scrape a server-rendered anthropic.com index page (no RSS exists).

    Covers both /news/<slug> and /research/<slug> cards — research posts
    do not appear on /news.

    Used to flatten the WHOLE card -- category label, date, headline AND body
    blurb, up to 200 chars -- into `title`. That broke the documented
    invariant that HIGH is matched against the TITLE ALONE, unlike the
    demotion patterns (a policy card whose blurb happened to mention pricing
    or a model name could promote itself), and it is also what the human
    reads in `detail`: raw HTML entities (`&#x27;`) and a mid-word cut at the
    200-char slice boundary. Fixed by reading the headline and body out of
    their own elements (see _ANTHROPIC_HEADLINE_RE / _ANTHROPIC_BODY_RE)
    instead of stripping tags from the anchor's entire innerHTML, unescaping
    entities, and truncating through truncate_title (word-boundary-aware)
    instead of a bare slice.
    """
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in re.finditer(r'<a[^>]+href="(/(?:news|research)/[a-z0-9-]+)"[^>]*>(.*?)</a>', html, re.S):
        href, inner = m.group(1), m.group(2)
        if href in seen:
            continue
        seen.add(href)

        headline_m = _ANTHROPIC_HEADLINE_RE.search(inner)
        if headline_m:
            raw_title = headline_m.group(1) or headline_m.group(2) or ""
        else:
            # The markup drifted again and neither known template matched --
            # fail open on the old whole-card flatten rather than silently
            # dropping the item. See point 1 in the module docstring: ugly
            # beats invisible.
            raw_title = inner
        title = _strip_and_unescape(raw_title)
        if len(title) < 8:  # skip bare nav anchors
            continue

        body_m = _ANTHROPIC_BODY_RE.search(inner)
        summary = _strip_and_unescape(body_m.group(1)) if body_m else ""

        time_m = _ANTHROPIC_TIME_RE.search(inner)
        # Fail open the same way as the headline: no <time> tag (markup
        # drift, or the fallback branch above already consumed the only
        # structure there was) still lets _parse_date search the raw card
        # text, which is exactly what this function did before this fix.
        date_text = _strip_and_unescape(time_m.group(1)) if time_m else inner

        items.append({"lab": lab, "title": truncate_title(title, 200),
                      "link": "https://www.anthropic.com" + href,
                      "summary": truncate_title(summary, 300),
                      "published": _parse_date(date_text)})
        if len(items) >= 8:
            break
    return items


def _parse_hf_json(txt: str) -> list[dict[str, str]]:
    """Parse the open huggingface.co/api/daily_papers JSON (RSS is auth-walled)."""
    items: list[dict[str, str]] = []
    try:
        data = json.loads(txt)
    except Exception as e:
        # Same fix as _parse_feed's except: a bare `return []` here was
        # silent at every log level.
        logger.debug("ai_labs: hf_papers did not parse as JSON: %s", e)
        return items
    for p in data[:8] if isinstance(data, list) else []:
        if not isinstance(p, dict):
            continue
        paper = p.get("paper") if isinstance(p.get("paper"), dict) else p
        title = (paper.get("title") or "").strip().replace("\n", " ")
        if not title:
            continue
        pid = paper.get("id") or p.get("id") or ""
        published = _parse_date(str(paper.get("publishedAt") or p.get("publishedAt") or ""))
        items.append({"lab": "hf_papers", "title": title[:200],
                      "link": f"https://huggingface.co/papers/{pid}" if pid else "",
                      "summary": (paper.get("summary") or "")[:300],
                      "published": published})
    return items


def _round_robin(items: list[dict[str, str]]) -> list[dict[str, str]]:
    """Interleave items per lab so one feed can't monopolize _MAX_TRIGGERS."""
    by_lab: dict[str, list] = {}
    for it in items:
        by_lab.setdefault(it.get("lab", "?"), []).append(it)
    ordered: list[dict[str, str]] = []
    while any(by_lab.values()):
        for lab_items in by_lab.values():
            if lab_items:
                ordered.append(lab_items.pop(0))
    return ordered


def scan_ai_labs() -> list[dict[str, Any]]:
    cached = _read_cache()
    # Populated only via the refetch branch below -- items belonging to a lab
    # that has never before produced a successful sweep. Stays [] on a warm
    # cache hit, which is what keeps every test that seeds the cache directly
    # (bypassing the network) untouched by the per-feed cold-start fix.
    newly_recovered_items: list[dict[str, Any]] = []
    if cached and "items" in cached:
        items = cached["items"]
    else:
        # Past the TTL: refetch each feed CONDITIONALLY. "feeds" in the stale
        # cache holds each URL's validators + parsed items from its last 200;
        # a 304 reuses them. Validators are only sent when there are items to
        # fall back on. A legacy cache (no "feeds") = one unconditional fetch.
        stale = _read_cache(ignore_ttl=True) or {}
        prev = stale.get("feeds") if isinstance(stale.get("feeds"), dict) else {}
        # Consecutive-failure count per URL. `feeds[url]` above is a snapshot
        # of the last GOOD fetch and is silent about how many attempts have
        # failed since, so it cannot carry this -- and _fetch's own logging is
        # debug-only per call, which reads identically whether a feed failed
        # once five minutes ago or has been dark for a week. Escalated to
        # warning at 3 in a row, the same threshold safe_http.fetch_json uses.
        fail_counts: dict[str, int] = dict(stale.get("fetch_fails") or {}) \
            if isinstance(stale.get("fetch_fails"), dict) else {}
        # lab -> epoch of that lab's first-ever successful sweep, permanent
        # and never cleared by an ordinary fetch failure -- see
        # _lab_history_file's docstring for why `feeds[url]` (rebuilt from
        # scratch every sweep) can't stand in for this.
        lab_history = read_seen(_lab_history_file()) or {}
        feeds: dict[str, dict[str, Any]] = {}
        items = []
        for lab, url, fmt in _FEEDS:
            old = prev.get(url) if isinstance(prev.get(url), dict) else None
            reusable = old if old and isinstance(old.get("items"), list) else None
            status, txt, new_validators = _fetch(url, reusable.get("validators") if reusable else None)
            if status == "not_modified" and reusable:
                feeds[url] = reusable
                fail_counts.pop(url, None)
            elif status == "ok" and txt:
                if fmt == "anthropic_html":
                    parsed = _parse_anthropic_html(txt, lab)
                elif fmt == "hf_json":
                    parsed = _parse_hf_json(txt)
                else:
                    parsed = _parse_feed(txt, lab)
                if not parsed and reusable:
                    # The fetch said "ok" but the body parsed to zero items
                    # while the cache still held some -- a Cloudflare
                    # interstitial, a page-shape change, anything that still
                    # answers 200 with a body this parser can't read.
                    # Overwriting with [] here is how this scanner used to go
                    # PERMANENTLY silent on one lab with nothing logged at any
                    # level: the next sweep's conditional GET sends THIS
                    # response's own ETag, gets 304, and reuses the empty
                    # list forever. Keep the last known-good items and
                    # validators instead, so a later sweep still attempts a
                    # real GET rather than fast-pathing into a 304 against a
                    # page that was never right.
                    logger.warning(
                        "ai_labs: %s answered 200 but parsed to zero items "
                        "while the cache held %d -- keeping the old items "
                        "instead of going dark", url, len(reusable["items"]),
                    )
                    feeds[url] = reusable
                else:
                    feeds[url] = {"validators": new_validators, "items": parsed}
                fail_counts.pop(url, None)
            else:
                n = fail_counts.get(url, 0) + 1
                fail_counts[url] = n
                if n >= 3:
                    logger.warning(
                        "ai_labs: %s has failed %d fetches in a row -- this "
                        "is a dark feed, not a quiet one", url, n,
                    )
                continue
            feed_items = feeds[url]["items"]
            if feed_items and lab not in lab_history:
                # This lab has never produced an item in any sweep this
                # scanner remembers -- whether the whole scanner is brand new
                # (the global "seen is None" cold start below still owns that
                # case) or this ONE feed has been failing every sweep since
                # deployment and only now answers. Without this, a feed that
                # was down since day one dumps its entire back catalogue as
                # breaking news the moment it recovers, because the seen-set's
                # cold start only ever fires once, for whichever feeds
                # happened to answer on THAT sweep.
                lab_history[lab] = time.time()
                newly_recovered_items.extend(feed_items)
            items.extend(feed_items)
        if newly_recovered_items:
            write_seen(_lab_history_file(), lab_history, max_keys=64)
        _write_cache({"ts": time.time(), "items": items, "feeds": feeds, "fetch_fails": fail_counts})

    if not items:
        return []  # every feed down: stay cold rather than baseline an empty sweep

    seen = _read_seen()
    if seen is None:
        # Cold start: baseline the whole sweep and say nothing. Without this,
        # deploying the seen-set would read a month of back-catalogue as
        # breaking news and burst _MAX_TRIGGERS of it into the workspace.
        # Cost: a post published inside this very sweep is missed once.
        _write_seen({_item_key(it): time.time() for it in items})
        return []

    now = time.time()
    # A feed recovering for the first time gets the SAME silent baseline a
    # brand-new scanner gets above -- marked seen without being emitted, one
    # time, the sweep it first succeeds. `newly_baselined` forces the write
    # below even when this is the only thing that happened: without it, the
    # marks made here live only in this function's local `seen` dict and are
    # never persisted unless `triggers` is also non-empty, so the next sweep
    # reads the OLD seen file from disk and re-baselines nothing.
    newly_baselined = False
    for it in newly_recovered_items:
        key = _item_key(it)
        if key not in seen:
            seen[key] = now
            newly_baselined = True

    unseen = [it for it in items if _item_key(it) not in seen]
    # Newest first WITHIN each lab before round-robin: feed order is publisher
    # order, and a pinned/featured block puts month-old posts at the top.
    # Undated items sort as NOW, not epoch 0 (`or 0.0` used to do that) -- the
    # file's own doctrine is that unknown age fails OPEN at the fresh urgency
    # (_urgency_for below treats published=None as fresh), and sorting an
    # undated item behind a 700-hour-old dated one contradicted that: a parser
    # regression that stops exposing dates must not also make the scanner
    # treat its own posts as ancient and starve them out of _MAX_TRIGGERS.
    unseen.sort(key=lambda it: it.get("published") if it.get("published") is not None else now,
                reverse=True)

    triggers: list[dict[str, Any]] = []
    for it in _round_robin(unseen)[:_MAX_TRIGGERS]:
        detail = f"[{it['lab']}] {it['title']}"
        if it.get("summary"):
            detail += " -- " + it["summary"][:160]
        published = it.get("published")
        seen[_item_key(it)] = now
        triggers.append({
            "type": "ai_lab_research",
            "detail": detail[:380],
            "lab": it["lab"],
            "title": it["title"],
            "link": it.get("link", ""),
            "summary": it.get("summary", ""),
            "published": published,
            "novelty": 0.8,
            "relevance": _relevance_for(it["title"], it.get("summary", ""), it["lab"],
                                        it.get("link", "")),
            "urgency": _urgency_for(published, now),
        })

    if triggers or newly_baselined:
        _write_seen(seen, protect={_item_key(it) for it in items})
    return triggers
