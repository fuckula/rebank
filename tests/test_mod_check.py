"""Built-mod completeness checks with real parsing of synthetic bank descriptors."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import rebank as U
from tests.test_bank_and_fspro import _build_fev_bank, _build_strings_bank, _evtb, _g

BLK = '''maxChannels:i = 256
masterBanks {
    name:t = "masterbank"
    name:t = "masterbank.strings"
}
banks {
    folder:t = "sound"
    extension:t = ".bank"
    presets {
        master {
            masterbank.strings { async:b = false }
            aircraft_gui { async:b = true }
            dialogs { async:b = true optional:b = true }
        }
    }
}
'''


class SoundStudioBlk(unittest.TestCase):
    def test_required_and_optional(self):
        req = U.required_banks_from_blk(BLK)
        self.assertEqual(req['folder'], 'sound')
        self.assertEqual(req['extension'], '.bank')
        self.assertEqual(req['required'], ['masterbank.strings', 'aircraft_gui'])
        self.assertEqual(req['optional'], ['dialogs'])


class CheckMod(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.game = self.root / 'sound'
        self.mod = self.root / 'mod'
        self.game.mkdir()
        self.mod.mkdir()
        self.guid, self.bus, self.inst, self.wav = (_g(x) for x in range(1, 5))
        self.strings = _build_strings_bank([(self.guid, 'event:/test/ambient'), (_g(8), 'snapshot:/test')])
        self.regular = _build_fev_bank(events=[_evtb(self.guid, self.bus, _g(7))],
                                       waits=[(self.inst, self.wav, self.bus)], wavs=[(self.wav, 0)])
        self.pair = _build_fev_bank(wavs=[(self.wav, 0)], fsb_counts=(1,))
        (self.game / 'masterbank.strings.bank').write_bytes(self.strings)
        (self.game / 'aircraft_gui.bank').write_bytes(self.regular)
        (self.game / 'aircraft_gui.assets.bank').write_bytes(self.pair)
        (self.mod / 'aircraft_gui.bank').write_bytes(self.regular)

    def test_full_set_passes_with_reference_resolution_not_origin_claim(self):
        (self.mod / 'masterbank.strings.bank').write_bytes(self.strings)
        (self.mod / 'aircraft_gui.assets.bank').write_bytes(self.pair)
        ok, report = U.check_mod(self.mod, self.game, studio_blk=BLK)
        self.assertTrue(ok, report)
        self.assertIn('split references resolve; origin and playback not verified', report)
        self.assertNotIn('dialogs', report)

    def test_missing_required_bank_is_a_problem(self):
        ok, report = U.check_mod(self.mod, self.game, studio_blk=BLK)
        self.assertFalse(ok)
        self.assertIn('masterbank.strings.bank', report)
        self.assertIn('aircraft_gui.assets.bank', report)
        self.assertNotIn('dialogs', report)

    def test_missing_assets_pair_is_not_ok_without_blk(self):
        ok, report = U.check_mod(self.mod, self.game)
        self.assertFalse(ok)
        self.assertIn('missing aircraft_gui.assets.bank', report)

    def test_check_cli_rejects_missing_assets_with_all_blk_names_present(self):
        (self.mod / 'masterbank.strings.bank').write_bytes(self.strings)
        path = self.root / 'studio.blk'
        path.write_text(BLK, encoding='utf-8')
        run = subprocess.run([sys.executable, '-B', U.__file__, 'check', os.fspath(self.mod),
                              '--game', os.fspath(self.game), '--studio-blk', os.fspath(path)],
                             capture_output=True, text=True, check=False)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn('missing aircraft_gui.assets.bank', run.stdout)

    def test_same_filename_with_wrong_guid_or_out_of_range_index_fails(self):
        for wav, index in ((_g(10), 0), (self.wav, 1)):
            with self.subTest(wav=wav, index=index):
                (self.mod / 'aircraft_gui.assets.bank').write_bytes(
                    _build_fev_bank(wavs=[(wav, index)], fsb_counts=(1,)))
                ok, report = U.check_mod(self.mod, self.game)
                self.assertFalse(ok)
                self.assertIn('unresolved waveform reference', report)

    def test_no_pair_evidence_is_not_ok(self):
        (self.mod / 'aircraft_gui.assets.bank').write_bytes(_build_fev_bank())
        ok, report = U.check_mod(self.mod, self.game)
        self.assertFalse(ok)
        self.assertIn('pair unverified', report)

    def test_non_event_snapshot_is_not_reported(self):
        (self.mod / 'aircraft_gui.assets.bank').write_bytes(self.pair)
        (self.game / 'aircraft_gui.bank').write_bytes(
            _build_fev_bank(events=[_evtb(self.guid, self.bus, _g(7)), _evtb(_g(8), _g(9), _g(10))]))
        ok, report = U.check_mod(self.mod, self.game)
        self.assertTrue(ok, report)
        self.assertNotIn('snapshot', report)

    def test_unresolved_event_is_not_ok_even_with_matching_pair(self):
        (self.mod / 'aircraft_gui.assets.bank').write_bytes(self.pair)
        (self.mod / 'aircraft_gui.bank').write_bytes(
            _build_fev_bank(events=[_evtb(self.guid, self.bus, _g(7)), _evtb(_g(20), _g(19), _g(18))],
                            waits=[(self.inst, self.wav, self.bus)], wavs=[(self.wav, 0)]))
        ok, report = U.check_mod(self.mod, self.game)
        self.assertFalse(ok)
        self.assertIn('event identity unverified', report)


if __name__ == '__main__':
    unittest.main()
