from terracumber import junit
from math import isclose
import os
import shutil
import tempfile
import unittest


class TestJunit(unittest.TestCase):
    def setUp(self):
        self.junit = junit.Junit('test/resources/junit/failures')

    def test_sort_test_files_by_mtime(self):
        # The modification times are not kept by git: set them, in an order that is neither the one of the names
        # nor the opposite one
        source = 'test/resources/junit/failures'
        names = sorted(os.listdir(source))
        self.assertGreater(len(names), 2)
        oldest_first = names[1::2] + names[::2]
        with tempfile.TemporaryDirectory() as folder:
            for age, name in enumerate(oldest_first):
                destination = os.path.join(folder, name)
                shutil.copy(os.path.join(source, name), destination)
                os.utime(destination, (1000 + age, 1000 + age))
            self.maxDiff = None
            self.assertListEqual(junit.Junit(folder).sort_test_files_by_mtime(),
                                 [os.path.join(folder, name) for name in oldest_first])

    def test_sort_test_files_by_mtime_without_folder(self):
        self.assertEqual(junit.Junit('test/resources/junit/does-not-exist').sort_test_files_by_mtime(), [])

    def test_there_are_no_totals_without_files(self):
        self.assertIsNone(junit.Junit('test/resources/junit/does-not-exist').get_totals())
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(junit.Junit(folder).get_totals())

    def test_get_totals(self):
        expected_totals = {'failures': 3, 'errors': 0, 'skipped': 0, 'passed': 63, 'tests': 66, 'time': 1334.586592}
        computed_totals = self.junit.get_totals()
        # avoid testing floats for equality
        self.assertTrue(isclose(expected_totals['time'], computed_totals['time']))
        del expected_totals['time']
        del computed_totals['time']
        self.assertDictEqual(computed_totals, expected_totals)

    def test_get_failures(self):
        failure_messages = [
            "failed Schedule some actions on the CentOS 7 traditional client",
            "failed Cleanup: bootstrap a CentOS minion after traditional client tests",
            "failed Cleanup: re-subscribe the new CentOS minion to a base channel"]
        self.assertListEqual(self.junit.get_failures(), failure_messages)
        self.assertListEqual(self.junit.get_failures(number=1), failure_messages[0:1])
        self.assertListEqual(self.junit.get_failures(number=0), [])


class TestJunitSaltShaker(unittest.TestCase):
    def setUp(self):
        self.junit = junit.Junit('test/resources/junit/salt-shaker/failures')

    def test_get_failures_saltshaker(self):
        failure_messages = [
            "test.test_junit.TestJunit::test_sort_test_files_by_mtime",
            "test.test_junit.TestJunitSaltShaker::test_get_failures",
        ]
        self.assertListEqual(self.junit.get_failures_saltshaker(), failure_messages)
        self.assertListEqual(self.junit.get_failures_saltshaker(number=1), failure_messages[0:1])
        self.assertListEqual(self.junit.get_failures_saltshaker(number=0), [])


if __name__ == '__main__':
    unittest.main()
