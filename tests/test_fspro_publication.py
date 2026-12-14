"""CLI regressions for sample identity and honest project publication."""

import hashlib
import subprocess
import sys
import tempfile
import unittest
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

import rebank as U
from tests.test_bank_and_fspro import _build_fev_bank, _build_strings_bank, _evtb, _g


def tone(path, level):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(22050)
        wf.writeframes(int(level).to_bytes(2, 'little') * 128)


class ProjectPublication(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bank = self.root / 'test.bank'
        self.names = self.root / 'masterbank.strings.bank'
        self.output = self.root / 'out'
        self.fsb0, self.fsb1 = self.root / 'fsb0', self.root / 'fsb1'
        self.test_event = 'event:/fixture/ambience & music'
        self.bank.write_bytes(
            _build_fev_bank(events=[_evtb(_g(1), _g(2), _g(3))],
                            waits=[(_g(4), _g(5), _g(2)), (_g(6), _g(7), _g(2))],
                            wavs=[(_g(5), 0), (_g(7), 0)]))
        self.names.write_bytes(_build_strings_bank([(_g(1), self.test_event)]))

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', U.__file__, str(self.bank), '--out', str(self.output), *map(str, args)],
                              capture_output=True, text=True, check=False)

    def files(self):
        return {str(p.relative_to(self.output)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.output.rglob('*') if p.is_file()}

    def add_audio(self):
        tone(self.fsb0 / 'sound_0.wav', 1)
        tone(self.fsb1 / 'sound_0.wav', 2)

    def test_same_event_same_index_keeps_two_distinct_wavs_and_xml(self):
        self.add_audio()
        run = self.cli('--fspro', '--apply', '--rename-dir', self.fsb0, '--rename-dir', self.fsb1)
        self.assertEqual(run.returncode, 0, run.stderr)
        project = self.output / 'fspro'
        audio = sorted(project.glob('Assets/**/*.wav'))
        files = [self.fsb0 / 'sound_0.wav', self.fsb1 / 'sound_0.wav']
        self.assertEqual(len(audio), 2)
        self.assertEqual([p.read_bytes() for p in audio], [p.read_bytes() for p in files])
        copied = sorted((self.output / 'fixture').glob('*.wav'))
        self.assertEqual([p.read_bytes() for p in copied], [p.read_bytes() for p in files])
        ids = {}
        for file in project.glob('Metadata/AudioFile/*.xml'):
            obj = ET.parse(file).find('./object')
            ids[obj.get('id')] = obj.findtext("./property[@name='assetPath']/value")
        uses = [d.text for f in project.glob('Metadata/Event/*.xml')
                for d in ET.parse(f).findall("./object[@class='SingleSound']/relationship[@name='audioFile']/destination")]
        self.assertEqual(len(uses), 2)
        self.assertEqual(set(uses), ids.keys())
        self.assertEqual(set(ids.values()), {p.relative_to(project / 'Assets').as_posix() for p in audio})

    def test_absence_of_strings_is_not_success_and_no_output_is_published(self):
        self.names.rename(self.root / 'unused.bank')
        self.add_audio()
        run = self.cli('--fspro', '--rename-dir', self.fsb0, '--rename-dir', self.fsb1)
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn('no path in strings bank', run.stderr)
        self.assertFalse(self.output.exists())

    def test_no_audio_fails_even_with_partial_opt_in(self):
        for flags in ([], ['--allow-partial-fspro']):
            run = self.cli('--fspro', *flags)
            self.assertEqual(run.returncode, 1)
            self.assertIn('no events with recoverable audio', run.stderr)
            self.assertFalse(self.output.exists())

    def test_missing_sample_is_partial_only_by_explicit_opt_in(self):
        tone(self.fsb0 / 'sound_0.wav', 11)
        run = self.cli('--fspro', '--rename-dir', self.fsb0)
        self.assertEqual(run.returncode, 1)
        self.assertFalse(self.output.exists())
        run = self.cli('--fspro', '--allow-partial-fspro', '--rename-dir', self.fsb0)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('partial fspro', run.stderr)
        self.assertIn('missing audio 000_input_fsb001.wav',
                      (self.output / 'fspro' / 'REBANK-PARTIAL.txt').read_text())
        self.assertEqual(len(list(self.output.glob('fspro/Assets/**/*.wav'))), 1)

    def test_second_export_does_not_change_any_existing_output(self):
        self.add_audio()
        args = ('--fspro', '--apply', '--rename-dir', self.fsb0, '--rename-dir', self.fsb1)
        self.assertEqual(self.cli(*args).returncode, 0)
        (self.output / 'fspro' / 'user-edit').write_text('keep original')
        before = self.files()
        tone(self.fsb0 / 'sound_0.wav', 22)
        run = self.cli(*args)
        self.assertEqual(run.returncode, 1)
        self.assertIn('project destination already exists', run.stderr)
        self.assertEqual(self.files(), before)

    def test_failure_after_writing_staged_xml_does_not_publish_project_or_reports(self):
        self.add_audio()
        (self.fsb1 / 'sound_0.wav').write_bytes(b'RIFFthis is not PCM')
        run = self.cli('--fspro', '--rename-dir', self.fsb0, '--rename-dir', self.fsb1)
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn('not a supported PCM WAV', run.stderr)
        self.assertEqual(self.files(), {})
        self.assertEqual(list(self.output.iterdir()), [])

    def test_reference_backfill_keeps_sources_and_multiple_fsbs_separate(self):
        self.add_audio()
        source = self.root / 'reference'
        source.mkdir()
        gw0, gw1 = source / 'unpacked0', source / 'unpacked1'
        tone(gw0 / 'sound_0.wav', 33)
        tone(gw1 / 'sound_0.wav', 44)
        (source / self.bank.name).write_bytes(
            _build_fev_bank(events=[_evtb(_g(8), _g(9), _g(10))],
                            waits=[(_g(11), _g(12), _g(9)), (_g(13), _g(14), _g(9))],
                            wavs=[(_g(12), 0), (_g(14), 0)]))
        (source / self.names.name).write_bytes(_build_strings_bank([(_g(8), 'event:/fixture/reference')]))
        run = self.cli('--fspro', '--game', source, '--rename-dir', self.fsb0, '--rename-dir', self.fsb1,
                       '--game-wav', gw0, '--game-wav', gw1)
        self.assertEqual(run.returncode, 0, run.stderr)
        found = {f.name: f.read_bytes() for f in self.output.glob('fspro/Assets/**/*.wav')}
        self.assertEqual(found, {'000_input_fsb000.wav': (self.fsb0 / 'sound_0.wav').read_bytes(),
                                 '000_input_fsb001.wav': (self.fsb1 / 'sound_0.wav').read_bytes(),
                                 '000_reference_fsb000.wav': (gw0 / 'sound_0.wav').read_bytes(),
                                 '000_reference_fsb001.wav': (gw1 / 'sound_0.wav').read_bytes()})
