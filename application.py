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
        for i, upload in enumerate(files):
            fmt = FORMATS.get(Path(upload.name).suffix.lower().lstrip("."))
            if not fmt:
                raise ValueError(f"Unsupported format for file {i + 1}.")
            source.write_bytes(upload.getbuffer())
            clip = root / f"{i}.pcm"
            try:
                run_audio(["-protocol_whitelist", "file", "-f", fmt, "-i", str(source),
                           "-map", "0:a:0", "-t", str(seconds), "-ac", "2",
                           "-ar", "44100", "-f", "s16le", str(clip)])
            except subprocess.CalledProcessError:
                raise ValueError(f"Could not read audio from file {i + 1}. Try another file.") from None
            if clip.stat().st_size < 176400 * max(0.1, 2 * fade):
                raise ValueError(f"File {i + 1} is too short. Reduce the crossfade or use a longer clip.")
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


def automatic_tab(st):
    playlist = st.selectbox("Playlist", [*PLAYLISTS, ALL, PIANO])
    try:
        library, tracks = catalog(playlist)
        titles = list(tracks)
        if playlist == PIANO:
            st.caption("Piano by Kimiko Ishizaka · [Open Goldberg Variations](https://commons.wikimedia.org/wiki/Category:Audio_files_of_the_Open_Goldberg_Variations) · [CC0](https://creativecommons.org/publicdomain/zero/1.0/)")
        else:
            st.caption("Original AI-generated instrumentals · 30 seconds each")
        preview = st.selectbox("Listen before mixing", titles, key="listen_" + playlist)
        st.audio(load_tracks([tracks[preview][0]], library)[0].getvalue(), format="audio/mpeg")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        st.error("This playlist is unavailable. Try another playlist or Upload & mix.")
        return

    maximum = min(12, len(titles))
    mode = st.radio("Track selection", ["Choose tracks", "Shuffle"], horizontal=True)
    if mode == "Choose tracks":
        chosen = st.multiselect("Mix order", titles, default=titles[:min(4, maximum)],
                                max_selections=maximum, key="order_" + playlist,
                                help="Remove tracks with × and add them in the order you want.")
        count = len(chosen)
        st.caption("The mix follows your selection from left to right. Previewing a track does not change this order.")
    else:
        count = st.slider("Tracks", 2, maximum, min(4, maximum), key="count_" + playlist)
        chosen = []
        st.caption("Each mix draws a random selection without repeats.")
    a, b = st.columns(2)
    seconds = a.slider("Seconds per track", 5, 30, 15, 5, key="auto_length")
    fade = b.slider("Crossfade (seconds)", 0.0, 2.0, 1.0, 0.5, key="auto_fade")
    if count < 2:
        st.info("Select at least two tracks to mix.")
        return
    duration = count * seconds - (count - 1) * fade
    st.caption(f"Estimated duration · {duration:g} seconds")
    settings = (playlist, mode, tuple(chosen), count, seconds, fade)
    if st.button("Generate mashup", type="primary"):
        order = chosen or random.sample(titles, count)
        try:
            with st.spinner("Mixing tracks…"):
                result = mix(load_tracks([tracks[t][0] for t in order], library), seconds, fade)
        except (OSError, KeyError, ValueError, zipfile.BadZipFile, subprocess.SubprocessError):
            st.error("Could not create this mix. Try fewer tracks or check the FFmpeg installation.")
            return
        st.session_state["auto_mix"] = (settings, order, result)
    saved = st.session_state.get("auto_mix")
    if saved and saved[0] == settings:
        _, order, result = saved
        st.write(" → ".join(order))
        st.audio(result, format="audio/mpeg")
        st.download_button("Download mashup MP3", result, "Mashup.mp3",
                           "audio/mpeg", on_click="ignore")
        if playlist == PIANO:
            with st.expander("Track sources"):
                for i, title in enumerate(order):
                    st.markdown(f"{i+1}. [{title}]({tracks[title][1]})")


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
