"""ai_labs: an item triggers once, and its numbers are evidence.

Regression suite for the 2026-08-18 finding — "Introducing Claude Opus 5"
(published Jul 24) won the global workspace eight times over twelve days and
bought a harness wake, because the scanner had no per-item dedupe and shipped
a hardcoded urgency. Both are asserted here.

Extended the same evening: relevance was hardcoded too, which put every fresh
lab post at exactly the 0.600 wake floor and let an OpenAI national-security
policy announcement buy a Claude session at 20:11Z.

Extended again 3h25m after that, when an OpenAI customer case study ("How
NVIDIA scales expertise with ChatGPT Work") bought a session on the same 0.600
at 23:48Z. One demotion tier took the subject from 1 value to 2; it needed
range, not another word. Relevance is now three tiers and the asserted
invariant is ORDERING -- a model launch must out-bid an unclassified post,
which must out-bid the lab's own marketing -- so the gate keeps working when
the self-calibrating wake floor moves.

Extended again 2026-08-19, when the DEFAULT tier's own volume on the hf_papers
firehose was found setting the floor that HIGH has to clear (two sessions,
02:08Z and 02:44Z, both unrecognized paper abstracts). "Unrecognized" is a
near-miss on a curated feed but the base case on a feed with a fixed daily
quota, so unrecognized items are now priced per FEED, not just per subject.

Extended again the same day at 14:29Z: "Replit expands access to software
creation with GPT-5.6 Luna" bought a session because it is a THIRD promotion
grammar neither existing pattern covers -- "expands" does not open with "How"
and is not an outcome verb, so the "GPT-5" token alone reached HIGH. "Powered
by" is now its own tell: no lab writes that phrase about its own model.

Extended again 2026-08-20 20:13Z: "Introducing AI Futures" ("...reshape
power, governance, the economy, and individual freedom") bought a session on
HIGH via "Introducing" alone -- public affairs by kind, same as the very
first post this tier was built for, but phrased with none of that post's
words. Not "governance" or "power": both have a technical reading the
existing comment already warns off (see test_work_posts_keep_the_operational_
relevance's "AI governance for model deployment"). "individual freedom" does
not.

Extended again 2026-08-21, wake on [google_res] "How mobility gives language
models a deeper understanding of place" at 0.66: same class as the point-5
WeatherNext/Skala finding, not a new one -- Earth AI research (visit-intent
prediction, price-level classification, busyness estimation from anonymized
mobility data), zero shipping language. _SCI_DOMAIN_RE extended rather than
adding a fourth science-domain point next time; the pattern is the category.
"""
from __future__ import annotations

import json
import time

import pytest

import scanners.world.ai_labs as ai_labs


HOUR = 3600.0
DAY = 24 * HOUR


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    d = tmp_path / "scanner_cache"
    d.mkdir(parents=True)
    monkeypatch.setattr(ai_labs, "_CACHE_DIR", d)
    return d


def _seed(items, ts=None):
    ai_labs._write_cache({"ts": ts if ts is not None else time.time(), "items": items})


def _item(lab="anthropic", slug="a", title="A post", published=None, summary=""):
    return {"lab": lab, "title": title, "summary": summary,
            "link": f"https://example.invalid/{lab}/{slug}", "published": published}


# --------------------------------------------------------------------------
# test isolation — the cache used to be bound at import, so patching
# _CACHE_DIR (all tests/conftest.py does) left writes hitting the real tree
# --------------------------------------------------------------------------

def test_cache_and_seen_files_follow_patched_cache_dir(cache_dir):
    _seed([_item(published=time.time())])
    ai_labs.scan_ai_labs()
    assert (cache_dir / "ai_labs.json").exists()
    assert (cache_dir / "ai_labs_seen.json").exists()


# --------------------------------------------------------------------------
# dedupe
# --------------------------------------------------------------------------

def test_cold_start_baselines_silently(cache_dir):
    """Deploying the seen-set must not read the back catalogue as news."""
    _seed([_item(slug=str(i), published=time.time()) for i in range(6)])

    assert ai_labs.scan_ai_labs() == []

    seen = json.loads((cache_dir / "ai_labs_seen.json").read_text())
    assert len(seen) == 6


