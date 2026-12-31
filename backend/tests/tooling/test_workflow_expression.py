"""How the tests of the workflows read a value that is not there: as GitHub Actions does, which compares it as the
number 0."""
import pytest

from backend.tests.tooling.workflow_expression import evaluate


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("${{ steps.skipped.outputs.count == '0' }}", True),
        ("${{ steps.skipped.outputs.count == '' }}", True),
        ("${{ steps.skipped.outputs.count != '' }}", False),
        ("${{ steps.skipped.outputs.count == '1' }}", False),
        ("${{ steps.skipped.outputs.idle == 'true' }}", False),
        ("${{ startsWith(github.head_ref, 'release/v') }}", False),
    ],
)
def test_a_value_that_is_not_there_compares_as_zero(expression, expected):
    assert evaluate(expression, {}) is expected
