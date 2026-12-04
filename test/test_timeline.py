import json
import os
import tempfile
import time
import unittest

from terracumber.timeline import COMPLETE_RE, START_RE, Timeline, format_duration, parse_duration


class FakeClock:
    """A clock that returns the given times, one per call"""
    def __init__(self, *times):
        self.times = list(times)

    def __call__(self):
        return self.times.pop(0)


R1 = 'module.a.libvirt_domain.domain[0]'
R2 = 'module.b.terraform_data.provisioning[0]'
R3 = 'module.c.libvirt_volume.main_disk[0]'


class TestDurations(unittest.TestCase):
    def test_parse_duration(self):
        self.assertEqual(parse_duration('44s'), 44)
        self.assertEqual(parse_duration('5m37s'), 337)
        self.assertEqual(parse_duration('6m0s'), 360)
        self.assertEqual(parse_duration('1h2m3s'), 3723)
        self.assertEqual(parse_duration('120ms'), 0.12)
        self.assertEqual(parse_duration('0s'), 0)

    def test_format_duration(self):
        self.assertEqual(format_duration(44), '44s')
        self.assertEqual(format_duration(337), '5m37s')
        self.assertEqual(format_duration(3723), '1h2m3s')
        self.assertEqual(format_duration(0.4), '0s')


