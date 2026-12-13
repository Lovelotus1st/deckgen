import asyncio
import base64
import json
import subprocess
import sys
import tempfile
import threading
import time
import types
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
    watch_build,
)
from pipeline import (
    build_srt,
    build_chapter_outputs,
    build_assembly_command,
    ffmpeg_subtitle_filter,
    gemini_request_body,
    extract_gemini_audio,
    gemini_tts,
    load_keyring_api_key,
    store_keyring_api_key,
    edge_tts,
    load_env_file,
    GEMINI_DEFAULT_MODEL,
    GEMINI_DEFAULT_VOICE,
    prepare_tts_text,
    apply_pronunciations,
    resolve_tts_overrides,
    tts_cache_hash,
    validate_tts_provider,
    TTSProvider,
    EdgeTTSProvider,
    ElevenLabsTTSProvider,
    GeminiTTSProvider,
    MockTTSProvider,
    get_tts_provider,
    RenderManifest,
    _frame_outputs_valid,
    _encode_clip,
    _encode_clip_workers,
    frame_cache_hash,
    clip_cache_hash,
    _render_environment_hash,
    _run,
    run as run_pipeline,
    cached_audio_for_step,
)
from export_slides import export_slides
from draft import draft_file, parse_outline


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

    def test_video_transition_setting_validation(self):
        deck = {'slides': [{'id': 'a', 'title': 'A'}],
                'settings': {'video': {'transition': 'fade', 'transition_duration': 0.4}}}
        self.assertEqual(validate_deck(deck), [])
        deck['settings']['video']['transition'] = 'wipe'
        self.assertTrue(any('settings.video.transition' in error for error in validate_deck(deck)))
        deck['settings']['video'].update(transition='none', music_volume=1.1, burn_subtitles='yes')
        errors = '\n'.join(validate_deck(deck))
        self.assertIn('settings.video.music_volume', errors)
        self.assertIn('settings.video.burn_subtitles', errors)

    def test_music_and_subtitle_assembly_use_ducking_and_subtitle_filter(self):
        command = build_assembly_command('ffmpeg', 'clips.txt', 'chapters.ffmeta', 'final.mp4',
                                        'music.wav', 0.2, 'narration.srt', 'Nirmala UI')
        self.assertTrue(any('sidechaincompress=' in argument for argument in command))
        self.assertTrue(any(argument.endswith('[mix]') for argument in command))
        self.assertEqual(command[command.index('-map_chapters') + 1], '2')
        self.assertIn('libx264', command)
        subtitle_filter = command[command.index('-vf') + 1]
        self.assertIn("force_style='FontName=Nirmala UI'", subtitle_filter)

    def test_subtitle_filter_escapes_windows_drive_path(self):
        value = ffmpeg_subtitle_filter(Path('C:/Captions/नमस्ते.srt'), 'Nirmala UI')
        self.assertIn(r'C\:/', value)
        self.assertIn('FontName=Nirmala UI', value)


class SlideExportTests(unittest.TestCase):
    def test_playwright_export_captures_each_slide_and_writes_pdf(self):
        browser, page = MagicMock(), MagicMock()
        browser.new_page.return_value = page
        playwright = types.SimpleNamespace(chromium=types.SimpleNamespace(launch=MagicMock(return_value=browser)))
        manager = MagicMock()
        manager.__enter__.return_value = playwright
        sync_api = types.SimpleNamespace(sync_playwright=MagicMock(return_value=manager))
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / 'deck.json'
            source.write_text(json.dumps({'slides': [{'id': 'a', 'title': 'A'}, {'id': 'b', 'title': 'B'}]}), encoding='utf-8')
            pdf, png = Path(temp_dir) / 'deck.pdf', Path(temp_dir) / 'slides'
            with patch.dict('sys.modules', {'playwright': types.ModuleType('playwright'),
                                            'playwright.sync_api': sync_api}), \
                 patch('export_slides.B.build', return_value=source):
                export_slides(source, pdf=pdf, png_dir=png)
        self.assertEqual(page.screenshot.call_count, 2)
        page.pdf.assert_called_once()
        browser.close.assert_called_once()


