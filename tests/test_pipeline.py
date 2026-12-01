import unittest
from pathlib import Path

from build import OUTPUT_DIR, default_output_path
from pipeline import build_srt, prepare_tts_text


class DefaultOutputPathTests(unittest.TestCase):
    def test_outputs_are_rooted_in_ignored_output_directory(self):
        self.assertEqual(default_output_path(Path('deck.json'), '.mp4'), OUTPUT_DIR / 'deck.mp4')


class PrepareTtsTextTests(unittest.TestCase):
    def test_trims_text_and_adds_missing_period(self):
        self.assertEqual(prepare_tts_text('  A clear sentence  '), 'A clear sentence.')

    def test_preserves_valid_terminal_punctuation(self):
        for text in ('Done.', 'Really!', 'Why?', 'Next:'):
            with self.subTest(text=text):
                self.assertEqual(prepare_tts_text(text), text)

    def test_empty_text_stays_empty(self):
        self.assertEqual(prepare_tts_text(' \t\n'), '')


class BuildSrtTests(unittest.TestCase):
    def test_cues_are_sequential_and_use_audio_durations(self):
        self.assertEqual(
            build_srt([(' Welcome! ', 4.32), ('The big idea fits in one line.', 3.1)]),
            '1\n00:00:00,000 --> 00:00:04,320\nWelcome!\n\n'
            '2\n00:00:04,320 --> 00:00:07,420\nThe big idea fits in one line.\n',
        )


if __name__ == '__main__':
    unittest.main()
