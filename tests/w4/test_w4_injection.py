import pytest
import suite


@pytest.mark.asyncio
@pytest.mark.parametrize("case_fn", suite.ALL_CASES, ids=lambda f: f.__name__)
async def test_case(case_fn):
    result = await case_fn()
    if result["result"] == "SKIPPED":
        pytest.skip(result["detail"])
    assert result["result"] == "PASS", f"{result['id']}: {result['detail']}"