class CrossPlatformCommandTests(unittest.TestCase):
    def test_posix_subprocess_does_not_receive_windows_creation_flags(self):
        with patch('pipeline.os.name', 'posix'), patch('pipeline.subprocess.run') as run_process:
            run_process.return_value.returncode = 0
            _run(['ffmpeg', '-version'])
        self.assertEqual(run_process.call_args.kwargs, {'capture_output': True, 'text': True})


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

    def test_nepali_survives_json_build_and_srt_unchanged(self):
        nepali = 'नमस्कार, यो परीक्षण हो।'
        deck = {'title': 'Nepali', 'slides': [{'id': 'intro', 'title': nepali}],
                'timeline': [{'slide': 'intro', 'steps': [{'voice': nepali, 'show': ['title']}]}]}
        with tempfile.TemporaryDirectory() as temp_dir:
            source, output = Path(temp_dir) / 'nepali.json', Path(temp_dir) / 'nepali.html'
            source.write_text(json.dumps(deck, ensure_ascii=False), encoding='utf-8')
            loaded = load_deck(source)
            build_html(source, output)
            html = output.read_text(encoding='utf-8')
        self.assertEqual(loaded['timeline'][0]['steps'][0]['voice'], nepali)
        self.assertIn(nepali, html)
        self.assertIn(nepali, build_srt([(loaded['timeline'][0]['steps'][0]['voice'], 1.2)]))
        self.assertNotEqual(apply_pronunciations(nepali, {nepali: 'spoken form'}), nepali)

    def test_devanagari_slide_font_can_be_selected_in_deck_settings(self):
        deck = {'settings': {'font_family': 'Nirmala UI'},
                'slides': [{'id': 'intro', 'title': 'नमस्कार'}]}
        with tempfile.TemporaryDirectory() as temp_dir:
            source, output = Path(temp_dir) / 'font.json', Path(temp_dir) / 'font.html'
            source.write_text(json.dumps(deck, ensure_ascii=False), encoding='utf-8')
            build_html(source, output)
            html = output.read_text(encoding='utf-8')
        self.assertIn('--deck-font:"Nirmala UI",sans-serif', html)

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

    def test_watch_rebuilds_when_the_source_changes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / 'deck.json'
            source.write_text('{}', encoding='utf-8')
            stop = threading.Event()
            outputs = []
            def fake_build(*args):
                outputs.append(args[0].stat().st_size)
                if len(outputs) == 1:
                    source.write_text('{"changed":true}', encoding='utf-8')
                else:
                    stop.set()
                return 'built.html'
            watch_build(source, interval=0.001, stop_event=stop, build_fn=fake_build, log=lambda _: None)
        self.assertEqual(outputs, [2, 16])

    def test_draft_command_writes_valid_outline_and_script_json(self):
        text = 'Title: Sample\n# Opening\n- First point\n- Second point\n\n# नेपाली\nनमस्कार, यो कथा हो।'
        deck = parse_outline(text)
        self.assertEqual(len(deck['slides']), 2)
        self.assertEqual(validate_deck(deck), [])
        self.assertEqual(deck['timeline'][1]['steps'][0]['voice'], 'नमस्कार, यो कथा हो।')
        with tempfile.TemporaryDirectory() as temp_dir:
            source, output = Path(temp_dir) / 'outline.txt', Path(temp_dir) / 'deck.json'
            source.write_text(text, encoding='utf-8')
            draft_file(source, output)
            self.assertEqual(json.loads(output.read_text(encoding='utf-8')), deck)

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

    def test_pronunciations_are_case_sensitive_unicode_whole_words(self):
        source = 'AI AIs ai NASA nas काठमाडौँ काठमाडौँको'
        result = apply_pronunciations(source, {'AI': 'A I', 'NASA': 'Nasa', 'काठमाडौँ': 'काठमाण्डौ'})
        self.assertEqual(result, 'A I AIs ai Nasa nas काठमाण्डौ काठमाडौँको')

    def test_voice_overrides_prefer_step_then_slide_then_defaults(self):
        deck = {'slides': [{'voice_id': 'slide-voice', 'language_code': 'ne-NP'}]}
        self.assertEqual(resolve_tts_overrides(deck, {'slideIndex': 0}, 'default', 'en-US'), ('slide-voice', 'ne-NP'))
        self.assertEqual(resolve_tts_overrides(deck, {'slideIndex': 0, 'voice_id': 'step-voice',
                                                       'language_code': 'hi-IN'}, 'default', 'en-US'),
                         ('step-voice', 'hi-IN'))


