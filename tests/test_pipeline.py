import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from build import OUTPUT_DIR, default_output_path
from pipeline import (
    build_srt,
    edge_tts,
    prepare_tts_text,
    tts_cache_hash,
    validate_tts_provider,
)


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


class TtsProviderTests(unittest.TestCase):
    def test_accepts_supported_providers_and_defaults_edge(self):
        self.assertEqual(validate_tts_provider(None), 'edge')
        self.assertEqual(validate_tts_provider(' edge '), 'edge')
        self.assertEqual(validate_tts_provider('elevenlabs'), 'elevenlabs')

    def test_rejects_unsupported_provider(self):
        with self.assertRaisesRegex(RuntimeError, 'Unsupported TTS provider'):
            validate_tts_provider('kokoro')

    def test_cache_hash_changes_for_provider_and_voice(self):
        edge = tts_cache_hash('edge', 'en-US-AndrewNeural', '', 'Hello.', None, False)
        other_edge_voice = tts_cache_hash('edge', 'en-US-AriaNeural', '', 'Hello.', None, False)
        eleven = tts_cache_hash('elevenlabs', 'voice-1', 'eleven_multilingual_v2', 'Hello.', None, False)
        self.assertNotEqual(edge, other_edge_voice)
        self.assertNotEqual(edge, eleven)

    def test_cache_hash_reuses_matching_settings(self):
        first = tts_cache_hash('edge', 'en-US-AndrewNeural', '', 'Hello.', None, False)
        second = tts_cache_hash('edge', 'en-US-AndrewNeural', '', 'Hello.', None, False)
        self.assertEqual(first, second)

    def test_edge_synthesis_works_when_called_from_running_event_loop(self):
        async def save(path):
            Path(path).write_bytes(b'mp3')

        with tempfile.TemporaryDirectory() as temp_dir:
            audio_path = Path(temp_dir) / 'audio.mp3'
            with patch('edge_tts.Communicate') as communicate:
                communicate.return_value.save = AsyncMock(side_effect=save)

                async def call_edge_tts():
                    edge_tts('Hello.', 'en-US-AndrewNeural', audio_path)

                asyncio.run(call_edge_tts())

            self.assertEqual(audio_path.read_bytes(), b'mp3')


if __name__ == '__main__':
    unittest.main()