def test_item_triggers_once_and_never_again(cache_dir):
    _seed([_item(slug="old")])
    ai_labs.scan_ai_labs()  # cold-start baseline

    _seed([_item(slug="old"), _item(slug="new", title="New post", published=time.time())])
    first = ai_labs.scan_ai_labs()
    assert [t["title"] for t in first] == ["New post"]

    assert ai_labs.scan_ai_labs() == []
    assert ai_labs.scan_ai_labs() == []


def test_pinned_stale_item_cannot_refire_after_habituation(cache_dir):
    """The actual Opus-5 shape: one item sits at the top of the feed forever.

    Engine habituation would have let it back through after six hours; the
    seen-set is what makes "already emitted" permanent.
    """
    opus = _item(slug="claude-opus-5", title="Introducing Claude Opus 5",
                 published=time.time() - 25 * DAY)
    _seed([opus])
    ai_labs.scan_ai_labs()

    _seed([opus, _item(slug="fresh", title="Fresh", published=time.time())])
    assert [t["title"] for t in ai_labs.scan_ai_labs()] == ["Fresh"]

    for _ in range(10):
        _seed([opus, _item(slug="fresh", title="Fresh", published=time.time())])
        assert ai_labs.scan_ai_labs() == []


def test_seen_set_prunes_by_recency_not_key_order(cache_dir, monkeypatch):
    monkeypatch.setattr(ai_labs, "_SEEN_MAX", 3)
    now = time.time()
    ai_labs._write_seen({"zzz-newest": now, "aaa-oldest": now - 100, "mmm": now - 50,
                         "bbb-older": now - 90})

    seen = json.loads((cache_dir / "ai_labs_seen.json").read_text())
    assert set(seen) == {"zzz-newest", "mmm", "bbb-older"}


# --------------------------------------------------------------------------
# urgency is evidence
# --------------------------------------------------------------------------

@pytest.mark.parametrize("age_h,expected", [
    (0.0, 0.25),
    (23.0, 0.25),
    (48.0, 0.125),
    (72.0, 0.0),
    (25 * 24, 0.0),
])
def test_urgency_decays_with_publish_age(age_h, expected):
    now = time.time()
    assert ai_labs._urgency_for(now - age_h * HOUR, now) == pytest.approx(expected)


def test_unknown_publish_date_fails_open(cache_dir):
    """A parser regression must not silently make the scanner deaf."""
    now = time.time()
    assert ai_labs._urgency_for(None, now) == 0.25

    _seed([_item(slug="baseline")])
    ai_labs.scan_ai_labs()
    _seed([_item(slug="baseline"), _item(slug="undated", title="Undated")])
    assert ai_labs.scan_ai_labs()[0]["urgency"] == 0.25


def test_stale_item_bids_below_a_fresh_one(cache_dir):
    """WorldSignals prices 0.25 + 0.4*relevance + 0.2*urgency. At the
    operational relevance of 0.75, urgency is what separates a month-old post
    from this morning's — 0.60 (at the default 0.600 floor) vs 0.55."""
    now = time.time()
    _seed([_item(slug="baseline")])
    ai_labs.scan_ai_labs()

    _seed([_item(slug="baseline"),
           _item(lab="openai", slug="fresh", title="Fresh", published=now - HOUR),
           _item(lab="deepmind", slug="stale", title="Stale", published=now - 25 * DAY)])
    by_title = {t["title"]: t for t in ai_labs.scan_ai_labs()}

    def salience(t):
        return min(0.75, 0.25 + 0.4 * t["relevance"] + 0.2 * t["urgency"])

    assert salience(by_title["Fresh"]) == pytest.approx(0.60)
    assert salience(by_title["Stale"]) == pytest.approx(0.55)


def test_newest_first_within_a_lab(cache_dir):
    """anthropic.com/news leads with a pinned block, so feed order put a
    month-old card first and the newest post fifth, past _MAX_TRIGGERS."""
    now = time.time()
    _seed([_item(slug="baseline")])
    ai_labs.scan_ai_labs()

    _seed([_item(slug="baseline")] + [
        _item(slug="pinned", title="Pinned old", published=now - 25 * DAY),
        _item(slug="mid", title="Middle", published=now - 5 * DAY),
        _item(slug="newest", title="Newest", published=now - HOUR),
    ])
    assert [t["title"] for t in ai_labs.scan_ai_labs()][0] == "Newest"


# --------------------------------------------------------------------------
# relevance is evidence
# --------------------------------------------------------------------------

def _salience(relevance, urgency):
    """WorldSignalsModule.generate_bid, verbatim."""
    return min(0.75, 0.25 + 0.4 * relevance + 0.2 * urgency)


