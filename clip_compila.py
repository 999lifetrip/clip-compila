"""Compile local clips and extract thumbnails with FFmpeg."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


class MediaError(Exception):
    """An input, encoder, or output could not be used."""


VIDEO_FORMATS = "mov,matroska,webm"
ENCODER = ["-c:v", "libx264", "-preset", "fast", "-threads", "2"]
AUDIO_BITRATE = 96_000


def run(tool, args, *, cwd=None):
    options = ["-hide_banner", "-v", "error"]
    if tool == "ffmpeg":
        options += ["-nostdin", "-xerror"]
    try:
        result = subprocess.run(
            [tool, *options, *map(str, args)],
            cwd=cwd,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise MediaError(f"Instale {tool} e deixe o executável no PATH.") from exc
    if result.returncode:
        detail = result.stderr.strip()[-1800:]
        raise MediaError(detail or f"{tool} falhou (código {result.returncode}).")
    return result.stdout


def local_input(path):
    if not path.is_file():
        raise MediaError(f"Arquivo local não encontrado: {path}")
    return path.resolve()


def input_args(path):
    return ["-protocol_whitelist", "file", "-format_whitelist", VIDEO_FORMATS, "-i", path]


def inspect_video(path):
    probe = run("ffprobe", [*input_args(path), "-show_streams", "-show_format", "-of", "json"])
    media = json.loads(probe)
    video = next(
        (
            stream for stream in media.get("streams", [])
            if stream["codec_type"] == "video" and not stream["disposition"]["attached_pic"]
        ),
        None,
    )
    if video is None:
        raise MediaError(f"O arquivo não contém uma faixa de vídeo: {path.name}")
    has_audio = any(stream["codec_type"] == "audio" for stream in media["streams"])
    for candidate in (video.get("duration"), media.get("format", {}).get("duration")):
        try:
            duration = float(candidate)
        except (TypeError, ValueError):
            continue
        if math.isfinite(duration) and duration > 0:
            return duration, has_audio
    raise MediaError(f"Não consegui obter a duração do vídeo: {path.name}")


def fit(width, height, mode):
    return (
        f"scale={width}:{height}:force_original_aspect_ratio={mode}"
        ":force_divisible_by=2:reset_sar=1"
    )


def normalize_clip(path, part, width, height, has_audio):
    video_filter = (
        f"[0:V:0]setpts=PTS-STARTPTS,split[base][main];"
        f"[base]{fit(width, height, 'increase')},crop={width}:{height},"
        "gblur=sigma=20,eq=brightness=-0.18[background];"
        f"[main]{fit(width, height, 'decrease')}[foreground];"
        "[background][foreground]overlay=(W-w)/2:(H-h)/2,"
        "fps=30,format=yuv420p[out]"
    )
    video_only = part.with_suffix(".video.mp4")
    run("ffmpeg", [
        *input_args(path), "-filter_complex_threads", "2", "-filter_complex", video_filter,
        "-map", "[out]", "-map_metadata", "-1", "-map_chapters", "-1",
        *ENCODER, "-crf", "18", video_only,
    ])
    duration, _ = inspect_video(video_only)
    audio_input = input_args(path) if has_audio else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    run("ffmpeg", [
        *input_args(video_only), *audio_input, "-map", "0:V:0", "-map", "1:a:0",
        "-af", "aresample=48000:async=1:first_pts=0,apad", "-t", duration,
        "-map_metadata", "-1", "-map_chapters", "-1",
        "-c:v", "copy", "-c:a", "pcm_s16le", "-ac", "2", "-ar", "48000", part,
    ])
    video_only.unlink()


def encode_to_limit(joined, output, work, max_bytes):
    duration, _ = inspect_video(joined)
    video_bitrate = int(max_bytes * 8 * 0.92 / duration) - AUDIO_BITRATE
    if video_bitrate < 64_000:
        raise MediaError("Limite pequeno demais para a duração. Aumente --max-mb ou use menos clipes.")
    args = [
        *input_args(joined), "-map", "0:V:0", *ENCODER, "-b:v", str(video_bitrate),
        "-passlogfile", work / "encode",
    ]
    run("ffmpeg", [*args, "-pass", "1", "-an", "-f", "null", "-"])
    run("ffmpeg", [
        *args, "-pass", "2", "-map", "0:a:0", "-c:a", "copy",
        "-map_metadata", "-1", "-map_chapters", "-1", "-movflags", "+faststart", output,
    ])


def destination(path, *suffixes):
    if path.suffix.lower() not in suffixes:
        raise MediaError(f"A saída deve terminar em {' ou '.join(suffixes)}.")
    path = path.absolute()
    if os.path.lexists(path):
        raise MediaError(f"A saída já existe: {path}")
    if not path.parent.is_dir():
        raise MediaError(f"A pasta da saída precisa existir: {path.parent}")
    return path


def save_result(staged, output):
    # Creating a hard link is atomic and never replaces an existing file.
    try:
        os.link(staged, output)
    except FileExistsError as exc:
        raise MediaError(f"A saída já existe: {output}") from exc
    except OSError as exc:
        raise MediaError("Não consegui salvar no destino. Use um disco com suporte a hard links.") from exc


def compile_clips(args):
    output = destination(args.output, ".mp4")
    paths = [local_input(path) for path in args.clips]
    inspected = [inspect_video(path) for path in paths]
    height = args.height
    width = height * 16 // 9
    max_bytes = int(args.max_mb * 1_000_000)

    with TemporaryDirectory(prefix=".clip-compila-", dir=output.parent) as scratch:
        work = Path(scratch)
        parts = []
        for index, (path, (_, has_audio)) in enumerate(zip(paths, inspected), start=1):
            part = work / f"clip-{index:05}.mov"
            normalize_clip(path, part, width, height, has_audio)
            parts.append(part)
        playlist = work / "clips.ffconcat"
        playlist.write_text(
            "ffconcat version 1.0\n" + "".join(f"file {part.name}\n" for part in parts),
            encoding="ascii",
        )
        joined = work / "joined.mp4"
        run("ffmpeg", [
            "-protocol_whitelist", "file", "-f", "concat", "-safe", "1", "-i", playlist.name,
            "-map", "0:V:0", "-map", "0:a:0", "-c:v", "copy", "-c:a", "aac",
            "-b:a", AUDIO_BITRATE, "-map_metadata", "-1", "-map_chapters", "-1",
            "-movflags", "+faststart", joined,
        ], cwd=work)
        ready = joined
        if joined.stat().st_size > max_bytes:
            ready = work / "limited.mp4"
            encode_to_limit(joined, ready, work, max_bytes)
        size = ready.stat().st_size
        if size > max_bytes:
            raise MediaError(f"Resultado de {size / 1e6:.3f} MB excede o limite de {args.max_mb:g} MB.")
        run("ffmpeg", [
            *input_args(ready), "-map", "0:V:0", "-map", "0:a:0", "-f", "null", "-",
        ])
        duration, _ = inspect_video(ready)
        save_result(ready, output)
    print(f"{output} | {duration:.2f} s | {size / 1e6:.3f} MB")


def extract_thumbnail(args):
    path = local_input(args.clip)
    output = destination(args.output or path.with_suffix(".jpg"), ".jpg", ".jpeg")
    duration, _ = inspect_video(path)
    second = args.second if args.second is not None else duration * 0.37
    if second >= duration:
        raise MediaError(f"O instante precisa ser menor que a duração de {duration:.2f} s.")

    with TemporaryDirectory(prefix=".clip-compila-", dir=output.parent) as scratch:
        ready = Path(scratch) / "frame.jpg"
        filters = f"{fit(1280, 720, 'increase')},crop=1280:720"
        run("ffmpeg", [
            "-ss", second, *input_args(path), "-map", "0:V:0", "-frames:v", "1",
            "-vf", filters, "-c:v", "mjpeg", "-q:v", "3", "-update", "1", ready,
        ])
        if not ready.is_file() or ready.stat().st_size == 0:
            raise MediaError("Não há quadro nesse instante. Escolha um ponto anterior.")
        save_result(ready, output)
    print(output)


def parse_nonnegative(value):
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Informe um número.") from exc
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("Informe um número finito maior ou igual a zero.")
    return number


def parse_megabytes(value):
    number = parse_nonnegative(value)
    if number < 0.001 or number > 1_000_000:
        raise argparse.ArgumentTypeError("Informe um limite entre 0,001 e 1.000.000 MB.")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description="Monte compilações e capas de vídeo no seu PC.")
    commands = parser.add_subparsers(required=True, dest="command")
    compile_parser = commands.add_parser("compilar", help="Junta clipes em MP4 horizontal.")
    compile_parser.add_argument("output", type=Path, help="Novo arquivo MP4 de saída.")
    compile_parser.add_argument("clips", type=Path, nargs="+", help="Clipes em ordem de montagem.")
    compile_parser.add_argument("--height", type=int, choices=[720, 1080], default=1080)
    compile_parser.add_argument("--max-mb", type=parse_megabytes, default=95.0)
    compile_parser.set_defaults(handler=compile_clips)

    thumbnail = commands.add_parser("miniatura", help="Extrai uma capa JPEG de um vídeo.")
    thumbnail.add_argument("clip", type=Path)
    thumbnail.add_argument("-o", "--output", type=Path)
    thumbnail.add_argument("--second", type=parse_nonnegative)
    thumbnail.set_defaults(handler=extract_thumbnail)
    args = parser.parse_args(argv)
    try:
        args.handler(args)
    except (MediaError, OSError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

