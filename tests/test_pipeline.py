import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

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
    load_deck,
    validate_deck,
    build as build_html,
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
    TTSProvider,
    EdgeTTSProvider,
    ElevenLabsTTSProvider,
    GeminiTTSProvider,
    MockTTSProvider,
    get_tts_provider,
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


class DeckValidationTests(unittest.TestCase):
    def setUp(self):
        self.deck = {
            'title': 'Nepali sample',
            'slides': [{
                'id': 'intro', 'title': 'नमस्कार',
                'blocks': [{'type': 'cards', 'ref': 'ideas', 'items': [
                    {'title': 'पहिलो', 'text': 'उदाहरण', 'ref': 'first'}
                ]}],
            }],
            'timeline': [{'slide': 'intro', 'steps': [
                {'voice': 'नमस्कार।', 'show': ['title']},
                {'voice': 'पहिलो उदाहरण।', 'show': ['first']},
            ]}],
        }

    def test_accepts_valid_deck_and_custom_refs(self):
        self.assertEqual(validate_deck(self.deck), [])

    def test_reports_unknown_type_missing_fields_duplicate_ids_and_bad_refs(self):
        deck = {
            'slides': [
                {'id': 'same', 'title': 'First', 'blocks': [{'type': 'mystery'}]},
                {'id': 'same', 'title': 'Second'},
            ],
            'timeline': [{'slide': 'missing', 'steps': [
                {'voice': '  ', 'show': ['b99']},
            ]}],
        }
        errors = '\n'.join(validate_deck(deck))
        for expected in (
            'slides[0].blocks[0].type', 'unknown block type',
            'slides[1].id', 'duplicates slides[0].id',
            'timeline[0].slide', 'timeline[0].steps[0].voice',
            'timeline[0].steps[0].show[0]',
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, errors)

    def test_reports_missing_block_fields_and_unknown_show_refs_with_context(self):
        deck = {
            'slides': [{'id': 'intro', 'title': 'Hello', 'blocks': [{'type': 'text'}]}],
            'timeline': [{'slide': 'intro', 'steps': [{'show': ['not-a-ref']}]}],
        }
        errors = '\n'.join(validate_deck(deck))
        self.assertIn('slide \'intro\' slides[0].blocks[0].text: must be a non-empty string', errors)
        self.assertIn('slide \'intro\' step 1 timeline[0].steps[0].show[0]', errors)

    def test_reports_invalid_settings_with_paths(self):
        deck = dict(self.deck)
        deck['settings'] = {'format': '4:3', 'autoplay': 0, 'palette': 'missing', 'colors': {'cyan': 'blue'},
                            'video': {'fps': 0, 'motion': 'bounce'}}
        errors = '\n'.join(validate_deck(deck))
        for expected in ('settings.format', 'settings.autoplay', 'settings.palette', 'settings.colors.cyan',
                         'settings.video.fps', 'settings.video.motion'):
            with self.subTest(expected=expected):
                self.assertIn(expected, errors)

    def test_load_deck_runs_validator_and_keeps_devanagari(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'deck.json'
            path.write_text(json.dumps(self.deck, ensure_ascii=False), encoding='utf-8')
            loaded = load_deck(path)
        self.assertEqual(loaded['slides'][0]['title'], 'नमस्कार')
        self.assertEqual(loaded['timeline'][0]['steps'][0]['voice'], 'नमस्कार।')

    def test_html_build_keeps_devanagari_text(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / 'deck.json'
            output = Path(temp_dir) / 'deck.html'
            source.write_text(json.dumps(self.deck, ensure_ascii=False), encoding='utf-8')
            build_html(source, output)
            html = output.read_text(encoding='utf-8')
        self.assertIn('नमस्कार', html)
        self.assertIn('पहिलो', html)

    def test_load_deck_rejects_invalid_json_shape(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'deck.json'
            path.write_text('{"slides": []}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'slides: must be a non-empty array'):
                load_deck(path)

    def test_accepts_legacy_numeric_timeline_slide_index(self):
        deck = dict(self.deck)
        deck['timeline'] = [{'slide': 0, 'steps': [{'show': ['title']}]}]
        self.assertEqual(validate_deck(deck), [])

    def test_html_cli_returns_nonzero_with_path_for_invalid_deck(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'invalid.json'
            path.write_text(json.dumps({'slides': [{'id': 'intro', 'title': 'Hello', 'blocks': [{'type': 'unknown'}]}]}), encoding='utf-8')
            script = Path(__file__).resolve().parents[1] / 'build.py'
            result = subprocess.run([sys.executable, str(script), str(path)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('slides[0].blocks[0].type', result.stderr)

    def test_editor_schema_is_valid_json_and_documents_runtime_independence(self):
        schema_path = Path(__file__).resolve().parents[1] / 'deck.schema.json'
        schema = json.loads(schema_path.read_text(encoding='utf-8'))
        self.assertIn('slides', schema['properties'])
        self.assertIn('Runtime validation is implemented in build.py', schema['description'])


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

    def test_builtin_providers_implement_common_interface(self):
        providers = [get_tts_provider(name) for name in ('edge', 'elevenlabs', 'gemini')]
        self.assertTrue(all(isinstance(provider, TTSProvider) for provider in providers))
        self.assertIsInstance(providers[0], EdgeTTSProvider)
        self.assertIsInstance(providers[1], ElevenLabsTTSProvider)
        self.assertIsInstance(providers[2], GeminiTTSProvider)
        self.assertEqual(providers[0].list_voices(), edge_voices())
        self.assertEqual(providers[2].list_voices(), gemini_voices())

    def test_provider_cache_key_preserves_existing_hash(self):
        for name, voice, model in (
            ('edge', 'en-US-AndrewNeural', ''),
            ('elevenlabs', 'voice-1', 'eleven_multilingual_v2'),
            ('gemini', 'Kore', GEMINI_DEFAULT_MODEL),
        ):
            with self.subTest(provider=name):
                provider = get_tts_provider(name)
                self.assertEqual(
                    provider.cache_key(voice, model, 'Hello.', {'stability': 0.5}, False, 'friendly'),
                    tts_cache_hash(name, voice, model, 'Hello.', {'stability': 0.5}, False, 'friendly'),
                )

    def test_elevenlabs_voice_listing_uses_key_and_normalizes_results(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"voices":[{"name":"Test Voice","voice_id":"voice-1"}]}'
        with patch('pipeline.urllib.request.urlopen', return_value=response) as urlopen:
            voices = ElevenLabsTTSProvider().list_voices('test-key')
        self.assertEqual(voices, [('Test Voice', 'voice-1')])
        self.assertEqual(urlopen.call_args.args[0].get_header('Xi-api-key'), 'test-key')

    def test_mock_provider_synthesizes_without_network_and_retries_centrally(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch('pipeline.time.sleep') as sleep:
            output = Path(temp_dir) / 'nested' / 'voice.mp3'
            provider = MockTTSProvider(failures=[RuntimeError('HTTP 503 unavailable'), None])
            provider.synthesize('Hello', None, 'mock-voice', '', output, log=lambda _: None)
            self.assertEqual(output.read_bytes(), b'mock audio')
            self.assertEqual(provider.calls, 2)
        sleep.assert_called_once()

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