@pytest.mark.parametrize("title", [
    # the post that woke a session on 2026-08-18 at 20:11Z, and its siblings
    "Strengthening Democratic Oversight in National Security",
    "New policy ideas for the Intelligence Age",
    "Our comment on the EU AI Act",
    "Working with the U.S. Congress on AI",
    "Tino Cuellar to join Anthropic as Chief Global Affairs Officer",
    "Findings from the Anthropic Economic Index",
])
def test_public_affairs_posts_price_below_the_wake_floor(title):
    relevance = ai_labs._relevance_for(title)
    assert relevance == ai_labs._RELEVANCE_NON_WORK
    assert _salience(relevance, 0.25) < 0.600


@pytest.mark.parametrize("title", [
    "How Claude's text watermark works",
    "Investigating three real-world incidents in our cybersecurity evaluations",
    # terms with a technical reading must NOT read as public affairs
    "A new policy gradient method for agent training",
    "AI governance for model deployment",
    "Echoverse: evolving environments for computer-use agents",
])
def test_work_posts_keep_the_operational_relevance(title):
    assert ai_labs._relevance_for(title) == ai_labs._RELEVANCE_DEFAULT


def test_unrecognized_subject_fails_open(cache_dir):
    """A vocabulary that drifts out of date must not make the scanner deaf."""
    assert ai_labs._relevance_for("", "") == ai_labs._RELEVANCE_DEFAULT
    assert ai_labs._relevance_for("Qwertyuiop asdfghjkl") == ai_labs._RELEVANCE_DEFAULT

    _seed([_item(slug="baseline")])
    ai_labs.scan_ai_labs()
    _seed([_item(slug="baseline"), _item(slug="odd", title="Zxcvbnm")])
    assert ai_labs.scan_ai_labs()[0]["relevance"] == ai_labs._RELEVANCE_DEFAULT


def test_the_summary_counts_not_just_the_title(cache_dir):
    """openai's RSS carries the subject in the description, not the headline."""
    assert ai_labs._relevance_for(
        "The Defender's Window",
        "What this means for lawmakers drafting the next AI act.",
    ) == ai_labs._RELEVANCE_NON_WORK


def test_both_wakes_replayed_end_to_end(cache_dir):
    """The 2026-08-18 20:11Z and 23:48Z wakes, replayed together.

    A fresh lab post used to price at exactly 0.600 whatever its subject, and
    the gate filters on `salience < floor` — so every one of them cleared the
    0.600 floor by a margin of zero. Four equally-fresh posts, so urgency is
    held constant and only the subject can move the number.
    """
    now = time.time()
    _seed([_item(slug="baseline")])
    ai_labs.scan_ai_labs()

    _seed([_item(slug="baseline"),
           _item(lab="openai", slug="policy", published=now - HOUR,
                 title="Strengthening Democratic Oversight in National Security"),
           _item(lab="openai", slug="advert", published=now - HOUR,
                 title="How NVIDIA scales expertise with ChatGPT Work"),
           _item(lab="deepmind", slug="paper", published=now - HOUR,
                 title="Towards demystifying the creativity of diffusion models"),
           _item(lab="anthropic", slug="model", published=now - HOUR,
                 title="Introducing Claude Opus 5")])
    by_title = {t["title"]: t for t in ai_labs.scan_ai_labs()}

    policy = by_title["Strengthening Democratic Oversight in National Security"]
    advert = by_title["How NVIDIA scales expertise with ChatGPT Work"]
    paper = by_title["Towards demystifying the creativity of diffusion models"]
    model = by_title["Introducing Claude Opus 5"]

    assert policy["urgency"] == advert["urgency"] == 0.25  # equally fresh
    assert paper["urgency"] == model["urgency"] == 0.25
    assert _salience(policy["relevance"], policy["urgency"]) == pytest.approx(0.46)
    assert _salience(advert["relevance"], advert["urgency"]) == pytest.approx(0.46)
    assert _salience(paper["relevance"], paper["urgency"]) == pytest.approx(0.60)
    assert _salience(model["relevance"], model["urgency"]) == pytest.approx(0.68)


# --------------------------------------------------------------------------
# relevance has RANGE — the 23:48Z wake, and why one more word was not the fix
# --------------------------------------------------------------------------

