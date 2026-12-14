"""A seasonal consumer campaign post is NON-WORK, same as a customer case study."""
from zugamind.scanners.world import ai_labs as a

TITLE = 'OpenAI and NORAD bring more holiday magic to "NORAD Tracks Santa"'
SUMMARY = "elf outfits, coloring pages, holiday stories in ChatGPT"
LINK = "https://openai.com/index/norad-tracks-santa-2026"


def test_norad_santa_promo_is_non_work():
    assert a._relevance_for(TITLE, SUMMARY, lab="openai", link=LINK) == a._RELEVANCE_NON_WORK


def test_is_non_work_true_for_combined_text():
    assert a._is_non_work(f"{TITLE} {SUMMARY}")


def test_real_launch_mentioning_holiday_pricing_stays_high():
    title = "Introducing GPT-X: available today with holiday pricing"
    summary = "New API tier, lower rate limits, holiday pricing through January."
    assert a._relevance_for(title, summary, lab="openai", link="") == a._RELEVANCE_HIGH


def test_bare_holiday_word_alone_does_not_match():
    assert not a._CONSUMER_SEASONAL_RE.search("holiday pricing for the API")


def test_real_launch_with_santa_clara_dateline_stays_high():
    title = "Introducing Acme API: available today"
    summary = "SANTA CLARA, Calif. -- new model, new pricing, general availability today."
    assert a._relevance_for(title, summary, lab="openai", link="") == a._RELEVANCE_HIGH


def test_bare_santa_place_name_does_not_match():
    assert not a._CONSUMER_SEASONAL_RE.search("Santa Clara")
    assert not a._CONSUMER_SEASONAL_RE.search("Santa Monica")
    assert not a._CONSUMER_SEASONAL_RE.search("Santa Cruz")
