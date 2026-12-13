import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from build import (
    OUTPUT_DIR,
    default_output_path,
    edge_voices,
    gemini_voices,
    gemini_styles,
    palettes,
    templates,
    FORMATS,
    normalize_format,
)
from pipeline import (
    build_srt,
    edge_tts,
    load_env_file,
    GEMINI_DEFAULT_MODEL,
    GEMINI_DEFAULT_VOICE,
    prepare_tts_text,
    tts_cache_hash,
    validate_tts_provider,
)


class DefaultOutputPathTests(unittest.TestCase):
    def test_outputs_are_rooted_in_ignored_output_directory(self):
        self.assertEqual(default_output_path(Path('deck.json'), '.mp4'), OUTPUT_DIR / 'deck.mp4')


class TemplateRegistryTests(unittest.TestCase):
    def test_every_template_has_css_and_a_valid_palette(self):
        template_root = Path(__file__).resolve().parents[1] / 'templates'
        palette_names = set(palettes())
        for name, config in templates().items():
            with self.subTest(template=name):
                self.assertTrue((template_root / f'{name}.css').is_file() or name == 'default')
                self.assertIn(config['palette'], palette_names)


class FormatTests(unittest.TestCase):
    def test_supported_formats_have_exact_stage_dimensions(self):
        self.assertEqual(FORMATS['16:9'], (1920, 1080))
        self.assertEqual(FORMATS['9:16'], (1080, 1920))

    def test_format_aliases_normalize_to_registry_names(self):
        self.assertEqual(normalize_format('16x9'), '16:9')
        self.assertEqual(normalize_format('9x16'), '9:16')
        self.assertEqual(normalize_format(' 9:16 '), '9:16')

    def test_rejects_unknown_format(self):
        with self.assertRaisesRegex(ValueError, 'Unknown format'):
            normalize_format('4:3')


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
    def test_edge_voices_are_loaded_from_config(self):
        voices = edge_voices()
        self.assertGreater(len(voices), 3)
        self.assertIn(('English (US) - Andrew (Male)', 'en-US-AndrewNeural'), voices)

    def test_gemini_voices_and_styles_are_loaded_from_config(self):
        voices = gemini_voices()
        styles = gemini_styles()
        self.assertIn(('Kore', 'Kore'), voices)
        self.assertIn(('Whisper', 'whisper', 'Speak softly in a calm whisper. Keep every word clear.'), styles)

    def test_accepts_supported_providers_and_defaults_edge(self):
        self.assertEqual(validate_tts_provider(None), 'edge')
        self.assertEqual(validate_tts_provider(' edge '), 'edge')
        self.assertEqual(validate_tts_provider('elevenlabs'), 'elevenlabs')
        self.assertEqual(validate_tts_provider('gemini'), 'gemini')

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

    def test_gemini_cache_hash_changes_for_model(self):
        first = tts_cache_hash('gemini', GEMINI_DEFAULT_VOICE, GEMINI_DEFAULT_MODEL, 'Hello.', None, False)
        second = tts_cache_hash('gemini', GEMINI_DEFAULT_VOICE, 'gemini-other-model', 'Hello.', None, False)
        self.assertNotEqual(first, second)

    def test_loads_api_key_from_env_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            env_path = Path(temp_dir) / '.env'
            env_path.write_text('GEMINI_API_KEY="test-key"\n', encoding='utf-8')
            self.assertEqual(load_env_file(env_path), {'GEMINI_API_KEY': 'test-key'})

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

    def test_edge_synthesis_retries_transient_connection_errors(self):
        transient_error = ConnectionError(
            'The service closed the connection before sending any audio (close code 1006)'
        )
        with patch('edge_tts.Communicate') as communicate, patch('pipeline.time.sleep') as sleep:
            communicate.return_value.save = AsyncMock(side_effect=[transient_error, None])

            edge_tts('Hello.', 'en-US-AndrewNeural', Path('unused.mp3'), log=lambda _: None)

            self.assertEqual(communicate.return_value.save.await_count, 2)
            sleep.assert_called_once()

    def test_edge_synthesis_does_not_retry_nontransient_errors(self):
        with patch('edge_tts.Communicate') as communicate, patch('pipeline.time.sleep') as sleep:
            communicate.return_value.save = AsyncMock(side_effect=ValueError('invalid voice'))

            with self.assertRaisesRegex(RuntimeError, 'Edge TTS synthesis failed: invalid voice'):
                edge_tts('Hello.', 'invalid-voice', Path('unused.mp3'), log=lambda _: None)

            self.assertEqual(communicate.return_value.save.await_count, 1)
            sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