class BuildSrtTests(unittest.TestCase):
    def test_cues_are_sequential_and_use_audio_durations(self):
        self.assertEqual(
            build_srt([(' Welcome! ', 4.32), ('The big idea fits in one line.', 3.1)]),
            '1\n00:00:00,000 --> 00:00:04,320\nWelcome!\n\n'
            '2\n00:00:04,320 --> 00:00:07,420\nThe big idea fits in one line.\n',
        )

    def test_empty_cue_advances_time_without_emitting_subtitle(self):
        self.assertEqual(build_srt([('', 1.5), ('नमस्कार।', 2)]),
                         '1\n00:00:01,500 --> 00:00:03,500\nनमस्कार।\n')

    def test_chapter_metadata_and_timestamp_list_follow_slide_durations(self):
        deck = {'slides': [{'id': 'a', 'title': 'Opening'}, {'id': 'b', 'title': 'The Answer'}]}
        steps = [
            {'step': {'slideIndex': 0}, 'duration': 3},
            {'step': {'slideIndex': 0}, 'duration': 2},
            {'step': {'slideIndex': 1}, 'duration': 4},
        ]
        timestamps, metadata = build_chapter_outputs(deck, steps)
        self.assertEqual(timestamps, '0:00 Opening\n0:05 The Answer\n')
        self.assertIn('START=0\nEND=5000\ntitle=Opening', metadata)
        self.assertIn('START=5000\nEND=9000\ntitle=The Answer', metadata)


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

    def test_gemini_rest_payload_matches_interactions_speech_generation(self):
        body = gemini_request_body('नमस्कार।', 'Kore', GEMINI_DEFAULT_MODEL, 'whisper')
        self.assertEqual(body['model'], 'gemini-3.8-flash-tts')
        self.assertEqual(body['input'][0]['content'][0]['text'], 'नमस्कार।')
        annotation = body['input'][0]['content'][0]['annotations'][0]
        self.assertEqual(annotation['type'], 'speech_metadata')
        self.assertIn('whisper', annotation['style'])
        self.assertEqual(body['generation_config']['speech_config'], [{'voice': 'Kore'}])

    def test_gemini_audio_extractor_supports_rest_response(self):
        wav_bytes = b'RIFF test wave'
        result = {'steps': [{'type': 'model_output', 'content': [
            {'type': 'audio', 'data': base64.b64encode(wav_bytes).decode('ascii')}]}]}
        self.assertEqual(extract_gemini_audio(result), wav_bytes)

    def test_gemini_synthesis_posts_to_interactions_api(self):
        wav_bytes = b'RIFF mocked wave'
        response_json = {'steps': [{'type': 'model_output', 'content': [
            {'type': 'audio', 'data': base64.b64encode(wav_bytes).decode('ascii')}]}]}
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(response_json).encode('utf-8')
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / 'audio.mp3'
            with patch('pipeline.urllib.request.urlopen', return_value=Response()) as urlopen, \
                 patch('pipeline._tool', return_value='ffmpeg'), patch('pipeline._run') as run_ffmpeg:
                gemini_tts('Hello.', 'test-key', 'Kore', GEMINI_DEFAULT_MODEL, output, 'friendly')
            request = urlopen.call_args.args[0]
            self.assertEqual(request.full_url, 'https://generativelanguage.googleapis.com/v1beta/interactions')
            body = json.loads(request.data.decode('utf-8'))
            self.assertEqual(body['model'], 'gemini-3.8-flash-tts')
            self.assertIn('style', body['input'][0]['content'][0]['annotations'][0])
            self.assertEqual(run_ffmpeg.call_args.args[0][0:2], ['ffmpeg', '-y'])
            self.assertFalse(output.with_suffix('.wav').exists())

    def test_keyring_is_optional_and_only_imported_when_used(self):
        with patch.dict('sys.modules', {'keyring': None}):
            self.assertEqual(load_keyring_api_key('gemini'), '')
            with self.assertRaisesRegex(RuntimeError, 'pip install keyring'):
                store_keyring_api_key('gemini', 'secret')
        fake = types.SimpleNamespace(get_password=MagicMock(return_value='stored'),
                                     set_password=MagicMock())
        with patch.dict('sys.modules', {'keyring': fake}):
            self.assertEqual(load_keyring_api_key('gemini'), 'stored')
            store_keyring_api_key('gemini', 'secret')
        fake.set_password.assert_called_once_with('Deck Generator', 'gemini', 'secret')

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

    def test_language_only_changes_elevenlabs_cache_key_when_supplied(self):
        base = tts_cache_hash('elevenlabs', 'voice-1', 'model-1', 'Hello.', None, False)
        same = tts_cache_hash('elevenlabs', 'voice-1', 'model-1', 'Hello.', None, False, language=None)
        french = tts_cache_hash('elevenlabs', 'voice-1', 'model-1', 'Hello.', None, False, language='fr')
        edge = tts_cache_hash('edge', 'voice-1', '', 'Hello.', None, False, language='fr')
        edge_without_language = tts_cache_hash('edge', 'voice-1', '', 'Hello.', None, False)
        self.assertEqual(base, same)
        self.assertNotEqual(base, french)
        self.assertEqual(edge, edge_without_language)


