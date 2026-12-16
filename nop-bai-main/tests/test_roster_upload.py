import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server6


class RosterUploadTests(unittest.TestCase):
    def test_csv_roster_file_can_be_stored(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            stored = server6.store_roster_file(
                b"Name,Email\nStudent,student@example.com\n",
                "class-list.csv",
                Path(temporary_directory),
            )

        self.assertTrue(stored["stored_name"].endswith(".csv"))


if __name__ == "__main__":
    unittest.main()