@pytest.mark.parametrize("title", [
    # the post that woke a session on 2026-08-18 at 23:48Z
    "How NVIDIA scales expertise with ChatGPT Work",
    "Asana cleared 5 years of engineering work in 2 weeks with Codex",
    "Model ML completes finance work more efficiently with GPT-5.6 Sol",
    "From assistance to execution: How enterprises put AI to work",
    "How Canada uses Claude: Findings from the Anthropic Economic Index",
    "A Contoso case study: shipping faster",
    # organisational PR the docstring already claimed to cover, and did not
    "OpenAI appoints Dali Rajic as Chief Revenue Officer",
    "OpenAI's letter to Governor Abbott on responsible AI infrastructure",
    "Partnering with CodeAI to prepare the first AI generation",
    "OpenAI joins PORTS-Pike project",
])
def test_promotional_and_org_posts_price_below_the_wake_floor(title):
    assert ai_labs._relevance_for(title) == ai_labs._RELEVANCE_NON_WORK
    assert _salience(ai_labs._relevance_for(title), 0.25) < 0.600


@pytest.mark.parametrize("title", [
    "Introducing Claude Opus 5",
    "Introducing Gemini 3.7 Flash",
    "Previewing Ultrafast mode: GPT-5.6 Sol at up to 14X the speed",
    "Improving Fable 5's biology safeguards",
    "Updated pricing for the Batch API",
    "Deprecating the legacy completions endpoint",
])
def test_shipping_posts_clear_the_floor_with_margin(title):
    """A moving floor is the point. The wake floor self-calibrates, and at
    0.600 a model launch cleared it by exactly zero — so HIGH is priced with
    real margin instead.

    The "three more such winners would have ratcheted it to 0.65" this
    docstring used to give as the reason was measured false on 2026-09-04:
    the floor is a 90th percentile, so it answers only to the top 10% of
    cycles, and no single source arrives anywhere near that often. Nine
    DEFAULT winners over 6.8 days moved it zero. The margin below is
    therefore load-bearing on its own — there is no ratchet behind it. See
    tests/act/test_floor_ratchet_arrival_rate.py.
    """
    assert ai_labs._relevance_for(title) == ai_labs._RELEVANCE_HIGH
    assert _salience(ai_labs._relevance_for(title), 0.25) > 0.600


@pytest.mark.parametrize("title", [
    # the two papers that bought consecutive sessions, 02:08Z and 02:44Z
    "Agentic ESOpt: Fine-Tuning Long-Horizon LLM Agents with Minimal GPU Requirements",
    "GS-Voxel: Fitting-Free Structured Latents for Large-Scale 3DGS Generation",
    "Accuracy and Order Sensitivity Diverge Under Label-Free Strategies",
])
def test_a_firehose_papers_unrecognized_item_prices_below_the_floor(title):
    """On hf_papers, "unrecognized" is the daily quota, not a near-miss. Fail
    open there and the feed pays wake price ten times a day.

    This demotion is the ONLY thing pricing that quota. The second half of
    this docstring used to add "and its own 0.600 bids become the p90 that
    lifts the floor it has to clear" — false, and the reason it matters is
    that it made the demotion look like a belt-and-braces nicety rather than
    the whole mechanism. A 90th-percentile floor answers to the top 10% of
    cycles; a source at ~0.65% of cycles cannot reach it at any window size.
    See tests/act/test_floor_ratchet_arrival_rate.py."""
    assert ai_labs._relevance_for(title, "", "hf_papers") == ai_labs._RELEVANCE_FIREHOSE
    assert _salience(ai_labs._relevance_for(title, "", "hf_papers"), 0.25) < 0.590
    # identical title on a curated feed still fails OPEN
    assert ai_labs._relevance_for(title, "", "anthropic") == ai_labs._RELEVANCE_DEFAULT


def test_the_firehose_demotion_does_not_blind_the_feed():
    """Priced, not silenced: HIGH is asked before the demotion, so a paper
    feed that does announce a shipped thing still clears the floor."""
    assert ai_labs._relevance_for(
        "Introducing Qwen-3.8", "", "hf_papers"
    ) == ai_labs._RELEVANCE_HIGH
    assert _salience(
        ai_labs._relevance_for("Introducing Qwen-3.8", "", "hf_papers"), 0.25
    ) > 0.600


