import math

import pytest

from app.ai import relevance
from app.domain.enums import ProcessingStatus
from app.services.pipeline import cheap_verdict

TEXT = "A long enough plain text about nothing in particular. " * 5
SPORT = {"prefilter": "strategic"}


def test_score_needs_a_vector_of_the_trained_model():
    assert relevance.score([0.1] * 8) is None
    assert relevance.score([0.0] * len(relevance._COEF)) is None
    assert relevance.score([math.nan] * len(relevance._COEF)) is None
    towards = relevance.score(relevance._COEF)
    away = relevance.score([-c for c in relevance._COEF])
    assert towards > 0.95 and away < 0.05
    assert relevance.score([c * 7 for c in relevance._COEF]) == towards  # length does not matter


@pytest.mark.parametrize(
    ("config", "force", "score", "expected"),
    [
        (None, False, 0.2, ProcessingStatus.IRRELEVANT),  # every source, not only opted-in ones
        (SPORT, False, 0.8, None),  # no strategic word, but the meaning is strategic
        (SPORT, False, None, ProcessingStatus.IRRELEVANT),  # not scored: keyword rule
        (None, False, None, None),
        (SPORT, True, 0.1, None),  # a person asked for processing
    ],
)
def test_score_decides_and_keywords_are_the_fallback(config, force, score, expected):
    assert cheap_verdict("Title", TEXT, config, force, score) == expected


def test_borderline_score_with_strategic_headline_goes_to_the_model():
    assert cheap_verdict("Republicans oppose F-35 sale", TEXT, None, score=0.29) is None
    assert cheap_verdict("Republicans oppose F-35 sale", TEXT, None, score=0.1) == ProcessingStatus.IRRELEVANT
    assert cheap_verdict("Republicans oppose tax cut", TEXT, None, score=0.29) == ProcessingStatus.IRRELEVANT


def test_threshold_is_configurable():
    assert cheap_verdict("Title", TEXT, None, score=0.6, threshold=0.7) == ProcessingStatus.IRRELEVANT