class TestTimeline(unittest.TestCase):
    def feed_all(self, timeline, lines):
        for line in lines:
            timeline.feed(line + '\n')

    def test_events_are_recorded_with_the_time_of_reception(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'timings.jsonl')
            # 1 and 11 January 2026 at 00:00:00 UTC
            timeline = Timeline(timings_file=path, clock=FakeClock(1767225600.0, 1767225600.5, 1767225645.25))
            self.feed_all(timeline, [R1 + ': Creating...', 'some other line',
                                     R1 + ': Creation complete after 44s [id=abc]'])
            timeline.close()
            with open(path) as f:
                events = [json.loads(line) for line in f]
        self.assertEqual(events, [
            {'ts': '2026-01-01T00:00:00.000+00:00', 'event': 'start', 'resource': R1, 'action': 'Creating',
             'in_flight': 1},
            {'ts': '2026-01-01T00:00:45.250+00:00', 'event': 'complete', 'resource': R1, 'action': 'Creation',
             'in_flight': 0, 'seconds': 44.0},
        ])

    def test_lines_that_are_not_events_are_ignored(self):
        timeline = Timeline(clock=FakeClock(0, 1, 2, 3, 4))
        self.feed_all(timeline, [
            R1 + ': Still creating... [10s elapsed]',
            R2 + ' (remote-exec): Creating...',
            R3 + ': Refreshing state... [id=1]',
            'Plan: 3 to add, 0 to change, 0 to destroy.',
            'Apply complete! Resources: 3 added, 0 changed, 0 destroyed.'])
        self.assertEqual(timeline.completed, [])
        self.assertEqual(timeline.summary(), [])

    def test_starts_with_the_id_of_what_exists_are_recorded(self):
        # Terraform prints the id when it modifies or destroys what exists, not when it creates
        timeline = Timeline(clock=FakeClock(0, 1, 2, 3, 4, 5))
        self.feed_all(timeline, [
            R1 + ': Modifying... [id=abc-123]',
            R2 + ': Destroying... [id=def]',
            R3 + ': Creating...',
            R1 + ': Modifications complete after 4s [id=abc-123]',
            R2 + ': Destruction complete after 3s',
            R3 + ': Creation complete after 2s [id=x]'])
        self.assertEqual(timeline.completed, [(R1, 'modified', 4.0), (R2, 'destroyed', 3.0), (R3, 'created', 2.0)])
        self.assertEqual(timeline.max_in_flight, 3)
        self.assertEqual(timeline.in_flight, set())

    def test_the_start_has_the_id_the_name_or_the_tag_name_of_the_object(self):
        # PreApply prints the id, or else the name, or else the tag Name: [id=...], [name=...], [tags.Name=...]
        timeline = Timeline(clock=FakeClock(*range(8)))
        self.feed_all(timeline, [
            R1 + ': Modifying... [name=web-1]',
            R2 + ': Destroying... [tags.Name=db server]',
            R3 + ': Modifying... [id=abc]',
            R1 + ': Modifications complete after 4s [id=abc]',
            R2 + ': Destruction complete after 3s',
            R3 + ': Modifications complete after 2s [id=abc]'])
        self.assertEqual(timeline.completed, [(R1, 'modified', 4.0), (R2, 'destroyed', 3.0), (R3, 'modified', 2.0)])
        self.assertEqual(timeline.max_in_flight, 3)
        self.assertEqual(timeline.in_flight, set())
        # Not a start: the provisioners, and a key that is not made of letters, digits and dots
        timeline = Timeline(clock=FakeClock(0, 1))
        self.feed_all(timeline, [R1 + ' (remote-exec): Modifying... [name=x]', R1 + ': Modifying... [not a key]'])
        self.assertEqual(timeline.in_flight, set())

    def test_the_value_of_the_start_can_have_brackets_of_its_own(self):
        timeline = Timeline(clock=FakeClock(*range(10)))
        self.feed_all(timeline, [
            R1 + ': Modifying... [id=role[1]]',
            R2 + ': Destroying... [id=["a","b"]]',
            R3 + ': Modifying... [name=a]b]',
            R1 + ': Modifications complete after 4s [id=role[1]]',
            R2 + ': Destruction complete after 3s',
            R3 + ': Modifications complete after 2s [id=x]'])
        self.assertEqual(timeline.completed, [(R1, 'modified', 4.0), (R2, 'destroyed', 3.0), (R3, 'modified', 2.0)])
        self.assertEqual(timeline.max_in_flight, 3)
        # Still not starts: text after the last bracket, and the lines of the provisioners
        timeline = Timeline(clock=FakeClock(0, 1))
        self.feed_all(timeline, [R1 + ': Modifying... [id=x] and more', R1 + ' (remote-exec): Modifying... [id=x[1]]'])
        self.assertEqual(timeline.in_flight, set())

    def test_after_a_failure_what_never_finished_is_told_and_the_limit_is_not_given(self):
        timeline = Timeline(parallelism=2, clock=FakeClock(0, 0, 10, 20, 30))
        self.feed_all(timeline, [R1 + ': Creating...', R2 + ': Creating...',
                                 R1 + ': Creation complete after 10s [id=1]',
                                 'Error: creating ' + R2, 'Apply failed'])
        text = '\n'.join(timeline.summary())
        # R2 stayed in flight until the last line: the time at the limit would be 20 s of 30, it is not a fact
        self.assertNotIn('was reached', text)
        self.assertIn('at most 2; 1 did not finish, so the time at the limit of 2 is not given', text)
        self.assertIn('Started and never finished (the apply failed or was interrupted):\n    ' + R2, text)
        self.assertIn('Resources: 1 created', text)
        # The limit is given when everything finished
        done = Timeline(parallelism=2, clock=FakeClock(0, 0, 10, 20))
        self.feed_all(done, [R1 + ': Creating...', R2 + ': Creating...', R1 + ': Creation complete after 10s [id=1]',
                             R2 + ': Creation complete after 20s [id=2]'])
        self.assertIn('the limit of 2 was reached', '\n'.join(done.summary()))
        self.assertNotIn('never finished', '\n'.join(done.summary()))

    def test_a_failure_before_anything_finished_still_has_a_summary(self):
        timeline = Timeline(parallelism=4, clock=FakeClock(0, 5))
        self.feed_all(timeline, [R1 + ': Creating...', 'Error: creating ' + R1])
        lines = timeline.summary()
        self.assertEqual(lines[0], 'Apply summary (terracumber):')
        self.assertNotIn('Resources:', '\n'.join(lines))
        self.assertIn('    ' + R1, lines)
        self.assertEqual(Timeline(clock=FakeClock(0)).summary(), [])

    def test_unfinished_operations_are_cut_at_the_top(self):
        timeline = Timeline(clock=FakeClock(*range(30)))
        resources = ['module.m.libvirt_volume.v%02d[0]' % i for i in range(14)]
        self.feed_all(timeline, [r + ': Creating...' for r in resources])
        text = '\n'.join(timeline.summary(top=10))
        self.assertEqual(sum(1 for line in text.splitlines() if line.startswith('    module.m.libvirt_volume.v')), 10)
        self.assertIn('... and 4 more', text)

    def test_resources_with_a_space_in_the_key_of_the_instance(self):
        spaced = 'module.a.terraform_data.example["web server"]'
        colon = 'module.a.libvirt_volume.volumes["a: b"]'
        quote = 'module.a.libvirt_volume.volumes["say \\"hi\\" ]"]'
        timeline = Timeline(clock=FakeClock(0, 1, 2, 3, 4, 5, 6))
        self.feed_all(timeline, [spaced + ': Creating...', colon + ': Creating...', quote + ': Creating...',
                                 spaced + ': Creation complete after 1s [id=1]',
                                 colon + ': Creation complete after 2s [id=2]',
                                 quote + ': Creation complete after 3s [id=3]',
                                 spaced + ' (local-exec): Creation complete after 9s'])  # a provisioner, not a resource
        self.assertEqual(timeline.completed, [(spaced, 'created', 1.0), (colon, 'created', 2.0),
                                              (quote, 'created', 3.0)])
        self.assertEqual(timeline.max_in_flight, 3)

    def test_replacement_with_create_before_destroy(self):
        # The new object is created first, then the old one, a deposed object at the same address, is destroyed
        deposed = R1 + ' (deposed object 12345678)'
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'timings.jsonl')
            timeline = Timeline(parallelism=2, timings_file=path, clock=FakeClock(0, 10, 20, 30, 40, 50, 60, 70))
            self.feed_all(timeline, [
                R1 + ': Creating...',
                deposed + ': Destroying... [id=old-1]',  # at the same time as the new one: another object
                R1 + ': Creation complete after 10s [id=new-1]',
                deposed + ': Destruction complete after 5s',
                R2 + ' (remote-exec): Destroying...',  # a provisioner is not a resource
                R2 + ' (local-exec): Destruction complete after 1s'])
            timeline.close()
            with open(path) as f:
                events = [json.loads(line) for line in f]
        self.assertEqual([(e['event'], e['resource'], e['action'], e['in_flight']) for e in events],
                         [('start', R1, 'Creating', 1), ('start', deposed, 'Destroying', 2),
                          ('complete', R1, 'Creation', 1), ('complete', deposed, 'Destruction', 0)])
        self.assertEqual(timeline.max_in_flight, 2)
        self.assertEqual(timeline.completed, [(R1, 'created', 10.0), (deposed, 'destroyed', 5.0)])
        summary = '\n'.join(timeline.summary())
        self.assertIn('Resources: 1 created, 1 destroyed', summary)
        # Both objects were in flight from the 10th to the 20th second: 10 s of the 50 s
        self.assertIn('at most 2, the limit of 2 was reached 20% of the time', summary)

    def test_a_line_that_is_not_an_event_is_rejected_fast_whatever_its_address(self):
        # Every line goes through the patterns before it is forwarded: with overlapping alternatives for the index,
        # the time to reject a line grew exponentially with the number of quoted indices (several seconds for 22)
        address = '.'.join('module.m%d["k%d"]' % (i, i) for i in range(22)) + '.res'
        longest = 0.0
        for tail in (': Still creating... [10s elapsed]', ' (remote-exec): Creating...', ': Creating... extra', ''):
            begin = time.perf_counter()
            self.assertIsNone(START_RE.match(address + tail))
            self.assertIsNone(COMPLETE_RE.match(address + tail))
            longest = max(longest, time.perf_counter() - begin)
        self.assertLess(longest, 0.5)
        # And the address with all these indices is still the one of the resource
        self.assertEqual(START_RE.match(address + ': Creating...').group('resource'), address)

    def test_colors_do_not_hide_events(self):
        timeline = Timeline(clock=FakeClock(0, 1))
        self.feed_all(timeline, ['\x1b[1m' + R1 + ': Creating...\x1b[0m', R1 + ': Creation complete after 1s'])
        self.assertEqual(timeline.completed, [(R1, 'created', 1.0)])

    def test_summary(self):
        # R1 and R2 run together from 0 to 100 and 150, R3 alone from 100 to 105. Parallelism is 2.
        clock = FakeClock(0, 0, 100, 105, 105, 150)
        timeline = Timeline(parallelism=2, clock=clock)
        self.feed_all(timeline, [R1 + ': Creating...', R2 + ': Creating...', R1 + ': Creation complete after 1m40s',
                                 R3 + ': Creating...', R3 + ': Creation complete after 5s',
                                 R2 + ': Creation complete after 2m30s [id=1]'])
        lines = timeline.summary()
        self.assertEqual(lines[0], 'Apply summary (terracumber):')
        self.assertEqual(lines[1], '  Resources: 3 created')
        self.assertEqual(lines[2], '  Time from the first to the last line of the output: 2m30s')
        # 2 operations in flight from 0 to 100: 100 of 150 seconds
        self.assertEqual(lines[3], '  Operations in flight: at most 2, the limit of 2 was reached 67% of the time')
        self.assertEqual(lines[4], '  Slowest resources (time reported by terraform):')
        self.assertIn('2m30s  created   ' + R2, lines[5])
        self.assertIn('1m40s  created   ' + R1, lines[6])
        self.assertIn('5s  created   ' + R3, lines[7])
        self.assertEqual(lines[8], '  Longest time without output: 1m40s, after: ' + R2 + ': Creating...')

    def test_summary_counts_each_kind_of_operation(self):
        timeline = Timeline(clock=FakeClock(0, 1, 2))
        self.feed_all(timeline, [R1 + ': Destruction complete after 1s', R2 + ': Creation complete after 1s',
                                 R3 + ': Modifications complete after 1s'])
        self.assertEqual(timeline.summary()[1], '  Resources: 1 created, 1 destroyed, 1 modified')

    def test_summary_shows_only_the_slowest_ones(self):
        timeline = Timeline(clock=FakeClock(*range(13)))
        self.feed_all(timeline, ['module.r%d.x.y: Creation complete after %ds' % (i, i) for i in range(1, 13)])
        slowest = [line for line in timeline.summary() if line.startswith('    ')]
        self.assertEqual(len(slowest), 10)
        self.assertIn('module.r12.x.y', slowest[0])
        self.assertIn('module.r3.x.y', slowest[-1])


if __name__ == '__main__':
    unittest.main()
