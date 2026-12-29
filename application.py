from pathlib import Path
import subprocess
import tempfile
from urllib.parse import quote_plus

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


def main():
    import streamlit as st

    st.set_page_config(page_title="Mashup Studio", page_icon="🎧")
    st.title("Mashup Studio")
    search, upload = st.tabs(["Search by singer", "Upload & mix"])
    with search:
        singer = st.text_input("Singer or artist", placeholder="Enter an artist name").strip()
        if singer:
            st.link_button("Search on YouTube",
                           "https://www.youtube.com/results?search_query=" + quote_plus(singer))
        st.caption("Search opens on YouTube. To make a mashup, go to Upload & mix and select your own files.")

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
