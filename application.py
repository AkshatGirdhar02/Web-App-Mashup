from pathlib import Path
import subprocess
import tempfile
import io
import json
import random
import zipfile

FORMATS = {"mp3": "mp3", "wav": "wav", "flac": "flac", "m4a": "mov",
           "mp4": "mov", "mov": "mov", "ogg": "ogg", "webm": "matroska"}


def run_audio(args):
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-threads", "1",
                    *args], check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=75)


def mix(files, seconds, fade):
    if not 2 <= len(files) <= 12 or sum(f.size for f in files) > 100 * 1024**2:
        raise ValueError("Choose 2 to 12 files totaling at most 100 MB.")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "source"
        inputs, filters = [], []
        remaining = 1200.0
        for i, upload in enumerate(files):
            fmt = FORMATS.get(Path(upload.name).suffix.lower().lstrip("."))
            if not fmt:
                raise ValueError(f"Unsupported format for file {i + 1}.")
            source.write_bytes(upload.getbuffer())
            clip = root / f"{i}.pcm"
            try:
                run_audio(["-protocol_whitelist", "file", "-f", fmt, "-i", str(source),
                           "-map", "0:a:0", "-t", str(seconds if seconds is not None else remaining + 1), "-ac", "2",
                           "-ar", "44100", "-f", "s16le", str(clip)])
            except subprocess.CalledProcessError:
                raise ValueError(f"Could not read audio from file {i + 1}. Try another file.") from None
            if clip.stat().st_size < 176400 * max(0.1, 2 * fade):
                raise ValueError(f"File {i + 1} is too short. Reduce the crossfade or use a longer clip.")
            remaining -= clip.stat().st_size / 176400
            if remaining < 0:
                raise ValueError("Full tracks exceed 20 minutes. Remove a track or switch to excerpts.")
            inputs.extend(["-f", "s16le", "-ar", "44100", "-ac", "2", "-i", str(clip)])
            if i:
                previous = "0:a" if i == 1 else f"mix{i - 1}"
                effect = f"acrossfade=d={fade}" if fade else "concat=n=2:v=0:a=1"
                filters.append(f"[{previous}][{i}:a]{effect}[mix{i}]")
        output = root / "Mashup.mp3"
        run_audio([*inputs, "-filter_complex", ";".join(filters),
                   "-map", f"[mix{len(files)-1}]", "-c:a", "libmp3lame", "-b:a", "192k",
                   str(output)])
        return output.read_bytes()


LIBRARY = Path(__file__).with_name("goldberg.zip")


ORIGINALS = LIBRARY.with_name("playlists.zip")
PLAYLISTS = {
    "Bollywood Dance": ["Neon Baraat", "Marigold Lights", "Disco Rickshaw"],
    "Bollywood Romance": ["Monsoon Letters", "Saffron Sky", "Last Train Home"],
    "Punjabi Bhangra": ["Dhol Street", "Fields of Gold", "Chimta Club"],
}
PIANO = "Bach · Goldberg Variations"
ALL = "All nine originals"


def catalog(playlist):
    if playlist == PIANO:
        with zipfile.ZipFile(LIBRARY) as archive:
            sources = json.loads(archive.read("sources.json"))
        return LIBRARY, {("Aria" if k == "0" else f"Variation {k}"): (k, url)
                         for k, url in sources.items()}
    titles = [name for group in PLAYLISTS.values() for name in group]
    return ORIGINALS, {title: (str(i), None) for i, title in enumerate(titles)
                       if playlist == ALL or title in PLAYLISTS[playlist]}


def load_tracks(keys, library=LIBRARY):
    tracks = []
    with zipfile.ZipFile(library) as archive:
        for key in keys:
            clip = io.BytesIO(archive.read(key + ".mp3"))
            clip.name = key + ".mp3"
            clip.size = clip.getbuffer().nbytes
            tracks.append(clip)
    return tracks


FULL = LIBRARY.with_name("fulltracks.zip")
EVERYTHING = "All playlists"
SONGS = "Full recordings"


def collection(group):
    tracks = {}
    if group in (EVERYTHING, SONGS):
        with zipfile.ZipFile(FULL) as z:
            for title, (key, url, length, artist) in json.loads(z.read("index.json")).items():
                tracks[title] = (FULL, key, url, length, artist)
    for name in [*PLAYLISTS, PIANO]:
        if group not in (EVERYTHING, name) and not (group == ALL and name != PIANO):
            continue
        library, entries = catalog(name)
        for title, (key, url) in entries.items():
            artist = "Bach · Kimiko Ishizaka" if name == PIANO else name + " · Original AI instrumental"
            tracks[title] = (library, key, url, 30, artist)
    return tracks


def track_file(entry):
    library, key = entry[:2]
    return load_tracks([key], library)[0] if library else key