def test_a_paper_title_with_a_bare_ship_word_is_not_a_launch():
    """hm-#1233: "API" in a paper title is a topic, not a shipped API. On the
    firehose only a versioned model promotes; a curated lab keeps full HIGH."""
    title = ("AnyTool-Agent: API-Guided Tool Use for Data-Scarce Ecosystems "
             "via Execution-Grounded Policy Optimization")
    assert ai_labs._relevance_for(title, "", "hf_papers") == ai_labs._RELEVANCE_FIREHOSE
    assert _salience(ai_labs._relevance_for(title, "", "hf_papers"), 0.25) < 0.590
    assert ai_labs._relevance_for(title, "", "anthropic") == ai_labs._RELEVANCE_HIGH


def test_the_lab_reaches_relevance_from_the_scan(cache_dir):
    """End-to-end: the demotion is worthless if the call site drops `lab`."""
    _seed([_item(lab="hf_papers", slug="baseline")])
    ai_labs.scan_ai_labs()
    _seed([
        _item(lab="hf_papers", slug="baseline"),
        _item(lab="hf_papers", slug="paper", title="Zxcvbnm Asdfgh For Long-Horizon Agents"),
        _item(lab="anthropic", slug="post", title="Zxcvbnm Asdfgh For Long-Horizon Agents"),
    ])
    by_lab = {t["lab"]: t["relevance"] for t in ai_labs.scan_ai_labs()}
    assert by_lab["hf_papers"] == ai_labs._RELEVANCE_FIREHOSE
    assert by_lab["anthropic"] == ai_labs._RELEVANCE_DEFAULT


def test_marketing_that_names_a_model_is_still_marketing():
    """Order of the two checks, asserted. A case study quotes the product it
    sells, so a model token inside one must not buy it the HIGH tier."""
    assert ai_labs._relevance_for(
        "Model ML completes finance work more efficiently with GPT-5.6 Sol"
    ) == ai_labs._RELEVANCE_NON_WORK


def test_powered_by_is_promotion_without_a_buyer_capture():
    """The 2026-08-19 14:29Z wake. Neither _PROMO_HOW_RE ("expands" does not
    open the title with "How") nor _PROMO_OUTCOME_RE ("expands" and
    "introduces" are not outcome verbs) matched, so the model token alone
    bought "Replit expands access to software creation with GPT-5.6 Luna"
    the HIGH tier.

    As of 2026-09-03 _PROMO_OUTCOME_RE does catch this title: its verb slot
    is a shape rather than a whitelist, so "expands" no longer walks through.
    Kept as-is anyway, and deliberately. What it pins is the OTHER route --
    a promo whose headline carries no product tail at all and is given away
    only by "powered by <model>" in the summary. Two rules covering one post
    is defence in depth, not duplication."""
    title = "Replit expands access to software creation with GPT-5.6 Luna"
    summary = (
        "Replit introduces Free Mode, powered by GPT-5.6 Luna, so anyone "
        "can turn ideas into working software without worrying about tokens."
    )
    assert ai_labs._relevance_for(title, summary) == ai_labs._RELEVANCE_NON_WORK
    assert _salience(ai_labs._relevance_for(title, summary), 0.25) < 0.600


def test_promotion_reads_the_title_only_demotion_reads_the_summary():
    """Asymmetric on purpose: a wrong demotion costs silence, a wrong
    promotion spends a Claude session. Measured on the live sweep — a
    document-extraction paper cleared HIGH because its ABSTRACT said
    "sonnet-5"."""
    assert ai_labs._relevance_for(
        "Valid Per-Field Selective Risk Control for Document Extraction",
        "We evaluate against gpt-5.6 and sonnet-5 on three benchmarks.",
    ) == ai_labs._RELEVANCE_DEFAULT
    assert ai_labs._relevance_for(
        "The Defender's Window",
        "What this means for lawmakers drafting the next AI act.",
    ) == ai_labs._RELEVANCE_NON_WORK


def test_ai_applied_to_another_scientific_field_is_not_builder_news():
    """Point 5 in the module docstring. Real lab research, but nothing here
    bears on building with the models, so neither NON-WORK check (not public
    affairs, not promotion) nor HIGH (no model/API language) catches it —
    both won the workspace on DEFAULT before this demotion: WeatherNext
    three times in 30h (2026-08-06 to -08) and Skala/DFT fresh again on
    2026-08-20, a brand-new post the dedupe fix does not touch."""
    assert ai_labs._relevance_for(
        "WeatherNext: AI model achieves breakthrough in forecasting cyclones",
        "", "deepmind",
    ) == ai_labs._RELEVANCE_NON_WORK
    assert ai_labs._relevance_for(
        "Broadening access to Skala creates a faster path to predictive DFT",
        "Skala 1.1, the updated deep-learning exchange-correlation functional "
        "from Microsoft Research, provides greater accuracy",
        "msft_research",
    ) == ai_labs._RELEVANCE_NON_WORK


