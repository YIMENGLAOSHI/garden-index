import json
import os
import tempfile
import unittest
from unittest import mock

import build_index


class BuildIndexTests(unittest.TestCase):
    def test_main_passes_inferred_owner_to_fetch_and_render(self):
        with tempfile.TemporaryDirectory() as out:
            rows = [{"repo": "inferred-owner/example", "code": "生态",
                     "series": "生态", "description": "", "title": "",
                     "ci": "unknown", "pushed_at": "", "patent": "-",
                     "missing_data": []}]
            with mock.patch("sys.argv", ["build_index.py", "--out", out]), \
                    mock.patch.object(build_index, "detect_owner",
                                      return_value="inferred-owner"), \
                    mock.patch.object(build_index, "fetch_rows", return_value=rows) as fetch, \
                    mock.patch.object(build_index, "render", return_value="rendered") as render:
                build_index.main()

            fetch.assert_called_once_with("inferred-owner", "")
            render.assert_called_once_with(rows, "inferred-owner")
            with open(os.path.join(out, "index.json"), encoding="utf-8") as f:
                snapshot = json.load(f)
            metadata = snapshot["metadata"]
            self.assertEqual(metadata["owner"], "inferred-owner")
            self.assertEqual(metadata["repo_count"], 1)
            self.assertEqual(metadata["rows_sha256"], build_index.rows_hash(rows))
            self.assertIsNotNone(metadata["generated_at"])

    def test_topic_failure_stops_instead_of_excluding_repository(self):
        listed_repo = {"name": "collaboration", "description": ""}
        url = "%s/repos/owner/collaboration/topics" % build_index.API
        for response in (None, RuntimeError("mock offline")):
            with self.subTest(response=response):
                def mocked_get(requested_url, token=None):
                    if "/users/owner/repos?" in requested_url:
                        return [listed_repo]
                    if requested_url == url:
                        if isinstance(response, Exception):
                            raise response
                        return response
                    self.fail("unexpected API request: %s" % requested_url)

                with mock.patch.object(build_index, "_get", side_effect=mocked_get):
                    with self.assertRaises(SystemExit) as raised:
                        build_index.fetch_rows("owner", "")
                self.assertIn("collaboration", str(raised.exception))
                self.assertIn("未写入索引快照", str(raised.exception))

    def test_missing_repository_page_is_reported(self):
        def mocked_get(url, token=None):
            if url.endswith("page=1"):
                return [{"name": "repo-%d" % i} for i in range(100)]
            return None

        with mock.patch.object(build_index, "_get", side_effect=mocked_get):
            with self.assertRaisesRegex(SystemExit, "仓库列表第 2 页返回缺失"):
                build_index.fetch_rows("owner", "")

    def test_missing_optional_api_data_is_listed_on_the_row(self):
        repo = {"name": "garden-demo", "description": "", "default_branch": "main"}

        def mocked_get(url, token=None):
            if "/users/owner/repos?" in url:
                return [repo]
            return None

        with mock.patch.object(build_index, "_get", side_effect=mocked_get), \
                mock.patch.dict(build_index.NAMED_GROUPS, {}, clear=True):
            rows = build_index.fetch_rows("owner", "")

        self.assertEqual(rows[0]["missing_data"],
                         ["default_branch_ref", "patent_documents"])
        self.assertIn("garden-demo", build_index.summary(rows))

    def test_offline_check_validates_snapshot_hash(self):
        rows = [{"repo": "owner/example", "series": "生态", "code": "生态",
                 "title": "Example", "ci": "unknown", "pushed_at": "",
                 "patent": "-", "description": "", "missing_data": []}]
        with tempfile.TemporaryDirectory() as out:
            with open(os.path.join(out, "index.json"), "w", encoding="utf-8") as f:
                json.dump({"metadata": build_index.snapshot_metadata(rows, "owner"),
                           "repos": rows}, f, ensure_ascii=False)
            with open(os.path.join(out, "INDEX.md"), "w", encoding="utf-8") as f:
                f.write(build_index.render(rows, "owner"))

            build_index.offline_check(out, "owner")

            rows[0]["title"] = "Tampered"
            with open(os.path.join(out, "index.json"), "w", encoding="utf-8") as f:
                json.dump({"metadata": build_index.snapshot_metadata(
                    [{"repo": "owner/example", "series": "生态", "code": "生态",
                     "title": "Example", "ci": "unknown", "pushed_at": "",
                     "patent": "-", "description": "", "missing_data": []}], "owner"),
                           "repos": rows}, f, ensure_ascii=False)
            with self.assertRaisesRegex(SystemExit, "SHA-256"):
                build_index.offline_check(out, "owner")


if __name__ == "__main__":
    unittest.main()
