import csv
import os
import tempfile
import unittest

import storage


class TestAttendanceStorage(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = storage.AttendanceStore(self.tmpdir.name)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_initializes_default_active_event_and_csv(self):
        events = self.store.list_events()
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["is_active"])
        csv_path = self.store.get_event_csv_path(events[0]["id"])
        self.assertTrue(os.path.exists(csv_path))
        with open(csv_path, encoding="utf-8") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows, [["Student ID", "Student Name", "Course", "Time In", "Time Out"]])

    def test_create_and_activate_events_isolates_checkins_and_csvs(self):
        ev1 = self.store.create_event("CS Week Day 1", created_at="2026-11-29 08:00:00", activate=True)
        r1 = self.store.checkin("22000863800", "Jay-r P. Baldevieso", "BS IN COMPUTER SCIENCE", "2026-11-29 08:15:00")
        self.assertEqual(r1["status"], "checked_in")
        self.assertEqual(r1["event_id"], ev1["id"])

        r1_dup = self.store.checkin("22000863800", "Jay-r P. Baldevieso", "BS IN COMPUTER SCIENCE", "2026-11-29 08:16:00")
        self.assertEqual(r1_dup["status"], "already_checked_in")

        ev2 = self.store.create_event("CS Week Day 2", created_at="2026-11-30 08:00:00", activate=True)
        r2 = self.store.checkin("22000863800", "Jay-r P. Baldevieso", "BS IN COMPUTER SCIENCE", "2026-11-30 08:10:00")
        self.assertEqual(r2["status"], "checked_in")
        self.assertEqual(r2["event_id"], ev2["id"])

        with open(self.store.get_event_csv_path(ev1["id"]), encoding="utf-8") as f:
            ev1_rows = list(csv.reader(f))
        with open(self.store.get_event_csv_path(ev2["id"]), encoding="utf-8") as f:
            ev2_rows = list(csv.reader(f))

        self.assertEqual(len(ev1_rows), 2)
        self.assertEqual(len(ev2_rows), 2)
        self.assertEqual(ev1_rows[1], ["22000863800", "Jay-r P. Baldevieso", "BS IN COMPUTER SCIENCE", "2026-11-29 08:15:00", ""])

    def test_surname_search_and_timeout_updates_csv_in_place(self):
        ev = self.store.create_event("Assembly", created_at="2026-11-29 09:00:00", activate=True)
        self.store.checkin("22000863800", "Jay-r P. Baldevieso", "BS IN COMPUTER SCIENCE", "2026-11-29 09:05:00")
        self.store.checkin("22000111222", "Maria Clara Santos", "BSIT", "2026-11-29 09:06:00")

        matches = self.store.search_attendance(ev["id"], "baldev")
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["student_id"], "22000863800")

        out1 = self.store.record_timeout(ev["id"], "22000863800", "2026-11-29 17:00:00")
        self.assertEqual(out1["status"], "timed_out")
        self.assertEqual(out1["time_out"], "2026-11-29 17:00:00")

        out2 = self.store.record_timeout(ev["id"], "22000863800", "2026-11-29 17:05:00")
        self.assertEqual(out2["status"], "already_timed_out")
        self.assertEqual(out2["time_out"], "2026-11-29 17:00:00")

        with open(self.store.get_event_csv_path(ev["id"]), encoding="utf-8") as f:
            rows = list(csv.reader(f))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1][4], "2026-11-29 17:00:00")
        self.assertEqual(rows[2][4], "")

    def test_pending_sync_and_mark_synced_per_event(self):
        ev1 = self.store.create_event("Event A", created_at="2026-11-29 08:00:00", activate=True)
        self.store.checkin("1001", "Alice Doe", "BSCS", "2026-11-29 08:01:00")
        ev2 = self.store.create_event("Event B", created_at="2026-11-29 09:00:00", activate=True)
        self.store.checkin("1001", "Alice Doe", "BSCS", "2026-11-29 09:01:00")

        pending = self.store.get_pending_sync()
        self.assertEqual(len(pending), 2)

        updated = self.store.mark_synced([{"event_id": ev1["id"], "student_id": "1001"}])
        self.assertEqual(updated, 1)

        remaining = self.store.get_pending_sync()
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["event_id"], ev2["id"])

    def test_scan_action_modes_in_and_out(self):
        ev = self.store.create_event("Kiosk Event", created_at="2026-11-29 08:00:00", activate=True)

        # Time-Out before Time-In returns not_checked_in cleanly
        not_in = self.store.scan_action("22000863800", "Jay-r P. Baldevieso", "BSCS", mode="out", timestamp="2026-11-29 08:05:00")
        self.assertEqual(not_in["status"], "not_checked_in")
        self.assertEqual(not_in["event_id"], ev["id"])

        # Mode "in" checks in
        checked_in = self.store.scan_action("22000863800", "Jay-r P. Baldevieso", "BSCS", mode="in", timestamp="2026-11-29 08:10:00")
        self.assertEqual(checked_in["status"], "checked_in")

        # Mode "out" times out and updates CSV
        timed_out = self.store.scan_action("22000863800", "Jay-r P. Baldevieso", "BSCS", mode="out", timestamp="2026-11-29 17:00:00")
        self.assertEqual(timed_out["status"], "timed_out")
        self.assertEqual(timed_out["time_out"], "2026-11-29 17:00:00")

        # Repeat mode "out" returns already_timed_out
        dup_out = self.store.scan_action("22000863800", "Jay-r P. Baldevieso", "BSCS", mode="out", timestamp="2026-11-29 17:05:00")
        self.assertEqual(dup_out["status"], "already_timed_out")
        self.assertEqual(dup_out["time_out"], "2026-11-29 17:00:00")


if __name__ == "__main__":
    unittest.main()
