"""A post filed under /customer-stories/ is NON-WORK, whatever its headline grammar."""
from zugamind.scanners.world import ai_labs as a

TITLE = "At CodeRabbit, a designer turns ideas into software with Codex"
SUMMARY = ("From her first pull request to an animation that customers love, Isabella Wang "
           "uses Codex to take her designs all the way to production.")
LINK = "https://openai.com/business/customer-stories/coderabbit-design-production-codex"


def test_customer_story_link_is_non_work():
    assert a._relevance_for(TITLE, SUMMARY, lab="openai", link=LINK) == a._RELEVANCE_NON_WORK


def test_same_post_without_the_link_still_fails_open():
    assert a._relevance_for(TITLE, SUMMARY, lab="openai", link="") == a._RELEVANCE_DEFAULT


def test_segment_boundary_and_query_ignored():
    assert not a._link_is_customer_story("https://x.com/customer-storytelling-tips")
    assert not a._link_is_customer_story("https://x.com/index/post?from=/customer-stories/")
    assert a._link_is_customer_story("https://x.com/customer-story/acme")


def test_customer_story_outranks_high_title():
    # 2026-12-15 wake: "API" in the title scored HIGH before the link was read.
    title = "Ollive AI keeps agents in check with the Decisions API and Codex"
    summary = ("Ollive AI is building an insurance layer for AI liability using the "
               "Decisions API to flag potential violations and Codex to test fixes.")
    link = "https://openai.com/business/customer-stories/ollive-ai-decisions-api"
    assert a._relevance_for(title, summary, lab="openai", link=link) == a._RELEVANCE_NON_WORK
    assert a._relevance_for(title, summary, lab="openai", link="") == a._RELEVANCE_HIGH
