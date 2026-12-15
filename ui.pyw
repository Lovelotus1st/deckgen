#!/usr/bin/env python3
"""Deck Generator UI:  python ui.py"""
import queue, re, threading, time, webbrowser, tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox, colorchooser, scrolledtext
import build as B, pipeline as P

AUTO = '(from JSON / template default)'
MOTION = {'Smooth reveals': 'reveal', 'Full motion (slow)': 'full', 'Stills only (fast)': 'off'}

class App(tk.Tk):
    def __init__(s):
        super().__init__(); s.title('Deck Generator'); s.minsize(700, 700); s.over = {}; s.q = queue.Queue(); s.busy = False
        V = lambda v='': tk.StringVar(value=v)
        s.json, s.out, s.mp4, s.tpl, s.pal = V(), V(), V(), V('default'), V(AUTO)
        s.key, s.voice, s.edge_voice, s.model, s.scale, s.motion, s.format = V(P.os.environ.get('ELEVENLABS_API_KEY') or P.load_keyring_api_key('elevenlabs')), V(P.DEFAULT_VOICE), V(P.EDGE_DEFAULT_VOICE), V(P.DEFAULT_MODEL), V('1080p'), V('Smooth reveals'), V('16:9')
        s.jobs = V('3')
        s.gemini_voice, s.gemini_model = V(P.GEMINI_DEFAULT_VOICE), V(P.GEMINI_DEFAULT_MODEL)
        s.gemini_style = V('Natural')
        s.gemini_key = V(P.gemini_api_key() or '')
        s.tts_provider = V('Edge TTS')
        s.open, s.dry, s.show = tk.BooleanVar(value=True), tk.BooleanVar(value=False), tk.BooleanVar(value=False)
        f = ttk.Frame(s, padding=16); f.pack(fill='both', expand=True); f.columnconfigure(1, weight=1)
        def row(r, label, w, btn=None, cmd=None, sticky='ew'):
            lab = ttk.Label(f, text=label); lab.grid(row=r, column=0, sticky='w', pady=4); w.grid(row=r, column=1, sticky=sticky, padx=8)
            if btn: ttk.Button(f, text=btn, command=cmd).grid(row=r, column=2)
            return lab
        row(0, 'JSON file *', ttk.Entry(f, textvariable=s.json), 'Browse…', s.pick_json)
        s.tbox = ttk.Combobox(f, textvariable=s.tpl, values=list(B.templates()), state='readonly'); row(1, 'Template', s.tbox)
        s.desc = ttk.Label(f, foreground='#666'); s.desc.grid(row=2, column=1, sticky='w', padx=8)
        s.pbox = ttk.Combobox(f, textvariable=s.pal, values=[AUTO] + list(B.palettes()), state='readonly'); row(3, 'Color palette', s.pbox, 'Reset colors', s.reset)
        s.cv = tk.Canvas(f, height=46, highlightthickness=0); s.cv.grid(row=4, column=1, sticky='ew', padx=8)
        ttk.Label(f, text='Click a swatch to change that color', foreground='#666').grid(row=5, column=1, sticky='w', padx=8)
        row(6, 'Output HTML', ttk.Entry(f, textvariable=s.out), 'Save as…', lambda: s.save(s.out, '.html', 'HTML'))
        ttk.Checkbutton(f, text='Open in browser when done', variable=s.open).grid(row=7, column=1, sticky='w', padx=8)
        s.go = ttk.Button(f, text='Generate HTML deck', command=s.generate, state='disabled'); s.go.grid(row=8, column=1, pady=8, sticky='ew', padx=8)
        s.preview = ttk.Button(f, text='Preview timeline step…', command=s.preview_steps, state='disabled'); s.preview.grid(row=8, column=2, padx=8)
        ttk.Separator(f).grid(row=9, column=0, columnspan=3, sticky='ew', pady=8)
        ttk.Label(f, text='Narrated MP4', font=('Segoe UI', 11, 'bold')).grid(row=10, column=0, sticky='w')
        s.ttsbox = ttk.Combobox(f, textvariable=s.tts_provider, values=['Edge TTS', 'ElevenLabs', 'Gemini'], state='readonly')
        row(11, 'TTS Engine', s.ttsbox)
        s.edge_voice_label = ttk.Label(f, text='Edge TTS Voice')
        s.edge_voice_options = B.edge_voices()
        s.edge_voice_labels = {label: voice_id for label, voice_id in s.edge_voice_options}
        s.edge_voice_box = ttk.Combobox(
            f,
            textvariable=s.edge_voice,
            values=list(s.edge_voice_labels),
            state='normal',
        )
        s.edge_voice_label.grid(row=12, column=0, sticky='w', pady=4)
        s.edge_voice_box.grid(row=12, column=1, sticky='ew', padx=8)
        s.ke_label = ttk.Label(f, text='ElevenLabs API key')
        s.ke = ttk.Entry(f, textvariable=s.key, show='•')
        s.ke_label.grid(row=12, column=0, sticky='w', pady=4)
        s.ke.grid(row=12, column=1, sticky='ew', padx=8)
        s.show_key = ttk.Checkbutton(f, text='Show key (kept in memory only, never saved)', variable=s.show, command=lambda: s.ke.config(show='' if s.show.get() else '•'))
        s.show_key.grid(row=13, column=1, sticky='w', padx=8)
        s.save_key = ttk.Button(f, text='Save key to OS keyring', command=s.store_api_key)
        s.save_key.grid(row=13, column=2, sticky='e', padx=8)
        s.voice_label = ttk.Label(f, text='Voice ID')
        s.voice_entry = ttk.Entry(f, textvariable=s.voice)
        s.voice_label.grid(row=14, column=0, sticky='w', pady=4)
        s.voice_entry.grid(row=14, column=1, sticky='ew', padx=8)
        s.model_label = ttk.Label(f, text='Model ID')
        s.model_entry = ttk.Entry(f, textvariable=s.model)
        s.model_label.grid(row=15, column=0, sticky='w', pady=4)
        s.model_entry.grid(row=15, column=1, sticky='ew', padx=8)
        s.gemini_voice_label = ttk.Label(f, text='Gemini Voice')
        s.gemini_voice_options = B.gemini_voices()
        s.gemini_voice_labels = {label: voice_id for label, voice_id in s.gemini_voice_options}
        s.gemini_voice_box = ttk.Combobox(
            f, textvariable=s.gemini_voice,
            values=list(s.gemini_voice_labels),
            state='normal',
        )
        s.gemini_voice_label.grid(row=14, column=0, sticky='w', pady=4)
        s.gemini_voice_box.grid(row=14, column=1, sticky='ew', padx=8)
        s.gemini_model_label = ttk.Label(f, text='Gemini Model')
        s.gemini_model_entry = ttk.Entry(f, textvariable=s.gemini_model)
        s.gemini_model_label.grid(row=15, column=0, sticky='w', pady=4)
        s.gemini_model_entry.grid(row=15, column=1, sticky='ew', padx=8)
        s.gemini_style_options = B.gemini_styles()
        s.gemini_style_labels = {label: style_id for label, style_id, _ in s.gemini_style_options}
        s.gemini_style_label = ttk.Label(f, text='Gemini Style')
        s.gemini_style_box = ttk.Combobox(
            f, textvariable=s.gemini_style,
            values=list(s.gemini_style_labels),
            state='readonly',
        )
        s.gemini_style_label.grid(row=16, column=0, sticky='w', pady=4)
        s.gemini_style_box.grid(row=16, column=1, sticky='ew', padx=8)
        rf = ttk.Frame(f); rf.columnconfigure((0, 1, 2, 3), weight=1)
        ttk.Combobox(rf, textvariable=s.format, values=['16:9', '9:16'], state='readonly', width=8).grid(row=0, column=0, sticky='ew', padx=(0, 6))
        ttk.Combobox(rf, textvariable=s.scale, values=['1080p', '4K'], state='readonly', width=8).grid(row=0, column=1, sticky='ew', padx=(0, 6))
        ttk.Combobox(rf, textvariable=s.motion, values=list(MOTION), state='readonly').grid(row=0, column=2, sticky='ew', padx=(0, 6))
        ttk.Spinbox(rf, from_=1, to=8, textvariable=s.jobs, width=5).grid(row=0, column=3, sticky='ew'); row(17, 'Format / resolution / motion / jobs', rf)
        ttk.Checkbutton(f, text='Dry run: silent placeholder audio, uses no credits', variable=s.dry).grid(row=18, column=1, sticky='w', padx=8)
        row(19, 'Output MP4', ttk.Entry(f, textvariable=s.mp4), 'Save as…', lambda: s.save(s.mp4, '.mp4', 'MP4'))
        s.vb = ttk.Button(f, text='Generate narrated MP4', command=s.make_video, state='disabled'); s.vb.grid(row=20, column=1, pady=8, sticky='ew', padx=8)
        s.log = scrolledtext.ScrolledText(f, height=9, state='disabled', font=('Consolas', 9)); s.log.grid(row=21, column=0, columnspan=3, sticky='nsew'); f.rowconfigure(21, weight=1)
        s.progress = ttk.Progressbar(f, mode='determinate', maximum=100)
        s.progress.grid(row=22, column=0, columnspan=3, sticky='ew', pady=(6, 2))
        s.msg = ttk.Label(f, text='Choose a JSON file to begin.', wraplength=680, justify='left'); s.msg.grid(row=23, column=0, columnspan=3, sticky='w')
        for v in (s.json, s.tpl, s.pal): v.trace_add('write', lambda *_: s.changed())
        s.tts_provider.trace_add('write', lambda *_: s.switch_tts_provider())
        s.cv.bind('<Button-1>', s.click); s.cv.bind('<Configure>', lambda e: s.draw())
        s.switch_tts_provider(); s.changed(); s.after(100, s.poll)

    def switch_tts_provider(s):
        for w in (s.ke_label, s.ke, s.show_key, s.save_key, s.voice_label, s.voice_entry, s.model_label, s.model_entry):
            w.grid_remove()
        for w in (s.edge_voice_label, s.edge_voice_box):
            w.grid_remove()
        for w in (s.gemini_voice_label, s.gemini_voice_box, s.gemini_model_label, s.gemini_model_entry, s.gemini_style_label, s.gemini_style_box):
            w.grid_remove()
        if s.tts_provider.get() == 'ElevenLabs':
            s.ke_label.config(text='ElevenLabs API key')
            s.ke.config(textvariable=s.key)
            s.ke_label.grid(); s.ke.grid(); s.show_key.grid(); s.save_key.grid()
            s.voice_label.grid(); s.voice_entry.grid()
            s.model_label.grid(); s.model_entry.grid()
        elif s.tts_provider.get() == 'Gemini':
            s.ke_label.config(text='Gemini API key')
            s.ke.config(textvariable=s.gemini_key)
            s.ke_label.grid(); s.ke.grid(); s.show_key.grid(); s.save_key.grid()
            s.gemini_voice_label.grid(); s.gemini_voice_box.grid()
            s.gemini_model_label.grid(); s.gemini_model_entry.grid()
            s.gemini_style_label.grid(); s.gemini_style_box.grid()
        else:
            s.edge_voice_label.grid(); s.edge_voice_box.grid()

    def store_api_key(s):
        provider = 'elevenlabs' if s.tts_provider.get() == 'ElevenLabs' else 'gemini'
        api_key = s.key.get().strip() if provider == 'elevenlabs' else s.gemini_key.get().strip()
        try:
            P.store_keyring_api_key(provider, api_key)
        except RuntimeError as error:
            messagebox.showerror('Keyring unavailable', str(error), parent=s)
            return
        s.msg.config(text='API key saved to the OS keyring.')

    def deck(s):
        try: return B.load_deck(s.json.get().strip())
        except ValueError: return None
    def pname(s): return None if s.pal.get() == AUTO else s.pal.get()
    def colors(s): return B.resolve_colors(s.tpl.get(), s.pname(), s.deck(), s.over)[1]
    def changed(s):
        s.desc.config(text=B.templates()[s.tpl.get()]['desc'])
        validation_error = ''
        try: deck = B.load_deck(s.json.get().strip()) if s.json.get().strip() else None
        except ValueError as e: deck = None; validation_error = str(e)
        ok = deck is not None
        s.go.config(state='normal' if ok else 'disabled'); s.vb.config(state='normal' if ok and not s.busy else 'disabled')
        s.preview.config(state='normal' if ok else 'disabled')
        if validation_error: s.msg.config(text=validation_error)
        elif not ok: s.msg.config(text='Choose a JSON file to begin.')
        elif s.msg.cget('text').startswith('Deck validation failed:'): s.msg.config(text='Deck is valid.')
        if ok:
            p = Path(s.json.get().strip())
            if not s.out.get(): s.out.set(str(B.default_output_path(p, '.html')))
            if not s.mp4.get(): s.mp4.set(str(B.default_output_path(p, '.mp4')))
        s.draw()
    def draw(s):
        s.cv.delete('all'); w = max(s.cv.winfo_width(), 400) / len(B.KEYS); c = s.colors()
        for i, k in enumerate(B.KEYS):
            s.cv.create_rectangle(i * w + 2, 2, (i + 1) * w - 2, 34, fill=c[k], outline='#888'); s.cv.create_text(i * w + w / 2, 41, text=k, font=('Segoe UI', 8))
    def click(s, e):
        k = B.KEYS[min(int(e.x // (max(s.cv.winfo_width(), 400) / len(B.KEYS))), len(B.KEYS) - 1)]
        _, hx = colorchooser.askcolor(color=s.colors()[k], title='Color: ' + k)
        if hx: s.over[k] = hx; s.draw()
    def reset(s): s.over = {}; s.draw()
    def pick_json(s):
        p = filedialog.askopenfilename(filetypes=[('JSON', '*.json')])
        if p: s.out.set(''); s.mp4.set(''); s.json.set(p)
    def save(s, var, ext, name):
        p = filedialog.asksaveasfilename(defaultextension=ext, filetypes=[(name, '*' + ext)])
        if p: var.set(p)
    def generate(s):
        try: o = B.build(s.json.get().strip(), s.out.get().strip() or None, s.tpl.get(), s.pname(), s.over, s.format.get())
        except Exception as e: messagebox.showerror('Could not generate', str(e)); return
        s.msg.config(text='Created ' + str(o))
        if s.open.get(): webbrowser.open(Path(o).resolve().as_uri())

    def preview_steps(s):
        try: deck = B.load_deck(s.json.get().strip())
        except ValueError as e: messagebox.showerror('Deck validation failed', str(e)); return
        timeline = deck.get('timeline', [])
        if not timeline:
            messagebox.showinfo('No timeline', 'This deck has no timeline steps to preview.')
            return
        dlg = tk.Toplevel(s); dlg.title('Preview timeline step'); dlg.transient(s); dlg.geometry('700x360')
        dlg.columnconfigure(0, weight=1); dlg.rowconfigure(1, weight=1)
        ttk.Label(dlg, text='Choose a step to open its reveal state. Matching cached narration will play.').grid(row=0, column=0, sticky='w', padx=12, pady=8)
        listing = ttk.Frame(dlg); listing.grid(row=1, column=0, sticky='nsew', padx=12); listing.columnconfigure(0, weight=1); listing.rowconfigure(0, weight=1)
        items = tk.Listbox(listing, width=80, height=12, exportselection=False)
        scroll = ttk.Scrollbar(listing, orient='vertical', command=items.yview); items.configure(yscrollcommand=scroll.set)
        items.grid(row=0, column=0, sticky='nsew'); scroll.grid(row=0, column=1, sticky='ns')
        choices = []
        for entry in timeline:
            sid = entry['slide']; slide_index = sid if isinstance(sid, int) else next(i for i, slide in enumerate(deck['slides']) if slide['id'] == sid)
            slide_id = deck['slides'][slide_index]['id']
            for step_index, step in enumerate(entry['steps']):
                narration = ' '.join(step.get('voice', '').split())
                label = '%s  ·  step %d%s' % (slide_id, step_index + 1, ': ' + narration if narration else ' (silent)')
                items.insert('end', label[:180]); choices.append((slide_index, step_index, step))
        items.selection_set(0); items.activate(0)

        def open_preview(_event=None):
            selected = items.curselection()
            if not selected: return
            slide_index, step_index, step = choices[selected[0]]
            source = Path(s.json.get().strip())
            preview_html = B.OUTPUT_DIR / (source.stem + '_preview.html')
            try:
                built = B.build(source, preview_html, s.tpl.get(), s.pname(), dict(s.over), s.format.get())
            except Exception as e:
                messagebox.showerror('Could not preview', str(e), parent=dlg); return
            webbrowser.open(Path(built).resolve().as_uri() + '?preview=%d,%d' % (slide_index, step_index))
            original_narration = step.get('voice', '').strip()
            narration = P.prepare_tts_text(P.apply_pronunciations(original_narration, B.pronunciations()))
            if not narration:
                s.msg.config(text='Step preview opened (no narration on this step).'); return
            settings = deck.get('settings', {}); nar = settings.get('narration', {})
            provider = {'ElevenLabs': 'elevenlabs', 'Gemini': 'gemini', 'Edge TTS': 'edge'}[s.tts_provider.get()]
            style = None
            if provider == 'elevenlabs':
                voice = s.voice.get().strip() or nar.get('voice_id') or P.os.environ.get('ELEVENLABS_VOICE_ID') or P.DEFAULT_VOICE
                model = s.model.get().strip() or nar.get('model_id') or P.DEFAULT_MODEL
            elif provider == 'gemini':
                voice = s.gemini_voice_labels.get(s.gemini_voice.get().strip(), s.gemini_voice.get().strip()) or nar.get('gemini_voice') or P.GEMINI_DEFAULT_VOICE
                model = s.gemini_model.get().strip() or nar.get('gemini_model') or P.GEMINI_DEFAULT_MODEL
                style = s.gemini_style_labels.get(s.gemini_style.get().strip(), s.gemini_style.get().strip()) or nar.get('gemini_style') or 'natural'
            else:
                voice = s.edge_voice_labels.get(s.edge_voice.get().strip(), s.edge_voice.get().strip()) or nar.get('edge_voice_id') or P.os.environ.get('EDGE_TTS_VOICE') or P.EDGE_DEFAULT_VOICE
                model = ''
            voice, language = P.resolve_tts_overrides(
                deck, {'slideIndex': slide_index, 'voice_id': step.get('voice_id'),
                       'language_code': step.get('language_code')}, voice, nar.get('language_code'))
            expected = P.tts_cache_hash(provider, voice, model, narration, nar.get('voice_settings'), s.dry.get(), style, language)
            work = B.OUTPUT_DIR / (source.stem + '_build')
            audio = P.cached_audio_for_step(work, '%02d_%02d' % (slide_index + 1, step_index + 1), expected)
            if audio:
                previous = getattr(s, 'preview_audio', None)
                if previous and previous.poll() is None: previous.terminate()
                player = P.shutil.which('ffplay')
                if player:
                    flags = P.subprocess.CREATE_NO_WINDOW if P.os.name == 'nt' else 0
                    try:
                        s.preview_audio = P.subprocess.Popen([player, '-nodisp', '-autoexit', '-loglevel', 'error', str(audio)],
                                                             creationflags=flags, stdout=P.subprocess.DEVNULL, stderr=P.subprocess.DEVNULL)
                    except OSError:
                        webbrowser.open(audio.resolve().as_uri())
                else:
                    webbrowser.open(audio.resolve().as_uri())
                s.msg.config(text='Step preview opened; playing matching cached narration.')
            else:
                s.msg.config(text='Step preview opened; no matching cached narration is available.')

        items.bind('<Double-Button-1>', open_preview)
        buttons = ttk.Frame(dlg); buttons.grid(row=2, column=0, sticky='e', padx=12, pady=8)
        ttk.Button(buttons, text='Preview selected step', command=open_preview).pack(side='left', padx=(0, 8))
        ttk.Button(buttons, text='Close', command=dlg.destroy).pack(side='left')

    # ---- narrated MP4 (runs in a worker thread; the key only lives in this process) ----
    def make_video(s):
        try: B.load_deck(s.json.get().strip())
        except ValueError as e: messagebox.showerror('Deck validation failed', str(e)); return
        try: jobs = int(s.jobs.get())
        except ValueError: messagebox.showerror('Invalid jobs setting', 'Parallel jobs must be a whole number from 1 to 8.'); return
        if not 1 <= jobs <= 8: messagebox.showerror('Invalid jobs setting', 'Parallel jobs must be from 1 to 8.'); return
        tts_provider = {
            'ElevenLabs': 'elevenlabs',
            'Gemini': 'gemini',
            'Edge TTS': 'edge',
        }[s.tts_provider.get()]
        if tts_provider == 'elevenlabs' and not s.dry.get() and not s.key.get().strip():
            messagebox.showerror('API key needed', 'Paste your ElevenLabs API key, or tick "Dry run".'); return
        if tts_provider == 'gemini' and not s.dry.get() and not s.gemini_key.get().strip():
            messagebox.showerror('API key needed', 'Paste your Gemini API key, or tick "Dry run".'); return
        edge_voice = s.edge_voice.get().strip()
        if edge_voice in s.edge_voice_labels:
            edge_voice = s.edge_voice_labels[edge_voice]
        gemini_style = None
        if tts_provider == 'elevenlabs':
            voice, model, api_key = s.voice.get().strip(), s.model.get().strip(), s.key.get().strip()
        elif tts_provider == 'gemini':
            voice = s.gemini_voice_labels.get(s.gemini_voice.get().strip(), s.gemini_voice.get().strip())
            model, api_key = s.gemini_model.get().strip(), s.gemini_key.get().strip()
            gemini_style = s.gemini_style_labels.get(s.gemini_style.get().strip(), s.gemini_style.get().strip())
        else:
            voice, model, api_key = edge_voice, '', None
            gemini_style = None
        if not voice:
            messagebox.showerror('Voice needed', 'Enter a voice ID for the selected TTS engine.'); return
        a = dict(json_path=s.json.get().strip(), out=s.mp4.get().strip() or None, template=s.tpl.get(), palette=s.pname(), colors=dict(s.over),
                 api_key=api_key or None, voice=voice, model=model or None,
                 dry_run=s.dry.get(), scale=2 if s.scale.get() == '4K' else 1, motion=MOTION[s.motion.get()],
                 tts_provider=tts_provider, gemini_style=gemini_style, format=s.format.get(), jobs=jobs)
        s.busy = True; s.vb.config(state='disabled'); s.progress_phase = 'preparing'; s.progress_plan = None
        s.progress_audio_done = set(); s.progress_video_done = set(); s.progress_started = time.monotonic()
        s.progress['value'] = 0; s.msg.config(text='Preparing video…'); s.put('--- start ---')
        threading.Thread(target=s.work, args=(a,), daemon=True).start()
    def work(s, a):
        try: o = P.run(log=lambda m: s.q.put(('log', m)), **a); s.q.put(('done', str(o)))
        except Exception as e: s.q.put(('err', str(e)))
    def put(s, m):
        s.log.config(state='normal'); s.log.insert('end', m + '\n'); s.log.see('end'); s.log.config(state='disabled')
    def update_progress(s, message):
        plan = re.search(r'Plan: (\d+) states, (\d+) with narration', message)
        if plan:
            s.progress_plan = (int(plan.group(1)), int(plan.group(2)))
        item = re.search(r'\[(\d+)/(\d+)\] (.+?) (audio cached|audio ready|narrating\?|clip cached|frames cached|frame cached|[0-9.]+s)', message)
        if item:
            name, status = item.group(3), item.group(4)
            if status in ('audio cached', 'audio ready'):
                s.progress_audio_done.add(name)
            elif status == 'clip cached' or status.endswith('s'):
                s.progress_video_done.add(name)
        if not hasattr(s, 'progress_started'):
            return
        if 'Assembling MP4' in message:
            s.progress_phase = 'assembling'
        elif 'Building deck HTML' in message:
            s.progress_phase = 'preparing'
        elif item and item.group(4) in ('audio cached', 'audio ready', 'narrating?'):
            s.progress_phase = 'narrating'
        elif item:
            s.progress_phase = 'rendering'
        if 'Done:' in message:
            s.progress['value'] = 100
            return
        value = 3.0
        if s.progress_plan:
            states, narration = s.progress_plan
            audio_part = min(1, len(s.progress_audio_done) / max(1, narration))
            video_part = min(1, len(s.progress_video_done) / max(1, states))
            value += 42 * audio_part + 49 * video_part
        if getattr(s, 'progress_phase', '') == 'assembling':
            value = max(value, 96)
        s.progress['value'] = min(value, 99)
        elapsed = time.monotonic() - s.progress_started
        estimate = ''
        if elapsed >= 15 and value >= 8:
            remaining = elapsed * (100 - value) / value
            estimate = ' · rough ETA ' + ('under 1 min' if remaining < 60 else '1–3 min' if remaining < 180 else '3–5 min' if remaining < 300 else '5+ min')
        phase = getattr(s, 'progress_phase', 'preparing')
        label = {'preparing': 'Preparing video', 'narrating': 'Creating narration', 'rendering': 'Rendering slides', 'assembling': 'Assembling MP4'}.get(phase, 'Working')
        s.msg.config(text=label + estimate)
    def poll(s):
        while not s.q.empty():
            k, m = s.q.get()
            if k == 'log': s.put(m); s.update_progress(m)
            else:
                s.busy = False; s.changed()
                if k == 'done': s.progress['value'] = 100; s.put('Finished: ' + m); s.msg.config(text='Created ' + m)
                else: s.progress.stop(); s.put('ERROR: ' + m); s.msg.config(text='Failed'); messagebox.showerror('Video failed', m)
        if s.busy: s.update_progress('')
        s.after(100, s.poll)

if __name__ == '__main__':
    try: B.check_install()
    except SystemExit as e:
        r = tk.Tk(); r.withdraw(); messagebox.showerror('Missing files', str(e)); raise
    App().mainloop()
