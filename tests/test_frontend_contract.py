import unittest
from pathlib import Path


class FrontendSelectionContractTests(unittest.TestCase):
    def test_newly_selected_job_is_assigned_before_active_job_guards_run(self):
        source = (Path(__file__).parents[1] / "app" / "static" / "app.js").read_text(
            encoding="utf-8"
        )
        start = source.index("async function selectJob")
        end = source.index("function isActiveSelection", start)
        select_job = source[start:end]

        self.assertIn("if (state.selectionVersion !== selection) return null;", select_job)
        self.assertLess(
            select_job.index("if (state.selectionVersion !== selection) return null;"),
            select_job.index("state.currentJob = job;"),
        )
        self.assertIn("await refreshCues(selectedJobId, selection);", select_job)


if __name__ == "__main__":
    unittest.main()