def test_a_societal_impact_essay_is_public_affairs_by_different_words():
    """The 2026-08-20 20:13Z wake. "Introducing" alone reached HIGH; the
    existing public-affairs phrase list had nothing for "power, governance,
    the economy, and individual freedom" because it is a new vocabulary for
    the same kind of post, not a new kind of post."""
    title = "Introducing AI Futures"
    summary = (
        "Introducing AI Futures, a new OpenAI blog exploring how "
        "transformative AI could reshape power, governance, the economy, "
        "and individual freedom."
    )
    assert ai_labs._relevance_for(title, summary) == ai_labs._RELEVANCE_NON_WORK
    assert _salience(ai_labs._relevance_for(title, summary), 0.25) < 0.600


def test_geospatial_mobility_research_is_the_same_class_as_weathernext():
    """Point 7 in the module docstring, the 2026-08-21 wake. [google_res]
    "How mobility gives language models a deeper understanding of place" is
    Earth AI research (visit-intent prediction, price-level classification,
    busyness estimation from anonymized mobility data) — same "AI applied to
    a different scientific field" class as WeatherNext/Skala, just a field
    point 5 didn't enumerate. "mobility" alone is not matched (robotics posts
    use it for actuation/movement) — only paired with the geospatial-data
    phrasing this class of post actually uses."""
    title = "How mobility gives language models a deeper understanding of place"
    summary = (
        "Mobility-Embedded POIs combine static text metadata with real-world "
        "mobility patterns and mobility data to improve visit intent "
        "prediction, price level classification, and busyness estimation."
    )
    assert ai_labs._relevance_for(title, summary, "google_res") == ai_labs._RELEVANCE_NON_WORK
    # a robotics post using "mobility" for actuation must NOT be demoted
    assert ai_labs._relevance_for(
        "Introducing a new robot mobility controller for uneven terrain",
        "The controller improves legged robot mobility over rocky terrain",
    ) != ai_labs._RELEVANCE_NON_WORK


def test_an_eval_governance_pilot_with_institutes_is_public_affairs():
    """Point 8 in the module docstring, the 2026-08-27 22:34Z wake. [deepmind]
    "Piloting the world's first double-blind AI evaluations" is a methodology
    pilot with national AI safety institutes — assurance infrastructure, not
    builder news — and the deepmind feed's summary is the title verbatim, so
    the headline is the only evidence. "double-blind" is the phrase-level
    tell; "safety institute(s)" catches the sibling posts phrased as a
    partnership. "piloting" must NOT promote to HIGH (a pilot is not a
    launch), and bare "evaluation" must NOT demote (the work-posts test's
    "cybersecurity evaluations" title keeps its technical reading)."""
    title = "Piloting the world's first double-blind AI evaluations"
    relevance = ai_labs._relevance_for(title, title)  # summary == title, as shipped
    assert relevance == ai_labs._RELEVANCE_NON_WORK
    assert _salience(relevance, 0.25) < 0.600
    # the partnership phrasing of the same class, no "double-blind" anywhere
    assert ai_labs._relevance_for(
        "Working with the UK AI Safety Institute on frontier model testing",
    ) == ai_labs._RELEVANCE_NON_WORK
    # "piloting" alone is not launch language and not demotion language either
    assert ai_labs._relevance_for(
        "Piloting qwertyuiop asdfghjkl",
    ) == ai_labs._RELEVANCE_DEFAULT


def test_policy_principles_essay_is_public_affairs():
    """Point 16 in the module docstring, the 2026-12-15 22:11Z wake
    (hm-#1261). [anthropic] "Policy principles for embedding independent
    evaluators in frontier AI companies" is the same public-affairs essay
    class "policy ideas" has demoted since 2026-08-18 -- just a surface form
    the list had not seen. Must demote at lab="anthropic", where the bare
    DEFAULT tier bought the session, and must NOT touch a title using
    "policy" in its RL sense."""
    title = ("Policy principles for embedding independent evaluators in "
             "frontier AI companies")
    relevance = ai_labs._relevance_for(title, "", lab="anthropic")
    assert relevance == ai_labs._RELEVANCE_NON_WORK
    assert _salience(relevance, 0.25) < 0.550
    assert ai_labs._relevance_for(
        "Policy optimization for tool use", "", lab="anthropic",
    ) == ai_labs._RELEVANCE_DEFAULT


