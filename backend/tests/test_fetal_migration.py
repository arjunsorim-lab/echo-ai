import concurrent.futures
import os
import sqlite3
import tempfile
import unittest

from main import SQLiteConn
from fetal_ai.routes import init_tables


class MigrationTests(unittest.TestCase):
    def test_concurrent_requests_migrate_existing_schema_once(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'test.db')
            with sqlite3.connect(path) as connection:
                connection.execute('CREATE TABLE fetal_ai_analysis (media_id INTEGER PRIMARY KEY, manual_view TEXT, quality_json TEXT, metadata_json TEXT, updated_at TEXT)')
                connection.execute("INSERT INTO fetal_ai_analysis (media_id, manual_view) VALUES (1, 'Four-chamber view')")

            def migrate(_):
                connection = SQLiteConn(path)
                try:
                    init_tables(connection)
                    return connection.execute('SELECT manual_view FROM fetal_ai_analysis WHERE media_id=1').fetchone()[0]
                finally:
                    connection.close()

            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                self.assertEqual(list(pool.map(migrate, range(16))), ['Four-chamber view'] * 16)
            with sqlite3.connect(path) as connection:
                columns = [row[1] for row in connection.execute('PRAGMA table_info(fetal_ai_analysis)')]
                self.assertEqual(columns.count('montage_json'), 1)
