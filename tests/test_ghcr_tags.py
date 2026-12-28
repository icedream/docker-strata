import io
import json
from pathlib import Path
import unittest
from unittest import mock

from scripts import ghcr_tags


class FakeResponse(io.BytesIO):
    def __init__(self, payload, link=None):
        super().__init__(json.dumps(payload).encode())
        self.headers = {} if link is None else {"Link": link}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class PaginationTests(unittest.TestCase):
    def test_reads_more_than_one_hundred_tags(self):
        first = [f"tag-{index:03d}" for index in range(100)]
        second = [f"tag-{index:03d}" for index in range(100, 141)]
        responses = [
            FakeResponse({"tags": first}, '</v2/icedream/strata/tags/list?last=tag-099&n=0>; rel="next"'),
            FakeResponse({"tags": second}),
        ]
        calls = []

        def opener(request, timeout):
            calls.append((request.full_url, timeout))
            return responses.pop(0)

        tags = ghcr_tags.fetch_tags("ghcr.io", "icedream/strata", "secret", opener=opener)

        self.assertEqual(141, len(tags))
        self.assertEqual("tag-000", tags[0])
        self.assertEqual("tag-140", tags[-1])
        self.assertEqual(2, len(calls))
        self.assertIn("last=tag-099", calls[1][0])
        self.assertEqual([30, 30], [call[1] for call in calls])

    def test_rejects_a_pagination_loop(self):
        response = FakeResponse({"tags": ["tag-000"]}, '</v2/icedream/strata/tags/list>; rel="next"')
        opener = mock.Mock(return_value=response)
        with self.assertRaisesRegex(RuntimeError, "pagination loop"):
            ghcr_tags.fetch_tags("ghcr.io", "icedream/strata", "secret", opener=opener)

    def test_rejects_pagination_to_another_host(self):
        response = FakeResponse({"tags": []}, '<https://example.com/v2/icedream/strata/tags/list?last=tag-099>; rel="next"')
        opener = mock.Mock(return_value=response)
        with self.assertRaisesRegex(RuntimeError, "pagination host changed"):
            ghcr_tags.fetch_tags("ghcr.io", "icedream/strata", "secret", opener=opener)
        self.assertEqual(1, opener.call_count)

    def test_rejects_an_invalid_payload(self):
        opener = mock.Mock(return_value=FakeResponse({"tags": "not-a-list"}))
        with self.assertRaisesRegex(RuntimeError, "invalid tags response"):
            ghcr_tags.fetch_tags("ghcr.io", "icedream/strata", "secret", opener=opener)

    def test_enforces_the_page_limit(self):
        response = FakeResponse({"tags": []}, '</v2/icedream/strata/tags/list?page=2>; rel="next"')
        opener = mock.Mock(return_value=response)
        with self.assertRaisesRegex(RuntimeError, "too many tag pages"):
            ghcr_tags.fetch_tags("ghcr.io", "icedream/strata", "secret", opener=opener, max_pages=1)


class WorkflowTests(unittest.TestCase):
    def test_workflow_uses_the_paginated_helper(self):
        workflow = (Path(__file__).parents[1] / ".github/workflows/build.yml").read_text()
        self.assertIn("python3 ./scripts/ghcr_tags.py", workflow)
        self.assertNotIn('tags=$(curl -sS -H "Authorization: Bearer $tok"', workflow)


if __name__ == "__main__":
    unittest.main()