def test_a_partnership_titled_as_a_verb_is_public_affairs():
    """Point 14 in the module docstring, the 2026-10-23 02:05 EDT wake.
    "OpenAI and Poland's NASK partner to advance AI safety and security" is a
    lab partnership with no "with" and no "partnership" in it. The verb form
    demotes only behind a named subject opening the headline: "partners to
    <verb>" is also ordinary builder copy, and NON-WORK reads the summary."""
    title = "OpenAI and Poland's NASK partner to advance AI safety and security"
    relevance = ai_labs._relevance_for(title, title)
    assert relevance == ai_labs._RELEVANCE_NON_WORK
    assert _salience(relevance, 0.25) < 0.600
    for headline in (
        "Anthropic partners to expand Claude access in Japan",
        "Google DeepMind partners to bring Gemini to classrooms",
        "Signing an MoU with the Singapore AI Safety Institute",
        "A memorandum of understanding on AI safety research",
    ):
        assert ai_labs._relevance_for(headline) == ai_labs._RELEVANCE_NON_WORK, headline
    for headline in (
        "Our launch partners to test the upcoming features",
        "Open to our partners to build integrations with the platform",
        "Our new developer partner program",
    ):
        assert ai_labs._relevance_for(headline) == ai_labs._RELEVANCE_DEFAULT, headline
    # builder copy in the summary must not cost a launch its HIGH tier
    assert ai_labs._relevance_for(
        "Introducing GPT-6",
        "Available today to our launch partners to build with the new API",
    ) == ai_labs._RELEVANCE_HIGH


def test_a_vendor_contract_decision_is_public_affairs():
    """Point 9 in the module docstring, the 2026-08-29 02:12Z wake. [openai]
    "Our decision on Cursor following its acquisition by SpaceX" is one
    vendor's commercial decision about one customer — the same "org
    partnerships" class the list has named since 2026-08-19, arriving
    through M&A and a contract ending rather than a partnership starting.
    Nothing a builder can build, buy or call changes."""
    title = "Our decision on Cursor following its acquisition by SpaceX"
    summary = ("Our decision to wind down our contract providing OpenAI "
               "models to Cursor following its acquisition by SpaceX.")
    relevance = ai_labs._relevance_for(title, summary, "openai")
    assert relevance == ai_labs._RELEVANCE_NON_WORK
    assert _salience(relevance, 0.25) < 0.600
    # the headline alone is enough — the openai RSS summary is not guaranteed
    assert ai_labs._relevance_for(title) == ai_labs._RELEVANCE_NON_WORK
    # siblings of the class, phrased through the other verbs
    for sibling in (
        "Anthropic acquired by qwertyuiop",
        "Terminating our agreement with Qwertyuiop",
        "We have signed a commercial agreement with Qwertyuiop",
        "Google and Qwertyuiop announce a merger",
    ):
        assert ai_labs._relevance_for(sibling) == ai_labs._RELEVANCE_NON_WORK, sibling


@pytest.mark.parametrize("title,summary", [
    # NON-WORK is checked FIRST and wins over HIGH, so a demotion pattern that
    # matched any of these would make the scanner deaf to real builder news.
    ("Winding down GPT-4.5 in the API", "The model is deprecated."),
    ("Deprecating o3: sunsetting the model on August 26", ""),
    ("Testing our API contract with schema validation", ""),
    ("Data acquisition for long-horizon agent training", ""),
    ("Merging expert models without retraining", ""),
    ("Extending the context window to 1M tokens", ""),
])
def test_the_commercial_grammar_does_not_demote_shipping_news(title, summary):
    assert ai_labs._relevance_for(title, summary) != ai_labs._RELEVANCE_NON_WORK


# --------------------------------------------------------------------------
# date extraction
# --------------------------------------------------------------------------

