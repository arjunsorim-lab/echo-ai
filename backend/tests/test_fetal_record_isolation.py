import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from fetal_ai.routes import record


class FetalRecordIsolationTests(unittest.TestCase):
    def database(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript(
            """
            CREATE TABLE visits (
                id INTEGER PRIMARY KEY,
                patient_id TEXT NOT NULL,
                scan_type TEXT,
                visit_type TEXT
            );
            CREATE TABLE media_records (
                id INTEGER PRIMARY KEY,
                patient_id TEXT NOT NULL,
                visit_id TEXT NOT NULL,
                url TEXT NOT NULL
            );
            INSERT INTO visits VALUES (10, 'patient-a', 'Fetal Echo', NULL);
            INSERT INTO visits VALUES (11, 'patient-a', 'Adult Echo', NULL);
            INSERT INTO media_records VALUES (1, 'patient-a', '10', '/uploads/a.png');
            INSERT INTO media_records VALUES (2, 'patient-b', '10', '/uploads/b.png');
            INSERT INTO media_records VALUES (3, 'patient-a', '11', '/uploads/c.png');
            INSERT INTO media_records VALUES (4, 'patient-a', '99', '/uploads/d.png');
            """
        )
        return connection

    def load_record(self, media_id):
        connection = self.database()
        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        with patch("main.get_db", return_value=connection), patch("main.UPLOADS_DIR", tempdir.name):
            return record(media_id)

    def test_returns_media_for_its_matching_fetal_echo_visit(self):
        connection, item, path = self.load_record(1)
        try:
            self.assertEqual(item["patient_id"], "patient-a")
            self.assertEqual(item["visit_id"], "10")
            self.assertEqual(Path(path).name, "a.png")
        finally:
            connection.close()

    def test_rejects_patient_visit_mismatch_non_fetal_and_missing_visit(self):
        for media_id in (2, 3, 4):
            with self.subTest(media_id=media_id), self.assertRaises(HTTPException) as raised:
                self.load_record(media_id)
            self.assertEqual(raised.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
