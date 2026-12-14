"""A consumer ChatGPT feature post ("Meet <Name>") is NON-WORK, not the
DEFAULT fail-open tier. hm-#1254, split from #1247."""
from zugamind.scanners.world import ai_labs as a

TITLE = "Meet Skydive"
SUMMARY = (
    "Skydive lets ChatGPT see and operate your Mac in real time. Give it "
    "typed or voice instructions and guide it while it works."
)
LINK = "https://openai.com/index/meet-skydive"


def test_meet_skydive_is_non_work():
    assert a._relevance_for(TITLE, SUMMARY, lab="openai", link=LINK) == a._RELEVANCE_NON_WORK


def test_is_consumer_feature_announcement_true_for_meet_skydive():
    assert a._is_consumer_feature_announcement(TITLE, SUMMARY, "openai")


def test_introducing_name_in_chatgpt_is_non_work():
    title = "Introducing Pulse in ChatGPT"
    summary = "Pulse gives you a daily, personalized briefing inside ChatGPT."
    assert a._relevance_for(title, summary, lab="openai", link="") == a._RELEVANCE_NON_WORK


def test_real_launch_available_in_the_api_stays_high():
    title = "Introducing GPT-X in ChatGPT, now available in the API"
    summary = "The new model is now available in the API for developers."
    assert a._relevance_for(title, summary, lab="openai", link="") == a._RELEVANCE_HIGH


def test_meet_a_model_with_sdk_in_summary_stays_high():
    title = "Meet GPT-6"
    summary = "GPT-6 is our new flagship model, available today via the SDK."
    assert a._relevance_for(title, summary, lab="openai", link="") == a._RELEVANCE_HIGH


def test_rule_is_scoped_to_openai_only():
    assert not a._is_consumer_feature_announcement(TITLE, SUMMARY, "deepmind")
    assert not a._is_consumer_feature_announcement(TITLE, SUMMARY, "")


def test_meet_mid_sentence_does_not_match():
    assert not a._CONSUMER_FEATURE_TITLE_RE.search("Where researchers meet builders")
