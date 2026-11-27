from pathlib import Path


def output_path_for(source: str | Path, qp: int) -> Path:
    """Return a non-destructive, automatically unique output filename."""
    source = Path(source)
    stem = f"{source.stem}_DCVC-RT_QP{qp:02d}"
    candidate = source.with_name(stem + ".mkv")
    index = 1
    while candidate.exists():
        candidate = source.with_name(f"{stem}_{index:03d}.mkv")
        index += 1
    return candidate
