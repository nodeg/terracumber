"""Follow the lifecycle of the resources in the output of terraform or opentofu

The output of a `terraform apply` is read line by line. For each resource, the line saying that the
operation starts ("<address>: Creating...") and the one saying that it is done
("<address>: Creation complete after 44s [id=...]") are recorded with the time at which terracumber
received them. This gives:

- an optional file with one JSON object per event, with exact timestamps (the timestamps added by
  a CI to the console are the ones of the moment the line reaches it, which can be much later when
  something in between buffers the output)
- a short summary of the apply: slowest resources, how long the parallelism limit was reached, and
  the longest time without any output
"""
import re
import time
from collections import Counter
from datetime import datetime, timezone
from json import dumps

ANSI_RE = re.compile(r'\x1b\[[0-9;]*m')
# The address of a resource: no space, except inside the key of an instance (volumes["a name"]). An index is a number
# or a quoted key, never both: with alternatives that overlap, the time to reject a line grows exponentially with the
# number of indices. The lines of the provisioners ("<address> (remote-exec): ...") have another annotation, so they
# are not matched.
ADDRESS = r'(?:[^\s\[]|\[(?:[0-9]+|"(?:[^"\\]|\\.)*")\])+'
# A replacement with create_before_destroy destroys the old object after the new one exists, at the same address:
# "<address> (deposed object 1a2b3c4d): Destroying... [id=...]". It is part of the name, so that it is not taken for
# the new object.
RESOURCE = r'(?P<resource>' + ADDRESS + r'(?: \(deposed object [0-9a-zA-Z]+\))?)'
# Terraform adds the id to the start of what changes or removes an existing resource: "Modifying... [id=abc]", or its
# name or the tag Name when there is no id: [name=abc], [tags.Name=abc]. The value can have brackets of its own: the
# suffix goes to the last bracket of the line
START_RE = re.compile('^' + RESOURCE + r': (?P<action>Creating|Destroying|Modifying)\.\.\.(?: \[[\w.]+=.*\])?$')
COMPLETE_RE = re.compile('^' + RESOURCE + r': (?P<action>Creation|Destruction|Modifications) '
                         r'complete after (?P<duration>\S+)')
DURATION_PART_RE = re.compile(r'(\d+(?:\.\d+)?)(ms|h|m|s)')
UNIT_SECONDS = {'h': 3600.0, 'm': 60.0, 's': 1.0, 'ms': 0.001}
# Name of the operation, as used in the summary
OPERATIONS = {'Creation': 'created', 'Destruction': 'destroyed', 'Modifications': 'modified'}


def parse_duration(text):
    """Convert a duration printed by terraform ("1h2m3s", "5m37s", "44s", "120ms") to seconds"""
    total = 0.0
    for value, unit in DURATION_PART_RE.findall(text):
        total += float(value) * UNIT_SECONDS[unit]
    return total


def format_duration(seconds):
    """Format a number of seconds like terraform does: "5m37s", "44s" """
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return '%dh%dm%ds' % (hours, minutes, secs)
    if minutes:
        return '%dm%ds' % (minutes, secs)
    return '%ds' % secs


class Timeline:
    """Record the lifecycle of the resources from the lines of the output of terraform

    Keyword arguments:
    parallelism - The limit of parallel operations given to terraform, to tell how long it was reached
                  (None if unknown)
    timings_file - Path to a file where one JSON object per event is appended (None to avoid it)
    clock - Function returning the current time in seconds since the epoch, to be replaced in tests
    """

    def __init__(self, parallelism=None, timings_file=None, clock=time.time):
        self.parallelism = parallelism
        self.timings_file = timings_file
        self.clock = clock
        self.in_flight = set()
        self.seconds_by_in_flight = Counter()
        self.max_in_flight = 0
        self.completed = []  # (resource, operation, seconds as reported by terraform)
        self.longest_silence = (0.0, '')
        self.first_time = None
        self.last_time = None
        self.last_line = ''
        self._out = open(timings_file, 'a') if timings_file else None

    def feed(self, line):
        """Process one line of the output, at the moment it is received"""
        now = self.clock()
        text = ANSI_RE.sub('', line).rstrip('\r\n')
        if self.last_time is None:
            self.first_time = now
        else:
            elapsed = now - self.last_time
            self.seconds_by_in_flight[len(self.in_flight)] += elapsed
            if elapsed > self.longest_silence[0]:
                self.longest_silence = (elapsed, self.last_line)
        self.last_time = now
        self.last_line = text[:100]

        started = START_RE.match(text)
        if started:
            self.in_flight.add(started.group('resource'))
            self.max_in_flight = max(self.max_in_flight, len(self.in_flight))
            self._record(now, 'start', started.group('resource'), started.group('action'))
            return
        done = COMPLETE_RE.match(text)
        if done:
            resource = done.group('resource')
            seconds = parse_duration(done.group('duration'))
            self.in_flight.discard(resource)
            self.completed.append((resource, OPERATIONS[done.group('action')], seconds))
            self._record(now, 'complete', resource, done.group('action'), seconds)

    def _record(self, now, event, resource, action, seconds=None):
        if not self._out:
            return
        entry = {
            'ts': datetime.fromtimestamp(now, timezone.utc).isoformat(timespec='milliseconds'),
            'event': event,
            'resource': resource,
            'action': action,
            'in_flight': len(self.in_flight),
        }
        if seconds is not None:
            entry['seconds'] = seconds
        self._out.write(dumps(entry) + '\n')
        self._out.flush()

    def close(self):
        """Close the timings file"""
        if self._out:
            self._out.close()
            self._out = None

    def summary(self, top=10):
        """Return the lines of the summary of the apply"""
        unfinished = sorted(self.in_flight)
        if not self.completed and not unfinished:
            return []
        counts = Counter(operation for _, operation, _ in self.completed)
        total = self.last_time - self.first_time
        lines = ['Apply summary (terracumber):']
        if counts:
            lines.append('  Resources: ' +
                         ', '.join('%d %s' % (counts[o], o) for o in OPERATIONS.values() if counts[o]))
        lines.append('  Time from the first to the last line of the output: %s' % format_duration(total))
        if total > 0:
            at_most = 'at most %d' % self.max_in_flight
            if self.parallelism and unfinished:
                # Terraform prints no end for what failed: it stays in flight until the last line, so the time
                # spent at the limit would be too long
                lines.append('  Operations in flight: %s; %d did not finish, so the time at the limit of %d is not '
                             'given' % (at_most, len(unfinished), self.parallelism))
            elif self.parallelism:
                limit = sum(s for n, s in self.seconds_by_in_flight.items() if n >= self.parallelism)
                lines.append('  Operations in flight: %s, the limit of %d was reached %d%% of the time'
                             % (at_most, self.parallelism, round(100 * limit / total)))
            else:
                lines.append('  Operations in flight: ' + at_most)
        if self.completed:
            lines.append('  Slowest resources (time reported by terraform):')
            for resource, operation, seconds in sorted(self.completed, key=lambda c: -c[2])[:top]:
                lines.append('    %8s  %-9s %s' % (format_duration(seconds), operation, resource))
        if unfinished:
            lines.append('  Started and never finished (the apply failed or was interrupted):')
            lines.extend('    ' + resource for resource in unfinished[:top])
            if len(unfinished) > top:
                lines.append('    ... and %d more' % (len(unfinished) - top))
        silence, after = self.longest_silence
        if silence >= 1:
            lines.append('  Longest time without output: %s, after: %s' % (format_duration(silence), after))
        return lines