@pytest.mark.parametrize("text,ymd", [
    # real anthropic card shapes — the date renders before or after the label
    ("Introducing Claude Opus 5 Product Jul 24, 2026 Opus 5 is a step change", (2026, 7, 24)),
    ("Aug 14, 2026 Announcements How Claude's text watermark works", (2026, 8, 14)),
    ("Alignment May 8, 2026 Teaching Claude why", (2026, 5, 8)),
    # RFC 822 (RSS) and ISO 8601 (Atom / JSON)
    ("Tue, 14 Aug 2026 09:00:00 +0000", (2026, 8, 14)),
    ("2026-08-14T09:00:00Z", (2026, 8, 14)),
])
def test_parse_date_handles_every_shipped_feed_shape(text, ymd):
    import datetime

    ts = ai_labs._parse_date(text)
    assert ts is not None
    got = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
    assert (got.year, got.month, got.day) == ymd


@pytest.mark.parametrize("text", ["", "no date at all", "Foo 99, 2026", None])
def test_parse_date_returns_none_rather_than_guessing(text):
    assert ai_labs._parse_date(text) is None


def test_rss_parser_captures_pubdate():
    xml = """<rss><channel><item>
      <title>A model release</title>
      <link>https://example.invalid/post</link>
      <description>Body text</description>
      <pubDate>Tue, 14 Aug 2026 09:00:00 +0000</pubDate>
    </item></channel></rss>"""
    items = ai_labs._parse_feed(xml, "openai")
    assert len(items) == 1
    assert items[0]["published"] == ai_labs._parse_date("Tue, 14 Aug 2026 09:00:00 +0000")


def test_anthropic_scraper_captures_card_date():
    html = ('<a href="/news/claude-opus-5">Product Jul 24, 2026 '
            'Introducing Claude Opus 5</a>')
    items = ai_labs._parse_anthropic_html(html, "anthropic")
    assert len(items) == 1
    assert items[0]["published"] == ai_labs._parse_date("Jul 24, 2026")


def test_hf_json_captures_published_at():
    payload = json.dumps([{"paper": {"id": "2608.15089", "title": "A paper",
                                     "summary": "s", "publishedAt": "2026-08-14T09:00:00Z"}}])
    items = ai_labs._parse_hf_json(payload)
    assert len(items) == 1
    assert items[0]["published"] == ai_labs._parse_date("2026-08-14T09:00:00Z")


# --------------------------------------------------------------------------
# scanner contract
# --------------------------------------------------------------------------

def test_unreadable_seen_file_is_treated_as_cold_start(cache_dir):
    (cache_dir / "ai_labs_seen.json").write_text("{ not json")
    _seed([_item(published=time.time())])

    assert ai_labs.scan_ai_labs() == []
    assert json.loads((cache_dir / "ai_labs_seen.json").read_text())


def test_every_feed_down_stays_cold_instead_of_baselining_empty(cache_dir):
    """Baselining an empty sweep would mark nothing seen, then read the whole
    back catalogue as new on the next sweep that actually reaches a feed."""
    _seed([])

    assert ai_labs.scan_ai_labs() == []
    assert not (cache_dir / "ai_labs_seen.json").exists()

    _seed([_item(slug=str(i), published=time.time()) for i in range(4)])
    assert ai_labs.scan_ai_labs() == []  # cold start happens now, silently


# hm-#1233: bare ship words (API/SDK/release/pricing) are ordinary paper
# vocabulary on a firehose feed; only a named model version promotes there.
def test_firehose_paper_with_api_in_title_prices_below_high():
    title = ("AnyTool-Agent: API-Guided Tool Use for Data-Scarce Ecosystems "
             "via Execution-Grounded Policy Optimization")
    got = ai_labs._relevance_for(title, "", lab="hf_papers")
    assert got == ai_labs._RELEVANCE_FIREHOSE
    assert got < 0.5


@pytest.mark.parametrize("title", [
    "An SDK for Reproducible Agent Evaluation",
    "Pricing Strategies in LLM Marketplaces",
    "We Release a Benchmark for Tool Use",
])
def test_firehose_paper_bare_ship_words_do_not_promote(title):
    got = ai_labs._relevance_for(title, "", lab="hf_papers")
    assert got == ai_labs._RELEVANCE_FIREHOSE


def test_firehose_paper_naming_a_versioned_model_still_promotes():
    got = ai_labs._relevance_for("GPT-6 Technical Report", "", lab="hf_papers")
    assert got == ai_labs._RELEVANCE_HIGH


def test_curated_feed_keeps_api_as_high():
    got = ai_labs._relevance_for("Introducing the new Batch API", "", lab="openai")
    assert got == ai_labs._RELEVANCE_HIGH