def automatic_tab(st):
    group = st.selectbox("Playlist", [EVERYTHING, SONGS, *PLAYLISTS, ALL, PIANO])
    try:
        tracks = collection(group)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        st.error("This library is unavailable. Please choose another playlist.")
        return
    if group == EVERYTHING:
        st.caption("Mix across playlists. The four full recordings include two historical Indian vocals. Other built-in tracks are 30-second excerpts.")
        with st.expander("Include your own songs"):
            uploads = st.file_uploader("Add MP3 or WAV files you have permission to use",
                                       type=["mp3", "wav"], accept_multiple_files=True,
                                       key="extra_songs")
            for i, f in enumerate(uploads, 1):
                tracks[f"Upload {i} · {f.name}"] = (None, f, None, None, "Your upload")
    elif group == SONGS:
        st.caption("Four complete recordings. The two Gauhar Jaan performances are historical recordings with audible surface noise.")
    titles = list(tracks)
    def label(title):
        if title not in tracks:
            return title
        length = tracks[title][3]
        duration = f"{round(length)//60}:{round(length)%60:02d}" if length else "Uploaded"
        return f"{title} · {duration}"

    preview = st.selectbox("Listen before mixing", titles, format_func=label, key="listen_" + group)
    _, _, url, _, artist = tracks[preview]
    st.caption(artist + (f" · [Recording source]({url})" if url else ""))
    try:
        sample = track_file(tracks[preview])
        st.audio(sample.getvalue(), format="audio/wav" if sample.name.lower().endswith(".wav") else "audio/mpeg")
    except (OSError, KeyError, zipfile.BadZipFile):
        st.error("Could not load this preview. Try a different track.")
        return

    maximum = min(12, len(titles))
    mode = st.radio("Track selection", ["Choose tracks", "Shuffle"], horizontal=True)
    if mode == "Choose tracks":
        order_key = "order_" + group
        if order_key not in st.session_state:
            st.session_state[order_key] = titles[:2] if group in (EVERYTHING, SONGS) else titles[:min(4, maximum)]
        current = [t for t in st.session_state[order_key] if t in tracks]
        if current != st.session_state[order_key]:
            st.session_state[order_key] = current
        if st.button("Add preview to mix", disabled=preview in current or len(current) >= maximum):
            st.session_state[order_key] = current + [preview]
        chosen = st.multiselect("Mix order", titles, max_selections=maximum, key=order_key,
                                help="Remove tracks with × and add them in the order you want.")
        count = len(chosen)
        st.caption("Tracks play from left to right. Listening alone does not change your mix.")
    else:
        count = st.slider("Tracks", 2, maximum, min(4, maximum), key="count_" + group)
        chosen = []
        st.caption("Each mix draws a random selection without repeats.")
    whole = False
    if group in (EVERYTHING, SONGS):
        whole = st.toggle("Use entire tracks", value=True, key="whole_" + group)
        if whole:
            st.caption("Uses the full available audio for each selection, up to 20 minutes total. Short clips stay short.")
    seconds = None if whole else st.slider("Seconds per track", 5, 30, 15, 5, key="auto_length")
    fade = st.slider("Crossfade (seconds)", 0.0, 2.0, 1.0, 0.5, key="auto_fade")
    if count < 2:
        st.info("Select at least two tracks to mix.")
        return
    if chosen and all(tracks[t][3] for t in chosen):
        duration = sum(min(seconds or 9999, tracks[t][3]) for t in chosen) - (count-1)*fade
        st.caption(f"Estimated duration · {round(duration)//60}:{round(duration)%60:02d}")
    settings = (group, mode, tuple(chosen), count, seconds, fade,
                tuple(f.file_id for f in uploads) if group == EVERYTHING else ())
    if st.button("Generate mashup", type="primary"):
        order = chosen or random.sample(titles, count)
        try:
            with st.spinner("Mixing tracks…"):
                result = mix([track_file(tracks[t]) for t in order], seconds, fade)
        except ValueError as exc:
            st.error(str(exc))
            return
        except (OSError, KeyError, zipfile.BadZipFile, subprocess.SubprocessError):
            st.error("Could not create the mix. Try fewer tracks or shorter excerpts.")
            return
        st.session_state["auto_mix"] = (settings, order, result)
    saved = st.session_state.get("auto_mix")
    if saved and saved[0] == settings:
        _, order, result = saved
        st.text(" → ".join(order))
        st.audio(result, format="audio/mpeg")
        st.download_button("Download mashup MP3", result, "Mashup.mp3",
                           "audio/mpeg", on_click="ignore")
        with st.expander("Track sources"):
            for title in order:
                url = tracks[title][2]
                if url:
                    st.markdown(f"[{title}]({url}) · {tracks[title][4]}")
                else:
                    st.text(f"{title} · {tracks[title][4]}")


def main():
    import streamlit as st

    st.set_page_config(page_title="Mashup Studio", page_icon="🎧")
    st.title("Mashup Studio")
    automatic, upload = st.tabs(["Automatic mashup", "Upload & mix"])
    with automatic:
        automatic_tab(st)

    with upload:
        st.write("Choose 2–12 audio or video files you have permission to use. The mix follows the order shown below.")
        files = st.file_uploader("Audio or video · 100 MB total", type=list(FORMATS),
                                 accept_multiple_files=True)
        left, right = st.columns(2)
        seconds = left.slider("Seconds from the start of each file", 5, 60, 20, 5)
        fade = right.slider("Crossfade (seconds)", 0.0, 3.0, 0.5, 0.5)
        st.caption("Shorter files play to the end. Set crossfade to zero for a direct cut.")
        if files:
            st.text("\n".join(f"{i}. {f.name}" for i, f in enumerate(files, 1)))
        if st.button("Create mashup", type="primary", disabled=len(files) < 2):
            try:
                with st.spinner("Mixing your clips…"):
                    audio = mix(files, seconds, fade)
            except ValueError as error:
                st.error(str(error))
            except subprocess.TimeoutExpired:
                st.error("Processing timed out. Try smaller files or shorter clips.")
            except (OSError, subprocess.CalledProcessError):
                st.error("Could not export the mix. Check the server has FFmpeg with MP3 support.")
            else:
                st.audio(audio, format="audio/mpeg")
                st.download_button("Download MP3", audio, "Mashup.mp3", "audio/mpeg", on_click="ignore")


if __name__ == "__main__":
    main()