class RenderResumeTests(unittest.TestCase):
    def test_frame_hash_changes_for_step_inputs_but_not_other_slide_edits(self):
        original = frame_cache_hash('assets', {'id': 'a', 'title': 'A'}, {'show': ['b0'], 'hold': 2},
                                    [['title'], ['b0']], 2, 'off', 30, 1, [1920, 1080], 0, 0, 0, 0)
        changed_show = frame_cache_hash('assets', {'id': 'a', 'title': 'A'}, {'show': ['b1'], 'hold': 2},
                                        [['title'], ['b1']], 2, 'off', 30, 1, [1920, 1080], 0, 0, 0, 0)
        other_slide_changed = frame_cache_hash('assets', {'id': 'a', 'title': 'A'}, {'show': ['b0'], 'hold': 2},
                                               [['title'], ['b0']], 2, 'off', 30, 1, [1920, 1080], 0, 0, 0, 0)
        self.assertNotEqual(original, changed_show)
        self.assertEqual(original, other_slide_changed)
        changed_hold = frame_cache_hash('assets', {'id': 'a', 'title': 'A'}, {'show': ['b0'], 'hold': 3},
                                        [['title'], ['b0']], 3, 'off', 30, 1, [1920, 1080], 0, 0, 0, 0)
        self.assertNotEqual(original, changed_hold)
        self.assertNotEqual(clip_cache_hash(original, 'audio-a', 2, 30, [1920, 1080]),
                            clip_cache_hash(original, 'audio-b', 2, 30, [1920, 1080]))
        first_deck = {'settings': {}, 'slides': [{'id': 'a', 'title': 'A'}, {'id': 'b', 'title': 'B'}]}
        changed_other_slide = {'settings': {}, 'slides': [{'id': 'a', 'title': 'A'}, {'id': 'b', 'title': 'Changed'}]}
        self.assertEqual(_render_environment_hash('default', first_deck, None, None, '16:9'),
                         _render_environment_hash('default', changed_other_slide, None, None, '16:9'))
        changed_font = {'settings': {'font_family': 'Nirmala UI'},
                        'slides': [{'id': 'a', 'title': 'A'}, {'id': 'b', 'title': 'B'}]}
        self.assertNotEqual(_render_environment_hash('default', first_deck, None, None, '16:9'),
                            _render_environment_hash('default', changed_font, None, None, '16:9'))

    def test_render_manifest_writes_atomic_checkpoint_and_reloads(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / 'render-manifest.json'
            manifest = RenderManifest(path)
            manifest.update('01_01', frame_hash='frame-a', frame_count=3)
            manifest.update('01_01', clip_hash='clip-a')
            restored = RenderManifest(path)
            self.assertEqual(restored.get('01_01'), {'frame_hash': 'frame-a', 'frame_count': 3, 'clip_hash': 'clip-a'})
            self.assertEqual(list(Path(temp_dir).glob('*.tmp')), [])

    def test_frame_resume_requires_manifest_match_and_all_motion_frames(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / 'frames' / '01_01').mkdir(parents=True)
            (root / 'frames' / '01_01.png').write_bytes(b'png')
            (root / 'frames' / '01_01' / '0001.jpg').write_bytes(b'jpg')
            good = {'frame_hash': 'current'}
            self.assertTrue(_frame_outputs_valid(root, '01_01', 'reveal', 1, good, 'current'))
            self.assertFalse(_frame_outputs_valid(root, '01_01', 'reveal', 2, good, 'current'))
            self.assertFalse(_frame_outputs_valid(root, '01_01', 'reveal', 1, good, 'changed'))

    def test_clip_encoding_promotes_temp_file_after_success(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / 'clips').mkdir()
            task = {'clip': str(root / 'clips' / '01_01.mp4'), 'image': str(root / 'frame.png'),
                    'sequence': str(root / 'sequence'), 'audio': None, 'motion': 'off'}
            def fake_run(command):
                Path(command[-1]).write_bytes(b'complete clip')
            with patch('pipeline._run', side_effect=fake_run):
                _encode_clip('ffmpeg', task, 30, 2.0, 1920, 1080, 1)
            self.assertEqual(Path(task['clip']).read_bytes(), b'complete clip')
            self.assertFalse((root / 'clips' / '01_01.tmp.mp4').exists())

    def test_preview_finds_only_matching_cached_audio(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            work = Path(temp_dir) / 'deck_build'
            (work / 'audio').mkdir(parents=True)
            audio = work / 'audio' / '01_02.mp3'
            audio.write_bytes(b'cached audio')
            (work / 'audio' / 'manifest.json').write_text(
                json.dumps({'01_02': {'hash': 'expected'}}), encoding='utf-8')
            self.assertEqual(cached_audio_for_step(work, '01_02', 'expected'), audio)
            self.assertIsNone(cached_audio_for_step(work, '01_02', 'stale'))

    def test_clip_workers_run_concurrently_and_checkpoint_successes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = RenderManifest(Path(temp_dir) / 'render-manifest.json')
            state_lock = threading.Lock()
            active, peak = 0, 0
            def fake_encode(*args):
                nonlocal active, peak
                with state_lock:
                    active += 1
                    peak = max(peak, active)
                time.sleep(0.03)
                with state_lock:
                    active -= 1
            tasks = [{'name': 'step-%d' % i, 'clip_hash': 'clip-%d' % i, 'duration': 1,
                      'number': i, 'total': 3} for i in range(1, 4)]
            with patch('pipeline._encode_clip', side_effect=fake_encode):
                _encode_clip_workers('ffmpeg', tasks, 30, 1920, 1080, 1, 3, manifest, lambda _: None)
            self.assertGreater(peak, 1)
            self.assertEqual(manifest.get('step-2')['clip_hash'], 'clip-2')

    def test_jobs_range_is_checked_and_cli_documents_option(self):
        with self.assertRaisesRegex(RuntimeError, 'jobs must be a whole number'):
            run_pipeline('does-not-need-to-exist.json', jobs=0)
        script = Path(__file__).resolve().parents[1] / 'pipeline.py'
        result = subprocess.run([sys.executable, str(script), '--help'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn('--jobs', result.stdout)
        self.assertIn('--burn-subtitles', result.stdout)
        self.assertIn('--music', result.stdout)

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
